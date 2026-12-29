import json
import logging
import threading
from contextlib import closing
from ..db import get_connection
from ..config import get_settings
from ..timeutil import utc_now_iso
from .writer import get_writer

_sync = threading.Lock()
_stop = threading.Event()
_thread = None

def get_offset(conn, consumer_id):
    row = conn.execute("SELECT last_event_id FROM consumer_offsets WHERE consumer_id=?", (consumer_id,)).fetchone()
    return row[0] if row else 0

def set_offset(conn, consumer_id, event_id):
    conn.execute("INSERT OR REPLACE INTO consumer_offsets VALUES (?,?,?)", (consumer_id,event_id,utc_now_iso()))
    conn.commit()

def process_pending_events(conn, writer):
    with _sync:
        events = conn.execute("SELECT * FROM events WHERE event_id>? ORDER BY event_id", (get_offset(conn,"vault"),)).fetchall()
        for event in events:
            if event["event_type"] == "FILE_REMOVED":
                removed = json.loads(event["payload_json"])
                writer.sync_evidence_note(dict(removed, status="removed"))
                writer.mark_claims_stale(removed["case_id"], removed["file_id"])
            elif event["event_type"] in ("FILE_SEALED","FILE_QUARANTINED","FILE_TAMPERED"):
                payload = json.loads(event["payload_json"])
                row = conn.execute("SELECT * FROM evidence_files WHERE file_id=?", (payload.get("file_id"),)).fetchone()
                if row:
                    writer.sync_evidence_note(row)
                    if row["status"] != "verified":
                        writer.mark_claims_stale(row["case_id"],row["file_id"])
            set_offset(conn,"vault",event["event_id"])
        return len(events)

def run_vault_sync():
    with closing(get_connection()) as conn:
        return process_pending_events(conn,get_writer())

def vault_status(conn, writer):
    offset = get_offset(conn,"vault")
    pending = conn.execute("SELECT COUNT(*) FROM events WHERE event_id>?",(offset,)).fetchone()[0]
    cases = {p.name:{k:sum(1 for _ in (p/k).rglob("*.md")) for k in ("evidence","entities","claims","flags")} for p in writer.root.glob("CASE-*") if p.is_dir()}
    return dict(vault_dir=str(writer.root), offset=offset, pending_events=pending, cases=cases)

def start_poller():
    global _thread
    if _thread and _thread.is_alive():
        return
    _stop.clear()
    def poll():
        while not _stop.is_set():
            try:
                run_vault_sync()
            except Exception:
                logging.getLogger(__name__).exception("Vault sync failed")
            _stop.wait(get_settings().vault_poll_seconds)
    _thread = threading.Thread(target=poll, daemon=True)
    _thread.start()

def stop_poller():
    _stop.set()
    if _thread:
        _thread.join()
