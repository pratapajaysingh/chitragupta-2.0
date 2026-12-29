"""Run-local progress with durable, case-scoped validated model outputs."""
from contextvars import ContextVar
import hashlib
import json
import os

from ..config import get_settings

current = ContextVar("analysis", default=None)


class Checkpoints:
    def __init__(self, conn, case, run):
        self.conn, self.case, self.run = conn, case, run
        settings = get_settings()
        self.namespace = ("v1", settings.llm_base_url, settings.llm_model,
                          os.getenv("LLM_FALLBACK_MODEL", ""))
        self.reused = 0
        self.state = {}

    def key(self, stage, payload):
        encoded = json.dumps([self.namespace, stage, payload], sort_keys=True)
        return hashlib.sha256(encoded.encode()).hexdigest()

    def read(self, key):
        row = self.conn.execute(
            "SELECT output_json FROM analysis_checkpoints WHERE case_id=? AND input_hash=?",
            (self.case, key)).fetchone()
        if row:
            self.reused += 1
            return json.loads(row[0])

    def write(self, key, output):
        self.conn.execute("INSERT OR REPLACE INTO analysis_checkpoints VALUES (?,?,?)",
                          (self.case, key, json.dumps(output)))

    def progress(self, stage, done, total):
        self.conn.execute("UPDATE analysis_runs SET progress_detail=? WHERE run_id=?",
                          (f"{stage} · {done}/{total} checked · {self.reused} reused this run", self.run))


def note_files(folder, case_id, kind):
    """Use current run IDs during analysis and last published IDs for dashboard reads."""
    from .snapshot import published_state
    journal = current.get()
    state = journal.state if journal and journal.case == case_id else published_state(case_id)
    ids = state.get(kind + "_ids")
    if ids is None:
        return sorted(folder.glob("*.md"))
    selected = set(ids)
    return sorted(path for path in folder.glob("*.md") if path.stem in selected)
