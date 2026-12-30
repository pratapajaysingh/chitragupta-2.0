import asyncio
import os
import re
from pathlib import Path
import pytest
from app.agents import extractor, identity, network, contradiction, timeline, claims_builder, skeptic


def test_identity_constraints():
    meta = {k:dict(label="RX-23", type="device") for k in ("D1","D2")}
    claims = [dict(text="Box RX-23 was checked.", entities=list(meta), source_file_id="F", source_ref="page 1")]
    resolve = lambda rows: identity.resolve_identities(meta,claims,{},set(),rows)
    assert len(resolve([]).aliases)==1
    assert not resolve([dict(entity_a="D1",entity_b="D2",decision="different")]).aliases
    meta["D2"]["label"]="RX-24"
    assert not resolve([dict(entity_a="D1",entity_b="D2",decision="same")]).aliases


def test_reverse_order():
    entities=[dict(key="DEVICE-bag",name="bag",entity_type="device"),
              dict(key="PERSON-zoe",name="Zoe",entity_type="person")]
    claims=[dict(claim_id="A",entities=[x["key"] for x in entities],text="Zoe carried a bag.")]
    _, edges, _=network._build_graph(claims,entities)
    assert edges[0]["directed"] and edges[0]["source"]=="PERSON-zoe"
    assert edges[0]["quotes"][0]["text"]==claims[0]["text"]
    assert contradiction._parse_iso("2026-01-01T09:30").tzinfo is None


def test_batch_and_quota(monkeypatch):
    calls=[]
    async def quota(*args,**kwargs):
        calls.append(1)
        raise claims_builder.llm_client.LLMError("429")
    monkeypatch.setattr(claims_builder.llm_client,"chat_json",quota)
    rows=[dict(file_type="pdf",file_id="EV",source_ref=str(i),extracted_text="source") for i in range(8)]
    results=asyncio.run(claims_builder._pdf_batches(rows+rows))
    assert len(calls)==1 and len(results)==8 and all("429" in x["analysis_error"] for x in results.values())


@pytest.mark.parametrize("name,expected,kind",[
    ("CASE-TEST-001",{"21:00","21:05","21:09","21:15"},None),
    ("CASE-VALIDATION-002",{"19:10","19:16","19:18","19:20","19:21","19:24","19:30"},"departure"),
    ("CASE-VALIDATION-003",{"13:45","14:00","14:05","14:08","14:14","14:16","14:18","14:20","14:22","14:25","14:30"},"possession")])
def test_documents(name,expected,kind,monkeypatch):
    folder=os.getenv("VALIDATION_PDFS")
    if not folder:
        pytest.skip("Set VALIDATION_PDFS to the evidence directory")
    pdf=Path(folder)/(name+"_EVIDENCE.pdf")
    records=asyncio.run(extractor._extract_pdf(pdf.read_bytes(),"EV-0001"))
    claims=[]
    # Fixed vocabulary substitutes only for the remote entity classifier.
    entities=[]
    for label in ("Dev Malik","Arjun Rao","Leena Kapoor","Meera Shah","Noor Ali","Priya Sen","Kabir Sen",
                  "reception desk","archive room","stockroom","loading bay","shop","red backpack","black mobile phone"):
        if not any(label in r.text for r in records):
            continue
        typ="person" if label.istitle() else "device" if label in ("black mobile phone","red backpack") else "place"
        entities.append(dict(name=label,key=typ.upper()+"-"+label.lower().replace(" ","-"),entity_type=typ))
    for i,r in enumerate(records):
        clock=re.search(r"\b\d\d:\d\d\b",r.text)
        claims.append(dict(claim_id=str(i),text=r.text,when=clock[0] if clock else None,
            source_ref=r.source_ref,source_file_id=r.file_id,
            entities=[e["key"] for e in entities if e["name"].lower() in (r.text+" "+r.source_ref).lower()]))
    network._restore_mentions(claims,entities)
    nodes,edges,aliases=network._build_graph(claims,entities)
    for c in claims:
        c["entities"]=[aliases.get(k,k) for k in c["entities"] if aliases.get(k,k) in nodes]
    events=[e for c in claims for e in timeline.expand_events(c)]
    flags=contradiction._detect_conflicts(claims,15)
    print(name,len(records),len(events),len(nodes),len(edges),[(f["conflict_type"],f["claim_a"],f["claim_b"]) for f in flags])
    assert expected=={e["when"] for e in events}
    assert nodes and edges and all(e["source"] in nodes and e["target"] in nodes and e["quotes"] for e in edges)
    if not kind:
        assert not flags
        return
    f=next(x for x in flags if x["conflict_type"]==kind)
    monkeypatch.setattr(skeptic,"_case_claims",lambda case:claims)
    monkeypatch.setattr(skeptic,"_load_claim_text",lambda case,i:claims[int(i)]["text"])
    assert asyncio.run(skeptic._review_flag("test",dict(f, flag_id="F")))=="survived"
    if kind=="possession":
        assert all(claims[int(f[k])]["when"]=="14:18" for k in ("claim_a","claim_b"))
        assert [e["when"] for e in events if e["event_status"]=="scheduled"]==["14:25"]


def test_new_document():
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
    stream.set_data(b"BT /F1 10 Tf 25 640 Td (Rina entered the depot at 08:35.) Tj "
                    b"0 -20 Td (Rina did not enter the depot at 08:35.) Tj "
                    b"0 -20 Td (Rina was scheduled to enter the depot at 08:40.) Tj "
                    b"0 -20 Td (Page 1 of 1) Tj ET")
    page[NameObject("/Contents")] = stream
    buf = io.BytesIO()
    pdf.write(buf)
    rows = asyncio.run(extractor._extract_pdf(buf.getvalue(), "EV-0001"))
    claims=[dict(text=r.text, claim_id=str(i), when=re.search(r"\d\d:\d\d", r.text)[0],
                 entities=["PERSON-rina"]) for i,r in enumerate(rows)]
    assert len(claims)==3 and all("Page 1 of 1" not in c["text"] for c in claims)
    assert [f["conflict_type"] for f in contradiction._detect_conflicts(claims,15)]==["movement"]
    assert timeline.expand_events(claims[-1])[0]["event_status"]=="scheduled"


def test_too_many_requests(monkeypatch):
    from app import llm
    from types import SimpleNamespace
    clock=[0.0]
    calls=[]
    async def sleep(delay):
        clock[0]+=delay
    async def fail(**kwargs):
        calls.append(clock[0])
        exc=RuntimeError()
        exc.status_code=429
        exc.response=SimpleNamespace(headers={"retry-after":"3"})
        raise exc
    async def close():
        pass
    client=SimpleNamespace(close=close,with_options=lambda **kwargs:client,
                           chat=SimpleNamespace(completions=SimpleNamespace(create=fail)))
    monkeypatch.setattr(llm,"_get_client",lambda settings:client)
    monkeypatch.setattr(llm,"get_settings",lambda:SimpleNamespace(llm_model="test",llm_base_url="offline",llm_timeout_seconds=120))
    monkeypatch.setattr(llm,"time",SimpleNamespace(monotonic=lambda:clock[0]))
    monkeypatch.setattr(llm,"asyncio",SimpleNamespace(sleep=sleep,wait_for=asyncio.wait_for))
    monkeypatch.setattr(llm,"_next_call",0)
    monkeypatch.setattr(llm,"_blocked_until",0)
    monkeypatch.setenv("LLM_RPM","60")
    monkeypatch.setenv("LLM_MAX_RETRIES","2")
    for _ in range(2):
        with pytest.raises(llm.LLMError,match="429"):
            asyncio.run(llm.chat([]))
    assert calls==[0,3,6]
