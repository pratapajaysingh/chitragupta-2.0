import asyncio
import wave
from types import SimpleNamespace
from app.agents import claims_builder, extractor, network, speech, timeline, findings


def test_devanagari_and_hinglish():
    meta = {"p": dict(label="मीरा", type="person"), "b": dict(label="काली पेटी", type="device"),
            "w": dict(label="Sam", type="person"), "a": dict(label="Jo", type="person")}
    def infer(text, left="p", right="b"):
        return network._infer_relation(text, left, right, meta)
    assert infer("मीरा ने काली पेटी उठाई।") == "took"
    assert infer("मीरा ने काली पेटी नहीं उठाई।") == "mentioned_together"
    assert infer("मीरा ने काली पेटी उठाई होगी।") == "mentioned_together"
    assert infer("Sam ne Jo ko dekha.", "w", "a") == "observed"
    assert infer("Sam ne Jo ko nhi dekha.", "w", "a") == "mentioned_together"
    assert network._entity_text("काला") != network._entity_text("काली")
    assert claims_builder._source_entities([dict(type="person", value="मीर")], "मीरा") is None
    assert timeline.approximate(dict(when="07:30", text="लगभग 07:30 पर"))
    assert findings.LIMIT.search("पहचान नहीं हो सकी")


def test_hindi_sentence_boundaries(monkeypatch):
    import pypdf
    text = "दुकान बंद थी। दरवाज़ा खुला था।"
    monkeypatch.setattr(pypdf, "PdfReader", lambda _: SimpleNamespace(
        pages=[SimpleNamespace(extract_text=lambda: text)]))
    rows = asyncio.run(extractor._extract_pdf(b"sample", "F"))
    assert [r.text for r in rows] == ["दुकान बंद थी।", "दरवाज़ा खुला था।"]
    assert rows[0].source_ref != rows[1].source_ref


def test_unidentified_roles_do_not_merge_across_claims():
    entities = [dict(name="courier", key="DEVICE-courier", entity_type="device")]
    rows = [dict(claim_id=i, text="I could not identify the courier.", entities=["DEVICE-courier"])
            for i in ("A","B")]
    network._restore_mentions(rows, entities)
    network._restore_mentions(rows, entities)
    nodes, _, _ = network._build_graph(rows, entities)
    assert len(nodes) == 2 and all(n["type"] == "unknown_person" for n in nodes.values())


def test_alignment_excludes_other_files_and_end_boundary():
    def frame(t, file="f"):
        return dict(claim_id=str(t), source_file_id=file, source=dict(modality="video", start_ms=t))
    audio = dict(claim_id="speech", source_file_id="f", source=dict(modality="audio", start_ms=200, end_ms=500))
    rows = [frame(500), frame(300,"g"), frame(200), audio, frame(440), frame(199)]
    assert speech.aligned_frames(rows) == [dict(file_id="f", audio="speech", frames=["200", "440"])]


def test_transcript_clamped_to_actual_recording(tmp_path, monkeypatch):
    wav = tmp_path / "a.wav"
    with wave.open(str(wav),"wb") as stream:
        stream.setparams((1,2,8000,0,"NONE","NONE"))
        stream.writeframes(bytes(16000))
    segments = [SimpleNamespace(text=" words ",start=-.2,end=1.5),
                SimpleNamespace(text="invalid",start=1.2,end=2)]
    engine = SimpleNamespace(transcribe=lambda *args, **kwargs:(segments, SimpleNamespace(language="en")))
    monkeypatch.setattr(speech,"_model",lambda _:engine)
    rows = speech.transcribe(wav,str(tmp_path))
    assert [(r["start_ms"], r["end_ms"], r["transcript"]) for r in rows] == [(0,1000,"words")]


def test_report_links_both_statements():
    claims = [dict(claim_id=i, source_file_id="F", source_ref="page "+i, text="Account") for i in ("1","2")]
    data = findings.findings(dict(all_claims=claims, contradictions_pending=[
        dict(claim_a="1",claim_b="2",flag_id="Q",description="Check accounts")]))
    assert all("page "+i in data["observations"][0] for i in ("1","2"))
