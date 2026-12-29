# Private acoustic detector
On the model PC, install requirements-acoustic.txt. Place the official AudioSet class_labels_indices.csv in the user profile's panns_data folder and set PANNS_CHECKPOINT to the full path of the official Cnn14_DecisionLevelMax_mAP=0.385.pth file.
Set PANNS_API_TOKEN to a shared secret. Start the service with uvicorn app.acoustic_service:app --host <private-interface-address> --port 8011 from the repository root. CPU is the default. Set PANNS_DEVICE=cuda for an available GPU.

On the application PC, set PANNS_API_URL to the private service's full /acoustic/events URL, and PANNS_API_TOKEN to the same token. Use your existing private transport. The existing Ollama endpoint handles visual and text requests independently.

The detector returns candidate sounds with WAV-relative start_ms (inclusive), end_ms (exclusive), event_type, model_id and confidence. Confidence is the peak frame score, not a calibrated probability. The default threshold is 0.5 (PANNS_THRESHOLD). Physical disturbance groups shatter, smash/crash and thump/thud. Interpolated scores are sampled on a 10 ms grid; acoustic onset uncertainty is larger than one grid interval. The extractor stores each returned object in the extraction text and its time span in source_ref. An unavailable detector produces an explicit placeholder.

Official weights: https://zenodo.org/records/3987831
Official labels: https://storage.googleapis.com/us_audioset/youtube_corpus/v1/csv/class_labels_indices.csv
