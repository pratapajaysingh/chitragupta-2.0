# Chitragupta acceptance follow-up review

Overall acceptance remains open. The checkout was on `main` at `8e2ea06`, whose parent is the stated base `304154c`. This increment leaves main in place. The live inputs were committed fictional text fixtures. The original media and extraction fixture blob was `a1d19de009a44510059edeb8d06b80e03d6dc132`, available at `8e2ea06`. The 14 written pairs were frozen in a separate fixture-only repository at blob `ca337ddd01324209b5c990da6d9fbee527df1a4b`. Exact commands and the run ledger are in [IMPLEMENTATION_PROGRESS.md](../../IMPLEMENTATION_PROGRESS.md#acceptance-follow-up).

## Measured live results

All stages had a cap of 1,500 completion tokens per request, an 80-second stage deadline, a 30-second request deadline, one transport request at a time, and zero retries. The benchmark carried forward the provider stop state between stages. No stage hit a deadline, provider error or stop condition.

| Stage | Returned / cap | Validated or projected outcome | Prompt / completion tokens | Time |
|---|---:|---|---:|---:|
| Written-to-media | 4/4 | 4 validated, 2 matching references | 1,658 / 922 | 38.384 s |
| Written | 4/4 | 14 validated | 2,484 / 2,796 | 54.354 s |
| Withheld extraction windows | 3/3 | 3 returned, 9/9 labelled temporal fields matched after projection | 1,211 / 739 | 32.571 s |

### Written-to-media

The archived prompt exposed a claim ID and an artifact ID but supplied no mapping to the requested response field. All four archived responses selected the artifact ID. The request now puts a CL ID in each observation's `media_id` and instructs the model to copy that field. The same-artifact regression failed before the fix and passes afterward. It exercises two accepted CL bindings and one rejected EV binding with reordered response items. The production validator still keys on the observation's claim ID. [Before](media-red.md) · [After](media-green.md) · [Archived replies](../20261230-open-acceptance/comparison.json) · [Live follow-up](media.json)

| Pair | Reference | Validated response |
|---|---|---|
| same-scene | compatible | compatible |
| sound-origin | insufficient information | compatible |
| view-scope | apparent conflict | apparent conflict |
| unseen-endpoint | open verification question | insufficient information |

The media input consisted of fictional observation descriptions. Physical recognition from recordings remains open.

### Written comparison

Both source-local pairs retain their original labels. The record pairs independently number the people or items and furnish no link across sources. The written prompt now distinguishes absent linkage from a supported shared anchor with unresolved scope. The provider returned insufficient information for both original pairs and the new unmapped-photo-marker pair. It returned compatible for the uncalibrated sensor pair despite acknowledging the missing conversion. The other mismatches were container-label (apparent conflict → insufficient information), repeated-clock (open verification → apparent conflict) and transfer-order (open verification → compatible). [Labels](../20261230-open-acceptance/labels.json) · [Live responses](written.json)

| Class | Support | Predicted | Precision | Recall |
|---|---:|---:|---:|---:|
| Direct contradiction | 2 | 2 | 2/2 | 2/2 |
| Apparent conflict | 2 | 2 | 1/2 | 1/2 |
| Open verification question | 2 | 0 | undefined | 0/2 |
| Compatible | 2 | 4 | 2/4 | 2/2 |
| Insufficient information | 4 | 4 | 3/4 | 3/4 |
| Unrelated | 2 | 2 | 2/2 | 2/2 |

### Extraction and investigation

The three withheld window rows retained null event time and range and unknown precision. Classification requests returned successfully. The measured temporal fields come from deterministic projection after classification. Each prior completed extraction case was excluded from the follow-up stage. [Window responses](windows.json)

The German case checks a literal observation clock, the separate CSV recording clock, exact excerpt, named underlying log and unknown observer. The Portuguese case uses English maintenance-system field names and checks lead priority and feasibility, cited findings, the source reference, case warning and pinned JSON/text export. They ran locally without provider output. The Portuguese case exercises structured report behavior on bilingual input. [Labels and authoring basis](independent-labels.json) · [Focused log](labels.md)

## Claims for independent review

1. Compare the archived EV IDs with the new CL IDs and validate both against the fixture. Check that the unit test distinguishes observations on the same artifact and that the production validator still rejects EV IDs. Review whether the two remaining media labels adequately distinguish an unsupported cause from a concrete question about an unseen endpoint.
2. Read the four insufficient-information rationales before opening the provider replies. Verify each missing link independently. Check the boundary between supported common anchors, apparent conflict and open verification, especially for the three mismatches outside the new sensor pair. Check that the new checkpoint version prevents reuse of written assessments from the old prompt.
3. Reconcile selected IDs, raw response records, projection outcomes and per-stage token totals. Compare the committed fixture blobs to the reference labels and verify that the prior completed windows were excluded. Confirm that the deadline and request wrapper enforce the stated caps and carry the stop state forward. A zero predicted count leaves precision undefined.
4. Independently translate the German and Portuguese excerpts. Check each label against the cited source wording and structured inputs. Verify that the report preserves original text and binds the external source citation and case warning to their respective records.
5. Inspect the previous acoustic harness's `Path.home()` patch, the new `PANNS_LABELS_PATH` product lookup, and the default lookup at `~/panns_data/class_labels_indices.csv`. Review the isolated import of the pinned PANNs model module, which bypasses the dependency initializer's hard-coded CSV lookup and downloader. Verify that configured CSV indices align with checkpoint output columns and that the real checkpoint was used for the silence check. The historical missed boom remains an open recognition result. [Prior harness](../20261230-open-acceptance/README.md#regression-commands-and-results) · [Configured run](acoustic-configured.md)
6. Check the regression logs and the existing investigator assignment expected failure. No independent review of this follow-up has been recorded.

## Final local regression

| Suite | Result |
|---|---|
| Full Python | 376 passed, 5 skipped, 1 expected failure in 80.28 s. [Log](python.md) |
| Node | 3 file subtests passed in 303.30 ms. [Log](node.md) |
| Dedicated pinned Brave | 3 passed in 15.93 s. [Log](brave.md) |
| Configured acoustic | 4 passed in 3.44 s. [Log](acoustic-final.md) |
| Whitespace | `git diff --check` passed. |

One full-suite skip was the pretrained acoustic case, which ran in the configured acoustic suite. Four full-suite skips required the validation PDFs. The local copies are outside the checked-in fixture set, so the full suite did not load them. The existing expected failure covers access to evidence by an investigator without a case assignment.
