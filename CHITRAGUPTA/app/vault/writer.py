from dataclasses import dataclass, asdict, field
from pathlib import Path
from threading import RLock
from uuid import uuid4
from functools import wraps
from ..config import get_settings
from . import naming
from .notes import parse_note, render_note, clean_text, wikilink, NoteParseError

class VaultError(ValueError):
    pass

@dataclass
class EntityRef:
    entity_type: str
    value: str

@dataclass
class ClaimInput:
    claim_id: str
    source_file_id: str
    source_ref: str
    claim_type: str
    text: str
    when: str | None = None
    entities: tuple = ()
    confidence: float | None = None
    roles: tuple = ()
    context: dict = field(default_factory=dict)

@dataclass
class FlagInput:
    flag_id: str
    conflict_type: str
    claim_a: str
    claim_b: str
    description: str
    entities: tuple = ()
    skeptic_verdict: str | None = None
    reviewer_decision: str | None = None
    assessment: dict | None = None

_lock = RLock()
def locked(method):
    @wraps(method)
    def call(*args, **kwargs):
        with _lock:
            return method(*args, **kwargs)
    return call

def link(fm, field, value):
    if value and value not in fm.setdefault(field, []):
        fm[field].append(value)

class VaultWriter:
    def __init__(self, root):
        self.root = Path(root)

    @staticmethod
    def get_writer():
        return get_writer()

    def _path(self, case, *parts):
        return self.root.joinpath(naming.validate_case_id(case), *parts)

    def ensure_case(self, case):
        for folder in ("claims", "flags", "entities", "evidence"):
            self._path(case, folder).mkdir(parents=True, exist_ok=True)

    def read(self, path):
        if not path.exists():
            raise VaultError(f"{path.name} not found")
        return parse_note(path.read_text(encoding="utf8"))[0]

    def save(self, path, fm):
        body = ["# " + path.stem]
        for key in ("summary", "text", "description"):
            if fm.get(key):
                body.append(clean_text(fm[key]))
        if fm["type"] == "evidence":
            body.extend(["Status: " + fm["status"], "SHA-256: " + fm["sha256"], "Ledger entry: " + str(fm["ledger_entry"])])
        warning = {"removed": "[!warning] Removed", "tampered": "[!danger] Tampered", "quarantined": "[!warning] Quarantined", "stale": "[!warning] Stale"}.get(fm.get("status"))
        if warning:
            body.append("> " + warning)
        for key in ("entities", "claims", "evidence"):
            body.extend(wikilink(name) for name in fm.get(key, []))
        path.parent.mkdir(parents=True, exist_ok=True)
        temp = path.with_name(uuid4().hex + ".part")
        try:
            temp.write_text(render_note(fm, "\n\n".join(body)), encoding="utf8")
            temp.replace(path)
        finally:
            temp.unlink(missing_ok=True)
        return path

    @locked
    def sync_evidence_note(self, row):
        row = dict(row)
        case, file = row["case_id"], naming.validate_file_id(row["file_id"])
        path = self._path(case, "evidence", file + ".md")
        if row["status"] not in ("verified", "tampered", "quarantined", "failed", "removed"):
            raise ValueError("Invalid status")
        fm = dict(summary="", claims=[], entities=[])
        if path.exists():
            try:
                fm.update(self.read(path))
            except NoteParseError:
                backup = self._path(case, ".corrupt", file + "." + uuid4().hex + ".md")
                backup.parent.mkdir(parents=True, exist_ok=True)
                path.replace(backup)
        fm.update({k: row.get(k) for k in ("case_id","size_bytes","file_type","status","sha256","uploaded_at","uploaded_by","tamper_reason")})
        fm.update(type="evidence", id=file, file=row["original_filename"], ledger_entry=row["ledger_entry_no"], tags=["evidence",row["file_type"],row["status"]])
        return self.save(path, fm)

    @locked
    def set_evidence_summary(self, case, file, summary):
        path = self._path(case, "evidence", naming.validate_file_id(file)+".md")
        fm = self.read(path)
        fm["summary"] = summary
        self.save(path, fm)

    @locked
    def upsert_entity(self, case, kind, value, file_id=None, claim_id=None):
        key = naming.entity_key(kind, value)
        path = self._path(case, "entities", naming.entity_folder(kind), key+".md")
        fm = self.read(path) if path.exists() else dict(type="entity", entity_type=kind, name=value, key=key, case_id=case, claims=[], evidence=[])
        if file_id:
            link(fm, "evidence", naming.validate_file_id(file_id))
            ep = self._path(case, "evidence", file_id+".md")
            if ep.exists():
                ev = self.read(ep)
                link(ev, "entities", key)
                self.save(ep, ev)
        if claim_id:
            link(fm, "claims", naming.validate_claim_id(claim_id))
        self.save(path, fm)
        return key

    @locked
    def write_claim(self, case, claim):
        path = self._path(case, "claims", naming.validate_claim_id(claim.claim_id)+".md")
        ep = self._path(case, "evidence", naming.validate_file_id(claim.source_file_id)+".md")
        ev = self.read(ep)
        if ev["status"] != "verified":
            raise VaultError("Evidence must be verified")
        keys = [self.upsert_entity(case,e.entity_type,e.value,claim.source_file_id,claim.claim_id) for e in claim.entities]
        ev = self.read(ep)
        link(ev, "claims", claim.claim_id)
        self.save(ep, ev)
        return self.save(path, dict(asdict(claim), type="claim", case_id=case, status="active", entities=keys))

    @locked
    def mark_claims_stale(self, case, file):
        changed = []
        for path in sorted(self._path(case, "claims").glob("*.md")):
            fm = self.read(path)
            if fm["source_file_id"] == file and fm["status"] != "stale":
                fm["status"] = "stale"
                self.save(path, fm)
                changed.append(path.stem)
        return changed

    @locked
    def write_flag(self, case, flag):
        path = self._path(case,"flags",naming.validate_flag_id(flag.flag_id)+".md")
        if path.exists():
            existing = self.read(path)
            if (existing.get("conflict_type") == flag.conflict_type and
                    {existing.get("claim_a"), existing.get("claim_b")} == {flag.claim_a, flag.claim_b}):
                return path
        for claim in (flag.claim_a,flag.claim_b):
            self.read(self._path(case,"claims",naming.validate_claim_id(claim)+".md"))
        keys = [self.upsert_entity(case,e.entity_type,e.value) for e in flag.entities]
        return self.save(path, dict(asdict(flag),type="flag",case_id=case,entities=keys,tags=["conflict"]))

    @locked
    def sync_flag_review(self, case, flag_id, current_fields):
        from .notes import read_review_note
        path = self._path(case, "flags", naming.validate_flag_id(flag_id) + ".md")
        fm = read_review_note(path)
        if (fm.get("case_id", case) != case or fm.get("type") != "flag"
                or fm.get("flag_id") != flag_id or fm.get("status") == "stale"):
            return
        fm.update(current_fields(fm))
        self.save(path, fm)

    @locked
    def set_flag_review(self, case, flag_id, skeptic_verdict=None, reviewer_decision=None, skeptic_reasoning=None):
        path = self._path(case,"flags",naming.validate_flag_id(flag_id)+".md")
        fm = self.read(path)
        if skeptic_verdict is not None:
            fm["skeptic_verdict"] = skeptic_verdict
        if skeptic_reasoning is not None:
            fm["skeptic_reasoning"] = skeptic_reasoning
        if reviewer_decision is not None:
            fm.update(reviewer_decision=reviewer_decision,tags=["conflict-"+reviewer_decision])
        self.save(path, fm)

def get_writer():
    return VaultWriter(get_settings().vault_dir)
