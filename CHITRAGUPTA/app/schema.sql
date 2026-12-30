PRAGMA foreign_keys = ON;

CREATE TABLE IF NOT EXISTS users (
  user_id TEXT PRIMARY KEY,
  username TEXT UNIQUE NOT NULL,
  password_hash TEXT NOT NULL,
  role TEXT NOT NULL CHECK (role IN ('police','forensic','prosecutor','judge','defence','admin')),
  created_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS cases (
  case_id TEXT PRIMARY KEY,
  name TEXT NOT NULL,
  created_by TEXT NOT NULL REFERENCES users(user_id),
  created_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS evidence_files (
  seq INTEGER PRIMARY KEY,
  file_id TEXT UNIQUE NOT NULL,
  case_id TEXT NOT NULL REFERENCES cases(case_id),
  original_filename TEXT NOT NULL,
  file_type TEXT NOT NULL,
  content_type TEXT,
  size_bytes INTEGER NOT NULL,
  sha256 TEXT NOT NULL,
  stored_path TEXT,
  status TEXT NOT NULL CHECK (status IN ('pending','verified','tampered','quarantined','failed')),
  ledger_entry_no INTEGER,
  uploaded_by TEXT NOT NULL,
  uploaded_at TEXT NOT NULL,
  last_verified_at TEXT,
  tamper_reason TEXT
);

CREATE TABLE IF NOT EXISTS ledger_entries (
  entry_no INTEGER PRIMARY KEY,
  file_id TEXT NOT NULL,
  case_id TEXT NOT NULL,
  file_sha256 TEXT NOT NULL,
  uploader_id TEXT NOT NULL,
  created_at TEXT NOT NULL,
  prev_entry_hash TEXT NOT NULL,
  entry_hash TEXT NOT NULL
);
CREATE TRIGGER IF NOT EXISTS ledger_no_update BEFORE UPDATE ON ledger_entries
BEGIN SELECT RAISE(ABORT, 'ledger is append-only'); END;
CREATE TRIGGER IF NOT EXISTS ledger_no_delete BEFORE DELETE ON ledger_entries
BEGIN SELECT RAISE(ABORT, 'ledger is append-only'); END;

CREATE TABLE IF NOT EXISTS audit_log (
  audit_id INTEGER PRIMARY KEY AUTOINCREMENT,
  timestamp TEXT NOT NULL,
  user_id TEXT,
  action TEXT NOT NULL,
  file_id TEXT,
  case_id TEXT,
  result TEXT NOT NULL,
  detail TEXT
);
CREATE TRIGGER IF NOT EXISTS audit_no_update BEFORE UPDATE ON audit_log
BEGIN SELECT RAISE(ABORT, 'audit log is append-only'); END;
CREATE TRIGGER IF NOT EXISTS audit_no_delete BEFORE DELETE ON audit_log
BEGIN SELECT RAISE(ABORT, 'audit log is append-only'); END;

-- Keep the allocation watermark even when the newest evidence is removed.
CREATE TABLE IF NOT EXISTS evidence_sequence (
  singleton INTEGER PRIMARY KEY CHECK (singleton = 1),
  last_seq INTEGER NOT NULL
);
INSERT OR IGNORE INTO evidence_sequence VALUES (1, 0);
UPDATE evidence_sequence SET last_seq = MAX(last_seq,
  COALESCE((SELECT MAX(seq) FROM evidence_files), 0),
  COALESCE((SELECT MAX(CAST(substr(file_id,4) AS INTEGER)) FROM ledger_entries), 0),
  COALESCE((SELECT MAX(CAST(substr(file_id,4) AS INTEGER)) FROM audit_log WHERE file_id LIKE 'EV-%'), 0)
);

CREATE TABLE IF NOT EXISTS alerts (
  alert_id INTEGER PRIMARY KEY AUTOINCREMENT,
  created_at TEXT NOT NULL,
  severity TEXT NOT NULL,
  file_id TEXT,
  case_id TEXT,
  message TEXT NOT NULL,
  acknowledged INTEGER NOT NULL DEFAULT 0,
  acknowledged_by TEXT
);

CREATE TABLE IF NOT EXISTS events (
  event_id INTEGER PRIMARY KEY AUTOINCREMENT,
  created_at TEXT NOT NULL,
  event_type TEXT NOT NULL,
  payload_json TEXT NOT NULL,
  consumed INTEGER NOT NULL DEFAULT 0
);

CREATE TABLE IF NOT EXISTS consumer_offsets (
  consumer_id TEXT PRIMARY KEY,
  last_event_id INTEGER NOT NULL,
  updated_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS analysis_runs (
  run_id TEXT PRIMARY KEY,
  case_id TEXT NOT NULL REFERENCES cases(case_id),
  status TEXT NOT NULL CHECK (status IN (
    'pending','extracting','building_claims',
    'checking_contradictions','skeptic_review',
    'generating_report','completed','partial','failed'
  )),
  started_at TEXT NOT NULL,
  completed_at TEXT,
  started_by TEXT NOT NULL,
  error_detail TEXT,
  result_json TEXT,
  progress_detail TEXT
);

CREATE TABLE IF NOT EXISTS extractions (
  extraction_id INTEGER PRIMARY KEY AUTOINCREMENT,
  run_id TEXT NOT NULL REFERENCES analysis_runs(run_id),
  file_id TEXT NOT NULL,
  source_ref TEXT NOT NULL,
  extracted_text TEXT NOT NULL,
  source_excerpt TEXT,
  entities_json TEXT,
  timestamps_json TEXT,
  created_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS media_reviews (
  id INTEGER PRIMARY KEY,
  run_id TEXT NOT NULL REFERENCES analysis_runs(run_id),
  claim_id TEXT NOT NULL,
  decision TEXT NOT NULL CHECK(decision IN ('confirmed','dismissed','needs_review')),
  comment TEXT NOT NULL,
  reviewer TEXT NOT NULL,
  reviewed_at TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS media_reviews_run_claim ON media_reviews(run_id, claim_id, id);

-- Identity Resolution: agent suggestions and the investigator's answer for each
-- candidate pair of entity mentions. The pair is stored with entity_a < entity_b.
-- decision NULL = not asked yet / waiting for the user.
CREATE TABLE IF NOT EXISTS identity_reviews (
  case_id TEXT NOT NULL REFERENCES cases(case_id),
  entity_a TEXT NOT NULL,
  entity_b TEXT NOT NULL,
  context_hash TEXT,
  suggestion_json TEXT,
  decision TEXT CHECK (decision IN ('same','different','skipped')),
  canonical_entity TEXT,
  reviewed_by TEXT,
  reviewed_at TEXT,
  created_at TEXT NOT NULL,
  updated_at TEXT NOT NULL,
  PRIMARY KEY (case_id, entity_a, entity_b)
);

CREATE TABLE IF NOT EXISTS analysis_checkpoints (
  case_id TEXT NOT NULL REFERENCES cases(case_id) ON DELETE CASCADE,
  input_hash TEXT NOT NULL,
  output_json TEXT NOT NULL,
  PRIMARY KEY(case_id, input_hash)
);

CREATE TABLE IF NOT EXISTS flag_review_state (
  case_id TEXT NOT NULL REFERENCES cases(case_id) ON DELETE CASCADE,
  flag_id TEXT NOT NULL,
  review_json TEXT NOT NULL,
  PRIMARY KEY (case_id, flag_id)
);
