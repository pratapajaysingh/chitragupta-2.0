"""
Extraction Agent — reads evidence files and extracts structured data.

Supports: csv, xlsx, pdf, images (png/jpg/jpeg/webp), mp4 (via frame description).
For LLM-based extraction, calls the configured endpoint with appropriate prompts.
"""

from __future__ import annotations

import asyncio
import csv
import io
import json
import logging
import re
import subprocess
import tempfile
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from ..custody import get_verified_bytes
from ..db import get_connection
from .. import llm as llm_client
from .acoustic_client import acoustic_events
from .keyframes import select_keyframes
from .model_recovery import media_request, ModelUnavailable
from .timeline import mask_clock_meridiem_periods
import os

logger = logging.getLogger(__name__)


@dataclass
class RawExtraction:
    """Single extracted unit from an evidence file."""
    file_id: str
    source_ref: str          # e.g. "row 14", "page 3 paragraph 2", "frame 00:01:30"
    text: str                # extracted text
    entities_raw: list[str] = field(default_factory=list)   # raw entity mentions
    timestamps: list[str] = field(default_factory=list)     # extracted timestamps
    source_excerpt: str | None = None  # exact extracted page span or decoded statement/cell value


# ---------------------------------------------------------------------------
# File-type handlers
# ---------------------------------------------------------------------------

def _statement_column(headers):
    positions = [index for index, value in enumerate(headers)
                 if isinstance(value, str) and value.strip().casefold() == "statement"]
    return positions[0] if len(positions) == 1 else None


def _extract_csv(content: bytes, file_id: str) -> list[RawExtraction]:
    """Parse CSV and emit one extraction per data row (max 500 rows)."""
    extractions: list[RawExtraction] = []
    try:
        text = content.decode("utf-8-sig", errors="replace")
        reader = csv.DictReader(io.StringIO(text))
        headers = reader.fieldnames or []
        index = _statement_column(headers)
        statement_key = headers[index] if index is not None else None
        for i, row in enumerate(reader, start=2):  # row 1 is header
            if i > 501:
                break
            row_text = " | ".join(f"{k}: {v}" for k, v in row.items() if v)
            if not row_text.strip():
                continue
            extractions.append(RawExtraction(
                file_id=file_id,
                source_ref=f"row {i}",
                text=row_text,
                source_excerpt=(row.get(statement_key) or None) if statement_key is not None else None,
            ))
    except Exception as exc:
        logger.warning("CSV extraction error for %s: %s", file_id, exc)
        extractions.append(RawExtraction(
            file_id=file_id,
            source_ref="file",
            text=f"[CSV parse error: {exc}]",
        ))
    return extractions


def _extract_xlsx(content: bytes, file_id: str) -> list[RawExtraction]:
    """Parse XLSX and emit one extraction per non-empty row."""
    try:
        import openpyxl  # type: ignore
    except ImportError:
        return [RawExtraction(
            file_id=file_id,
            source_ref="file",
            text="[openpyxl not installed; cannot parse xlsx]",
        )]

    extractions: list[RawExtraction] = []
    try:
        wb = openpyxl.load_workbook(io.BytesIO(content), read_only=True, data_only=True)
        for sheet_name in wb.sheetnames:
            ws = wb[sheet_name]
            statement_index = None
            for i, row in enumerate(ws.iter_rows(values_only=True), start=1):
                if i > 1001:
                    break
                if i == 1:
                    statement_index = _statement_column(row)
                cells = [str(c) for c in row if c is not None and str(c).strip()]
                if not cells:
                    continue
                ref = f"sheet '{sheet_name}' row {i}"
                excerpt = None
                if statement_index is not None and i > 1 and statement_index < len(row):
                    value = row[statement_index]
                    if isinstance(value, str) and value.strip():
                        excerpt = value
                        column = openpyxl.utils.get_column_letter(statement_index + 1)
                        ref += f", statement cell {column}{i}"
                elif statement_index is None and len(cells) == 1 and row[0] == cells[0]:
                    excerpt = row[0]
                extractions.append(RawExtraction(
                    file_id=file_id,
                    source_ref=ref,
                    text=" | ".join(cells),
                    source_excerpt=excerpt,
                ))
        wb.close()
    except Exception as exc:
        logger.warning("XLSX extraction error for %s: %s", file_id, exc)
        extractions.append(RawExtraction(
            file_id=file_id,
            source_ref="file",
            text=f"[XLSX parse error: {exc}]",
        ))
    return extractions


_BADGE_ASSIGNMENT = re.compile(
    r"\b[Bb]adge (?P<badge>[A-Z]{1,3}-?\d+), assigned to (?:employee )?(?P<name>[A-Z][\w'-]+(?: [A-Z][\w'-]+)+), ")


async def _extract_pdf(content: bytes, file_id: str) -> list[RawExtraction]:
    """Read the PDF's text locally, then send it to the LLM in small pieces."""
    import io
    from pypdf import PdfReader

    def note(ref: str, text: str, excerpt: str | None = None) -> RawExtraction:
        return RawExtraction(file_id=file_id, source_ref=ref, text=text, source_excerpt=excerpt)

    try:
        pages = [page.extract_text() or "" for page in PdfReader(io.BytesIO(content)).pages]
    except Exception as exc:
        logger.warning("PDF read failed for %s: %s", file_id, exc)
        return [note("file", f"[PDF read error: {exc}]")]

    extractions: list[RawExtraction] = []
    # Keep requests bounded so a model can finish the complete JSON response.
    for number, page_text in enumerate(pages, start=1):
        if not page_text.strip():
            extractions.append(note(f"page {number}", "[No readable text on this page; it may be scanned]"))
        speaker = ""
        observed = ""
        in_statement = False
        sentence_pattern = r"\S[\s\S]*?(?:[.!?।॥](?=\s|$)|(?=\n\s*\n)|\Z)"
        for match in re.finditer(sentence_pattern, mask_clock_meridiem_periods(page_text)):
            raw_sentence = page_text[match.start():match.end()]
            sentence = " ".join(raw_sentence.split())
            starts_line = match.start() == 0 or page_text[match.start() - 1] == "\n"
            if re.fullmatch(r"Page\s+\d+\s+of\s+\d+", sentence, re.I):
                in_statement = False
                speaker = ""
                continue
            attribution = re.search(r"([A-Z][\w'-]+(?: [A-Z][\w'-]+){1,3}) states:", raw_sentence.splitlines()[-1])
            if not attribution:
                attribution = re.search(r"([A-Z][\w'-]+ [A-Z][\w'-]+) states:", sentence)
            # PDF text extraction often places each paragraph on a new line.
            # A speaker applies to their paragraph, not later narrative or testimony.
            first_person_continuation = in_statement and bool(
                re.match(r"(?:I|we|my|our)\b", sentence, re.I)
            )
            if starts_line and not attribution and not first_person_continuation:
                in_statement = False
                speaker = ""
            # A short unpunctuated full line is a heading: it ends the previous statement.
            offset = match.start()
            for line in raw_sentence.splitlines(keepends=True)[:-1]:
                line_starts = offset == 0 or page_text[offset - 1] == "\n"
                if line_starts and 0 < len(line.strip()) < 60 and line.strip()[-1] not in ".!?।॥:,":
                    in_statement = False
                    speaker = ""
                offset += len(line)
            if attribution:
                speaker = attribution.group(1)
                in_statement = True
            # Drop a heading glued on before "Name states:", so the name appears once.
            start = match.start()
            if attribution:
                opening = re.search(rf"^[ \t]*{re.escape(speaker)} states:", raw_sentence, re.M)
                if opening and opening.start():
                    start += opening.start()
                    sentence = " ".join(raw_sentence[opening.start():].split())
            ref = f"page {number}, chars {start}-{match.end()}"
            if in_statement:
                ref += ", statement"
            if speaker and in_statement:
                ref += f", speaker {speaker}"
            pronoun = re.match(r"(He|She)\b", sentence)
            if observed and pronoun and in_statement:
                ref += f", subject {observed}"
            sighting = re.search(r"\bI saw ([A-Z][\w'-]+ [A-Z][\w'-]+)\b", sentence)
            if sighting:
                observed = sighting.group(1)
            elif not pronoun:
                observed = ""
            # Badge assignment and badge use are separate claims: a log does not show who held it.
            badge = _BADGE_ASSIGNMENT.search(sentence)
            excerpt = page_text[start:match.end()]
            if badge and not in_statement:
                extractions.append(note(ref + ", badge assignment",
                    f"Badge {badge['badge']} is assigned to employee {badge['name']}.", excerpt))
                extractions.append(note(ref + ", badge use",
                    sentence[:badge.start()] + f"badge {badge['badge']} " + sentence[badge.end():], excerpt))
                continue
            extractions.append(note(ref, sentence, excerpt))
    return extractions


async def _vision_json(messages):
    # Explicit model selection prevents a text-only fallback on timeouts.
    model = os.getenv("VISION_MODEL", "").strip() or "qwen3.5:9b"
    return await llm_client.chat_json(messages, temperature=0.1, model=model)


async def _extract_image(content: bytes, file_id: str, file_type: str) -> list[RawExtraction]:
    """Extract text/entities from an image using LLM vision (base64 data URI)."""
    import base64
    mime_map = {"png": "image/png", "jpg": "image/jpeg", "jpeg": "image/jpeg", "webp": "image/webp"}
    mime = mime_map.get(file_type, "image/png")
    b64 = base64.b64encode(content).decode()
    data_uri = f"data:{mime};base64,{b64}"

    # Vision-capable models accept image_url in content
    messages = [
        {
            "role": "user",
            "content": [
                {
                    "type": "text",
                    "text": (
                        "You are a forensic analyst examining an image. "
                        "Extract all text visible in the image (OCR), any entities "
                        "(people, accounts, phone numbers, places, dates, amounts), "
                        "and describe any significant visual elements. "
                        "Return JSON: {\"text\": \"...\", \"entities_raw\": [...], \"timestamps\": [...]}. "
                        "Return ONLY the JSON object."
                    ),
                },
                {"type": "image_url", "image_url": {"url": data_uri}},
            ],
        }
    ]
    try:
        data = await _vision_json(messages)
        return [RawExtraction(
            file_id=file_id,
            source_ref="image",
            text=str(data.get("text", "")),
            entities_raw=list(data.get("entities_raw", [])),
            timestamps=list(data.get("timestamps", [])),
        )]
    except llm_client.LLMNotConfiguredError:
        return [RawExtraction(
            file_id=file_id,
            source_ref="image",
            text="[Image extraction requires LLM configuration]",
        )]
    except Exception as exc:
        logger.warning("Image LLM extraction failed for %s: %s", file_id, exc)
        return [RawExtraction(
            file_id=file_id,
            source_ref="image",
            text=f"[Image extraction error: {exc}]",
        )]


def stream_offsets(analysis_copy):
    """Map stream-local offsets to elapsed container playback milliseconds."""
    result = subprocess.run(["ffprobe", "-v", "error", "-show_entries",
        "format=start_time:stream=codec_type,start_time", "-of", "json", str(analysis_copy)],
        check=True, capture_output=True, timeout=60)
    info = json.loads(result.stdout)
    from decimal import Decimal
    origin = Decimal(info["format"]["start_time"])
    offsets = {}
    for stream in info["streams"]:
        kind = stream.get("codec_type")
        if kind in ("audio", "video") and kind not in offsets:
            offsets[kind] = round((Decimal(stream["start_time"]) - origin) * 1000)
    return offsets


def extract_audio_wav(analysis_copy: Path) -> Path | None:
    """Return the first audio stream as PCM WAV inside the temporary analysis directory."""
    wav = analysis_copy.with_name("audio.wav")
    try:
        result = subprocess.run(
            ["ffmpeg", "-nostdin", "-loglevel", "error", "-i", str(analysis_copy),
             "-map", "0:a:0", "-vn", "-af", "asetpts=PTS-STARTPTS,aresample=32000:async=1:first_pts=0",
             "-ac", "1", "-ar", "32000",
             "-c:a", "pcm_s16le", str(wav)],
            capture_output=True, timeout=600,
        )
        if result.returncode == 0:
            return wav
        detail = result.stderr.decode(errors="replace")
        if "matches no streams" not in detail and "matches no stream" not in detail:
            raise RuntimeError("Audio stream could not be decoded")
    except (FileNotFoundError, subprocess.TimeoutExpired) as exc:
        raise RuntimeError("Audio extraction unavailable") from exc
    wav.unlink(missing_ok=True)
    return None


async def _extract_video(content: bytes, file_id: str, file_type: str) -> list[RawExtraction]:
    """Analyse audio and describe selected OpenCV frames on the private vision model."""
    import base64

    extractions: list[RawExtraction] = []

    with tempfile.TemporaryDirectory() as tmpdir:
        vid_path = Path(tmpdir) / f"analysis.{file_type}"
        vid_path.write_bytes(content)

        # The acoustic detector can consume this derivative within the same temp scope.
        try:
            wav = await asyncio.to_thread(extract_audio_wav, vid_path)
        except RuntimeError as exc:
            wav = None
            extractions.append(RawExtraction(file_id=file_id, source_ref="audio", text=f"[{exc}]"))
        offsets = await asyncio.to_thread(stream_offsets, vid_path) if wav else {}
        local_review = os.getenv("MEDIA_LOCAL_REVIEW") == "1"
        model_path = os.getenv("WHISPER_MODEL_PATH", "").strip()
        if wav and model_path:
            try:
                from .speech import transcribe
                segments = await asyncio.to_thread(transcribe, wav, model_path)
                for segment in segments:
                    start = offsets["audio"] + segment["start_ms"]
                    end = offsets["audio"] + segment["end_ms"]
                    event = dict(segment, start_ms=start, end_ms=end)
                    extractions.append(RawExtraction(
                        file_id=file_id, source_ref=f"audio {start}-{end} ms",
                        text=json.dumps(event, ensure_ascii=False), timestamps=[f"{start} ms", f"{end} ms"]))
            except Exception as exc:
                logger.warning("Transcription unavailable for %s: %s", file_id, type(exc).__name__)
                extractions.append(RawExtraction(file_id=file_id, source_ref="audio",
                                                  text="[Speech transcription unavailable]"))
        if wav and local_review and not model_path:
            extractions.append(RawExtraction(file_id=file_id, source_ref="audio",
                                              text="[Local speech model not configured]"))
        if wav and not local_review:
            try:
                events = await media_request(lambda: acoustic_events(wav), "PANNS_TIMEOUT_SECONDS", 600)
                for event in events:
                    start = offsets["audio"] + event["start_ms"]
                    end = offsets["audio"] + event["end_ms"]
                    event = dict(event, start_ms=start, end_ms=end)
                    extractions.append(RawExtraction(
                        file_id=file_id, source_ref=f"audio {start}-{end} ms",
                        text=json.dumps(event), timestamps=[f"{start} ms", f"{end} ms"],
                    ))
            except Exception as exc:
                logger.warning("Audio detector unavailable for %s: %s", file_id, type(exc).__name__)
                extractions.append(RawExtraction(file_id=file_id, source_ref="audio",
                    text="[Acoustic detection unavailable]"))
        try:
            frames = await asyncio.to_thread(select_keyframes, vid_path)
        except Exception as exc:
            logger.warning("Keyframe extraction failed for %s: %s", file_id, exc)
            frames = []
        if not frames:
            return extractions + [RawExtraction(
                file_id=file_id,
                source_ref="video",
                text="[No frames extracted from video]",
            )]

        if not offsets:
            offsets = await asyncio.to_thread(stream_offsets, vid_path)
        for frame in frames:
            media_ms = offsets["video"] + frame.ms - frames[0].ms
            ts_str = f"{frame.index} at {media_ms} ms"
            if local_review:
                reason = "Opening frame" if frame.index == frames[0].index else "Visual change"
                extractions.append(RawExtraction(file_id=file_id, source_ref=f"frame {ts_str}",
                    text=f"{reason} selected for manual review. No visual interpretation.",
                    timestamps=[f"{media_ms} ms"]))
                continue
            b64 = base64.b64encode(frame.jpeg).decode()
            data_uri = f"data:image/jpeg;base64,{b64}"

            messages = [
                {
                    "role": "user",
                    "content": [
                        {
                            "type": "text",
                            "text": (
                                f"Describe visible details in CCTV frame {ts_str}. "
                                "Include visible objects, positions, postures and legible text. "
                                "Avoid guessing identities, intent, sounds or off-camera causes. "
                                "Return JSON: {\"text\": \"...\", \"entities_raw\": [...]}. "
                                "Return ONLY the JSON."
                            ),
                        },
                        {"type": "image_url", "image_url": {"url": data_uri}},
                    ],
                }
            ]
            try:
                data = await media_request(
                    lambda: _vision_json(messages),
                    "VISION_TIMEOUT_SECONDS", os.getenv("LLM_TIMEOUT_SECONDS", "60"))
                if not isinstance(data, dict) or not isinstance(data.get("text"), str) or not data["text"].strip():
                    raise ValueError("Vision model returned no observation")
                extractions.append(RawExtraction(
                    file_id=file_id,
                    source_ref=f"frame {ts_str}",
                    text=str(data.get("text", "")),
                    entities_raw=list(data.get("entities_raw", [])),
                    timestamps=[f"{media_ms} ms"],
                ))
            except ModelUnavailable:
                extractions.append(RawExtraction(file_id=file_id, source_ref=f"frame {ts_str}",
                    text="[Vision model unavailable; remaining frames skipped]"))
                break
            except llm_client.LLMNotConfiguredError:
                extractions.append(RawExtraction(
                    file_id=file_id,
                    source_ref=f"frame {ts_str}",
                    text="[Frame description requires LLM configuration]",
                ))
                break
            except Exception as exc:
                logger.warning("Frame %s extraction failed for %s: %s", ts_str, file_id, exc)
                extractions.append(RawExtraction(
                    file_id=file_id,
                    source_ref=f"frame {ts_str}",
                    text=f"[Frame extraction error: {exc}]",
                ))

    return extractions or [RawExtraction(
        file_id=file_id,
        source_ref="video",
        text="[No content extracted from video]",
    )]


# ---------------------------------------------------------------------------
# Public API
# ---------------------------------------------------------------------------

async def extract_file(
    file_id: str,
    file_type: str,
    content: bytes,
) -> list[RawExtraction]:
    """
    Dispatch extraction to the correct handler based on file_type.

    Args:
        file_id: Evidence file ID (e.g. "EV-0001").
        file_type: Normalized file type string (e.g. "csv", "pdf", "png").
        content: Raw decrypted file bytes.

    Returns:
        List of RawExtraction objects.
    """
    ft = file_type.lower().strip(".")

    if ft == "csv":
        return _extract_csv(content, file_id)
    elif ft in ("xlsx", "xls"):
        return _extract_xlsx(content, file_id)
    elif ft == "pdf":
        return await _extract_pdf(content, file_id)
    elif ft in ("png", "jpg", "jpeg", "webp", "bmp", "gif"):
        return await _extract_image(content, file_id, ft)
    elif ft in ("mp4", "avi", "mkv", "mov", "webm"):
        return await _extract_video(content, file_id, ft)
    else:
        # Generic text fallback
        try:
            text = content.decode("utf-8", errors="replace")
            return [RawExtraction(
                file_id=file_id,
                source_ref="file",
                text=text[:8000],
            )]
        except Exception:
            return [RawExtraction(
                file_id=file_id,
                source_ref="file",
                text=f"[Unsupported file type: {ft}]",
            )]


async def run_extraction(
    case_id: str,
    file_id: str,
    user_id: str,
    run_id: str,
) -> list[dict]:
    """
    Full extraction pipeline for one file:
    1. Verify and load the evidence file.
    2. Dispatch to the correct extractor.
    3. Return list of raw extraction dicts (for DB storage).
    """
    conn = get_connection()
    try:
        # Load file metadata
        row = conn.execute(
            "SELECT file_type FROM evidence_files WHERE file_id = ? AND case_id = ?",
            (file_id, case_id),
        ).fetchone()
        if not row:
            raise ValueError(f"Evidence file {file_id} not found in case {case_id}")

        file_type = row["file_type"]

        # Get verified plaintext
        content = get_verified_bytes(conn, file_id, user_id)
    finally:
        conn.close()

    extractions = await extract_file(file_id, file_type, content)

    return [
        {
            "run_id": run_id,
            "file_id": e.file_id,
            "source_ref": e.source_ref,
            "extracted_text": e.text,
            "entities_json": json.dumps(e.entities_raw),
            "timestamps_json": json.dumps(e.timestamps),
            "source_excerpt": e.source_excerpt,
        }
        for e in extractions
    ]
