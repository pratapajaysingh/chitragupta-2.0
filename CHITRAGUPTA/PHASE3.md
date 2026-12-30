# Phase 3 acceptance sheet

Each sentence is original fictional evidence on PDF page 1. Each positive link must cite its file, page, claim and exact quote. Reject reversed links and unsupported allegations in every case. Expect distinct entities and no conflicts unless specified. Check each exported report against the corresponding timeline, graph and flags. Scores require manual verification.

|Case|Evidence or fixture|Expected result and exclusions|
|---|---|---|
|Inventory|Mira Das carried box RX-23 at 09:10. Box RX-23 was missing at 09:30.|Mira Das → RX-23 carried. No theft inference.|
|Departure|Ravi Sen left the depot at 10:15. Ravi Sen was inside the depot at 10:15.|Ravi Sen → depot departure. Review both statements for conflict.|
|Names|Nila Shah saw Neela Shah at 11:10.|Nila Shah → Neela Shah observed. Keep different.|
|Badge|Badge AB-41 was assigned to Tara Roy. Isha Das carried badge AB-41 at 12:30.|Isha Das → AB-41 carried. Assignment does not establish Tara Roy's presence.|
|Identifiers|Anil Rao carried box RX-12. Anil Rao did not carry box RX-21.|Anil Rao → RX-12 only. Keep RX-21 separate.|
|Hindi|रीना ने लाल पेटी उठाई।|रीना → लाल पेटी took. Preserve script.|
|Hinglish|Sam ne Jo ko nahi dekha.|Sam and Jo separate. No observation.|
|Dates|Uma Roy left the hall on 2026-04-01 at 08:15. Uma Roy entered the hall on 2026-04-02 at 08:15.|Uma Roy → hall movement. Two dates, no conflict.|
|Media|Seven seconds of red then blue with seeded pink noise from 500 ms, speech from 1000 ms and a synthetic boom at 4500 ms.|Red at 0 ms, blue at 2000 ms. Expect “Please open the door” and an explosion-class sound within 500 ms of each onset. No inferred speaker, person or cause. Cite elapsed time.|
|Network|Two PDFs, each with six distinct named observers of Dev Rao.|Twelve separate witnesses → Dev Rao observed. No witness-to-witness links. Check both file IDs.|

## Results on 30 December 2026

The final benchmark used a new disposable database and vault with one fresh case per fixture. I selected the configured fallback `nvidia/nemotron-3.5-lightning-30b-a3b` as the sole text model, with a 15-second request timeout and a 300-second investigation limit. Earlier mixed-model trials included repeated primary timeouts. These settings were temporary. Wall time below starts before the analyze request and includes polling, excluding upload and subsequent downloads.

|Fixture|Seconds|Observed result|
|---|---:|---|
|Inventory|3.07|Miss. The report quoted the source, but the graph omitted Mira Das and the carrying link.|
|Departure|4.07|Both movement and presence appeared. The expected conflict was missed.|
|Names|2.04|Two people, one correctly directed observation.|
|Badge|4.06|Correct assignment and carrying directions. No presence attributed to the assignee.|
|Identifiers|4.08|Separate objects. The denied link appeared only as co-occurrence.|
|Hindi|2.04|Both original labels and the directed pickup appeared.|
|Hinglish|2.03|Two names, co-occurrence only.|
|Dates|4.07|No false conflict. Both dates survived in the quotes. Both timeline keys were only 08:15.|
|Media|0.52|Partial. Local review selected frames at 0 and 2000 ms. No local speech checkpoint.|
|Network|23.54|13 nodes and all 12 directed observations across two files, no extra links.|
|Pharmacy fresh|20.44|25 claims, 23 candidate comparisons, one surviving conflict and one pending review.|
|Pharmacy cached|0.51|Same case and model, completed again. A warm rerun after success is separate from recovery after interruption.|

Nine of ten fresh runs completed. Completion does not measure extraction accuracy. The 95/100 target remains unverified. No unsupported accusation, cross-case artifact or undetected file mismatch was observed in these checks. The suite cannot establish legal acceptance or comprehensive access isolation.

All ten sets of saved artifacts passed the consistency checks for case and run IDs, report digests, published inventory, text citations, directed-edge quotes, flag references and timeline sources. The checker deliberately returns a failing exit status for the partial media run. It cannot detect a missing expected edge on its own.

## Verification coverage

- The temporary vault tests reproduce a sharing violation on claims and entities. Two failures recover on the third open. Persistent failures return 503 with a retry hint. The cause of the original Windows lock remains unknown.
- The pharmacy replay used the supplied fictional validation PDF 002 with simulated provider failures to check partial output, retries, checkpoint reuse and recovery. The live timing comparison used a separate fresh run.
- All four seeded roles can list and download verified evidence. Police, forensic and admin roles can upload and review flags. Judge and admin roles can export reports. Judges cannot submit investigator decisions. Access is role based. No per-investigator case assignment policy was added.
- Disposable tests checked upload, verification and download logs, failed integrity checks, denied downloads, altered report detection, and same, different and skipped identity decisions after reload and JSON export.
- At 390 CSS pixels the evidence, timeline, contradictions, graph and report tabs fit the viewport. Separate browser fixtures of 50, 100 and 250 nodes with two outgoing links each rendered in 58, 48 and 65 ms respectively in a single sample through the next animation frame. No 2D node bounding boxes overlapped or exceeded the SVG bounds. Keyboard selection worked. Only 28, 36 and 15 captions were simultaneously visible in 3D. Crossings and label visibility remain limitations.
- The synthetic clip contained a red-to-blue cut and pink noise delayed 500 ms, verified independently. The standalone hash-verified PANNs model passed silence and pink-noise controls. Full media attempts returned HTTP 503 from the vision service. The final ten-case run used local frame review, which skips vision and acoustic inference. No positive-event recall, noisy speech accuracy or end-to-end pretrained media score was established.
- Final suite results were 235 Python passes, one acoustic skip in the main environment, one missing PDF deselected, and 149 warnings. In a separate Python environment, the original two acoustic tests plus a pink noise control passed. All 10 Node tests passed. The missing PDF is CASE-TEST-001. Its CSV directory is a different fixture. The available 002 and 003 PDF tests ran.

## Reproduction

Start a fresh loopback server with disposable DB_PATH, STORAGE_DIR, VAULT_DIR, MASTER_KEY and JWT_SECRET, VAULT_AUTOSYNC=0 and the four demo users seeded. Use the same temporary environment for seeding and serving. Set the model and time limits above and MEDIA_LOCAL_REVIEW=1. The text provider receives the fictional document contents. Install ReportLab for PDF generation and FFmpeg and eSpeak NG for the media fixture. Choose a TrueType font with Devanagari glyphs. Run from the project directory, choosing an unused output directory.

```bash
python3 -m scripts.phase3_qa /tmp/phase3-results --port 8155 \
  --font /usr/share/fonts/google-droid-sans-fonts/DroidSansDevanagari-Regular.ttf \
  --pharmacy sample_cases/CASE-VALIDATION-002_EVIDENCE.pdf
python3 -m scripts.check_phase3 /tmp/phase3-results
REPLAY_PDF="$PWD/sample_cases/CASE-VALIDATION-002_EVIDENCE.pdf" python3 -m pytest -q tests/test_investigation_recovery.py
VALIDATION_PDFS="$PWD/sample_cases" python3 -m pytest -q -rs tests -k 'not CASE-TEST-001'
node --test tests/*.cjs
```

The runner saves status, progress transitions, timings, graph, timeline, flags, structured analysis and downloaded text. Browser screenshots and print previews were captured separately. Compare the results with the expected sheet above before scoring. Shut down the isolated server when finished.
