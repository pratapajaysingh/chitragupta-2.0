import asyncio
import json
import time
from types import SimpleNamespace

import pytest

from app import llm
from app.agents import coordinator


def test_provider_outage_and_fallback(monkeypatch):
    calls = []
    active = peak = 0

    async def create(model, **kwargs):
        nonlocal active, peak
        active += 1
        peak = max(active, peak)
        calls.append(model)
        await asyncio.sleep(.03)
        active -= 1
        if model == "primary":
            raise TimeoutError()
        return SimpleNamespace(choices=[SimpleNamespace(message=SimpleNamespace(content="ok"))])

    async def close():
        pass

    client = SimpleNamespace(close=close, with_options=lambda **kw: client,
                             chat=SimpleNamespace(completions=SimpleNamespace(create=create)))
    monkeypatch.setattr(llm, "_get_client", lambda settings: client)
    monkeypatch.setattr(llm, "get_settings", lambda: SimpleNamespace(
        llm_model="primary", llm_base_url="offline", llm_timeout_seconds=1))
    monkeypatch.setattr(llm, "_next_call", 0)
    monkeypatch.setattr(llm, "_breakers", {})
    monkeypatch.setenv("LLM_RPM", "1000000")
    monkeypatch.setenv("LLM_FALLBACK_MODEL", "backup")
    monkeypatch.setenv("LLM_MAX_CONCURRENT_REQUESTS", "2")
    monkeypatch.setenv("LLM_CIRCUIT_BREAKER_THRESHOLD", "3")

    async def exercise():
        for _ in range(3):
            assert await llm.chat([]) == "ok"
        assert await asyncio.gather(*(llm.chat([]) for _ in range(5))) == ["ok"] * 5
        with pytest.raises(llm.LLMTimeoutError):
            await llm.chat([], model="primary")

    asyncio.run(exercise())
    assert calls.count("primary") == 3
    assert peak <= 2


def test_duplicate_start_and_deadline(client, officer_headers, monkeypatch):
    case = client.post("/cases", json={"name":"Deadline"}, headers=officer_headers).json()["case_id"]
    path = "/cases/" + case
    async def slow(*args):
        await asyncio.sleep(2)
    monkeypatch.setattr(coordinator, "_run_pipeline", slow)
    monkeypatch.setenv("ANALYSIS_TIMEOUT_SECONDS", "0.4")
    def start():
        return client.post(path + "/analyze", headers=officer_headers).json()["run_id"]
    first = start()
    assert start() == first
    time.sleep(.55)
    status = client.get(path + "/analysis/status", headers=officer_headers).json()
    assert status["status"] == "failed" and "deadline" in status["error_detail"]


def test_resume_pdf(client, officer_headers, judge_headers, monkeypatch):
    import os
    from pathlib import Path
    case = client.post("/cases", json={"name":"Recovery"}, headers=officer_headers).json()["case_id"]
    path = "/cases/" + case
    import io
    from pypdf import PdfWriter
    from pypdf.generic import DictionaryObject, NameObject, DecodedStreamObject
    pdf = PdfWriter()
    page = pdf.add_blank_page(width=600, height=700)
    font = DictionaryObject({NameObject("/Type"):NameObject("/Font"),
        NameObject("/Subtype"):NameObject("/Type1"), NameObject("/BaseFont"):NameObject("/Helvetica")})
    page[NameObject("/Resources")] = DictionaryObject({NameObject("/Font"):
        DictionaryObject({NameObject("/F1"):font})})
    stream = DecodedStreamObject()
    stream.set_data(b"BT /F1 10 Tf 25 640 Td " + b" ".join(
        f"0 -20 Td (Witness {i} visited the station at 12:0{i}.) Tj".encode()
        for i in range(9)) + b" ET")
    page[NameObject("/Contents")] = stream
    buf = io.BytesIO()
    pdf.write(buf)
    pdf = Path(os.environ["REPLAY_PDF"]).read_bytes() if os.getenv("REPLAY_PDF") else buf.getvalue()
    assert client.post(path + "/evidence", files={"upload":("test.pdf", pdf)},
                       headers=officer_headers).status_code == 201
    seen = []
    offline = True
    compared = []

    async def respond(messages, **kw):
        if "Classify independent" in messages[0]["content"]:
            rows = json.loads(messages[1]["content"])
            seen.extend(r["text"] for r in rows)
            if offline and len(seen) > 4:
                raise llm.LLMTimeoutError()
            return {"items":[dict(index=i, entities=[]) for i in range(len(rows))]}
        if "independent pair" in messages[0]["content"]:
            pairs = json.loads(messages[1]["content"])
            compared.extend(pairs.values())
            if offline:
                raise llm.LLMTimeoutError()
            return {key: False for key in pairs}
        return {"verdict":"explained_away", "reasoning":"simulated review"}

    monkeypatch.setattr(llm, "chat_json", respond)
    monkeypatch.setenv("PDF_CLASSIFICATION_BATCH_SIZE", "4")

    def analyze():
        run = client.post(path + "/analyze", headers=officer_headers).json()["run_id"]
        for _ in range(100):
            status = client.get(path + "/analysis/status?run_id="+run, headers=officer_headers).json()
            if status["completed_at"]:
                return status
            time.sleep(.03)
        pytest.fail("Analysis never terminated")

    first = analyze()
    assert first["status"] == "partial"
    assert "PDF classification timeout after retry" in first["error_detail"]
    if os.getenv("REPLAY_PDF"):
        assert "Comparison timeout after retry" in first["error_detail"]
    report = client.get(path + "/analysis/result", headers=judge_headers).json()
    assert "PARTIAL ANALYSIS" in client.get(path + "/report/download", headers=judge_headers).text
    assert report["analysis_status"] == "partial" and report["unverified"]
    offline = False
    completed = set(seen[:4])
    seen.clear()
    recovered = analyze()
    assert recovered["status"] == "completed", recovered["error_detail"]
    assert seen and completed.isdisjoint(seen)
    updated = client.get(path + "/analysis/result", headers=judge_headers).json()
    assert len(updated["all_claims"]) == len(report["all_claims"])
    if compared:
        compared.clear()
        seen.clear()
        assert analyze()["status"] == "completed"
        assert not compared and not seen
    assert {c["claim_id"] for c in updated["all_claims"]} == set(updated["global_case_state"]["claim_ids"])


def test_both_models_down_then_recover(monkeypatch):
    calls = []
    offline = True

    async def create(model, **kw):
        calls.append(model)
        if offline:
            await asyncio.sleep(10)
        return SimpleNamespace(choices=[SimpleNamespace(message=SimpleNamespace(content='{"P0":false}'))])

    async def close():
        pass

    transport = SimpleNamespace(close=close, with_options=lambda **kw: transport,
                                chat=SimpleNamespace(completions=SimpleNamespace(create=create)))
    monkeypatch.setattr(llm, "_get_client", lambda settings: transport)
    monkeypatch.setattr(llm, "get_settings", lambda: SimpleNamespace(
        llm_model="primary", llm_base_url="offline", llm_timeout_seconds=.02))
    monkeypatch.setattr(llm, "_next_call", 0)
    monkeypatch.setattr(llm, "_breakers", {})
    monkeypatch.setenv("LLM_RPM", "1000000")
    monkeypatch.setenv("LLM_CIRCUIT_BREAKER_THRESHOLD", "1")
    monkeypatch.setenv("LLM_CIRCUIT_BREAKER_COOLDOWN", "1")
    monkeypatch.setenv("LLM_FALLBACK_MODEL", "backup")

    async def exercise():
        nonlocal offline
        for _ in range(10):
            with pytest.raises(llm.LLMTimeoutError):
                await llm.chat_json([])
        assert calls == ["primary", "backup"]
        offline = False
        await asyncio.sleep(1.05)
        assert await llm.chat_json([]) == {"P0":False}
        assert calls == ["primary", "backup", "primary"]

    asyncio.run(asyncio.wait_for(exercise(), 3))


def test_tampered_evidence_fails_with_integrity_message(test_db, monkeypatch):
    from app.agents import coordinator
    from app.custody import FileTamperedError
    user_id = test_db.execute("SELECT user_id FROM users LIMIT 1").fetchone()[0]
    case_id = "CASE-" + __import__("uuid").uuid4().hex[:8]
    test_db.execute("INSERT INTO cases VALUES (?,?,?,?)", (case_id, "Tampered evidence", user_id, "2026-01-01"))
    run_id = coordinator._create_run(test_db, case_id, user_id)
    monkeypatch.setattr(coordinator, "_get_evidence_files", lambda *_: [{"file_id":"EV-0001", "file_type":"pdf"}])
    async def tampered(*args):
        raise FileTamperedError("hash_mismatch")
    monkeypatch.setattr(coordinator, "run_extraction", tampered)
    asyncio.run(coordinator._run_pipeline(case_id, run_id, user_id))
    status = coordinator.get_analysis_status(case_id, run_id)
    assert status["status"] == "failed"
    assert "SHA-256 integrity check" in status["error_detail"]
    assert "upload the original again" in status["error_detail"]
