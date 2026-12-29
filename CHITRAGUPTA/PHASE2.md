# Graph, multilingual evidence and media review

## Graph controls

Group lists connected components of the visible links. Changing the disputed claims or co-occurrence checkbox recomputes the groups. Unlinked nodes remain available under Unlinked. Focus limits either view to direct neighbors. At 160% and 200% zoom, dense 2D graphs show more edge captions when there is room. Node details retain source references.

## Language coverage

PDF sentence splitting supports Hindi danda and double danda. Entity names keep their original script. The relationship rules cover selected Hindi and romanized Hindi expressions for observation, pickup, clothing and movement, with common negatives and uncertainty markers. Spelling variants and ambiguous code-switching still need review. Check quotations before accepting a link. Names in different scripts are not automatically equated.

## Optional speech transcription for video evidence

Install faster-whisper in the app's Python environment. Version 1.2.1 was tested. Set WHISPER_MODEL_PATH to a local CTranslate2 Whisper model directory containing the model and tokenizer files. Restart the server after changing configuration. The transcriber reads the first audio stream through FFmpeg, runs on CPU, and uses only a local checkpoint. It does not identify speakers. Original-language speech segments use elapsed playback time.

The existing audio event and vision services stay enabled by default. To review speech and selected frames without calling those two services, set MEDIA_LOCAL_REVIEW=1 in the app environment. This limits video interpretation to manual keyframe inspection. Document classification and downstream text analysis can still use the configured LLM, including transcript text for mixed-evidence cases. This switch does not make the whole application offline.

Playback overlaps use the same evidence file and the interval from the segment start up to, but excluding, its end. They do not prove causation or identify people. Frame selection keeps the opening frame and up to nine changes, suppressing weaker changes within 300 ms of a stronger change. Review the original recording for brief events, omissions and transcription errors.
