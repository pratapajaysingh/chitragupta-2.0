"""Run-scoped human reviews and verified source previews for media findings."""
import json
import tempfile
from pathlib import Path
from typing import Literal

import cv2
from fastapi import APIRouter, Depends, HTTPException, Response
from pydantic import BaseModel, Field
from ..auth import get_current_user, require_roles
from ..custody import verified_tempfile, FileTamperedError, LedgerCompromisedError
from ..db import get_db
from ..timeutil import utc_now_iso
from ..agents.coordinator import display_status
from ..agents.extractor import stream_offsets
import subprocess

router = APIRouter(prefix="/cases/{case_id}/media")


def read_run(conn, case_id, run_id=None):
    sql = "SELECT run_id,status,error_detail,result_json FROM analysis_runs WHERE case_id=?"
    args = [case_id]
    if run_id:
        sql += " AND run_id=?"
        args.append(run_id)
    row = conn.execute(sql+" ORDER BY started_at DESC, rowid DESC LIMIT 1", args).fetchone()
    if not row:
        raise HTTPException(404, "No analysis run")
    state = json.loads(row["result_json"] or "{}").get("global_case_state", {})
    return row, state.get("media_claims", [])


def finding(conn, case, run, claim):
    row, items = read_run(conn, case, run)
    if row["status"] != "completed":
        raise HTTPException(409, "Analysis is not complete")
    for item in items:
        if item["claim_id"] == claim:
            source = conn.execute("SELECT status FROM evidence_files WHERE case_id=? AND file_id=?",
                                  (case,item["source_file_id"])).fetchone()
            if not source or source["status"] != "verified":
                raise HTTPException(409, "Source evidence unavailable")
            return item
    raise HTTPException(404, "Finding not found in run")


@router.get("/findings")
def findings(case_id: str, run_id: str | None = None, user=Depends(get_current_user), conn=Depends(get_db)):
    row, items = read_run(conn, case_id, run_id)
    reviews = {r["claim_id"]:dict(r) for r in conn.execute(
        "SELECT claim_id,decision,comment,reviewer,reviewed_at FROM media_reviews WHERE run_id=? ORDER BY id",
        (row["run_id"],))}
    state = json.loads(row["result_json"] or "{}").get("global_case_state", {})
    return dict(run_id=row["run_id"],status=display_status(row),error=row["error_detail"],
                warnings=state.get("extraction_warnings", []),
                findings=[dict(item,review=reviews.get(item["claim_id"])) for item in items])


class Review(BaseModel):
    decision: Literal["confirmed","dismissed","needs_review"]
    comment: str = Field(default="", max_length=2000)


@router.post("/{run_id}/{claim_id}/review")
def review(case_id: str, run_id: str, claim_id: str, body: Review,
           user=Depends(require_roles("police","forensic","prosecutor","admin")), conn=Depends(get_db)):
    finding(conn,case_id,run_id,claim_id)
    record = dict(decision=body.decision,comment=body.comment,reviewer=user["user_id"],reviewed_at=utc_now_iso())
    with conn:
        conn.execute("INSERT INTO media_reviews(run_id,claim_id,decision,comment,reviewer,reviewed_at) "
                     "VALUES(?,?,?,?,?,?)",(run_id,claim_id,*record.values()))
    return record


@router.get("/{run_id}/{claim_id}/preview")
def preview(case_id: str, run_id: str, claim_id: str, user=Depends(get_current_user), conn=Depends(get_db)):
    item = finding(conn,case_id,run_id,claim_id)
    source = item["source"]
    try:
        with verified_tempfile(conn,item["source_file_id"],user["user_id"]) as path:
            if source["modality"] == "video":
                cap = cv2.VideoCapture(str(path), cv2.CAP_FFMPEG)
                try:
                    if not cap.set(cv2.CAP_PROP_POS_FRAMES, source["frame_index"]):
                        raise HTTPException(422,"Frame unavailable")
                    ok, frame = cap.read()
                    if not ok:
                        raise HTTPException(422,"Frame unavailable")
                    ok, data = cv2.imencode(".jpg",frame)
                    if not ok:
                        raise HTTPException(422,"Frame unavailable")
                    return Response(data.tobytes(),media_type="image/jpeg",headers={"Cache-Control":"no-store"})
                finally:
                    cap.release()
            offset = stream_offsets(path)["audio"]
            start = (source["start_ms"]-offset)/1000
            duration = min(30,(source["end_ms"]-source["start_ms"])/1000)
            with tempfile.TemporaryDirectory() as tmp:
                wav = Path(tmp)/"preview.wav"
                # Trim on the same decoded sample timeline used by the detector.
                filters = (f"asetpts=PTS-STARTPTS,aresample=32000:async=1:first_pts=0,"
                           f"atrim=start={start}:duration={duration},asetpts=PTS-STARTPTS")
                subprocess.run(["ffmpeg","-nostdin","-loglevel","error","-i",str(path),"-map","0:a:0",
                    "-af",filters,"-t",str(duration),"-vn","-ac","1","-c:a","pcm_s16le",str(wav)],
                    capture_output=True,check=True,timeout=600)
                return Response(wav.read_bytes(),media_type="audio/wav",headers={"Cache-Control":"no-store"})
    except (FileTamperedError,LedgerCompromisedError) as exc:
        raise HTTPException(409,"Evidence failed verification") from exc
    except (OSError,subprocess.SubprocessError,KeyError,ValueError) as exc:
        raise HTTPException(422,"Source preview unavailable") from exc
