# Chitragupta Backend

FastAPI + SQLite service for sealing, verifying and auditing case evidence, with an Obsidian-style vault export.

## Setup

```bash
# Run from the directory containing app/main.py and requirements.txt
python3 -m venv .venv && . .venv/bin/activate
pip install -r requirements.txt
```

Set the model endpoint, API key and text model in `.env`. See `.env.example` for the limits. Restart the server after configuration changes.

## Recover an investigation

Select **Resume Investigation** to reconnect to an active run or start a new run after an interruption. Each case permits one active run. The investigation rechecks the evidence and reuses validated PDF rows and comparison results from SQLite when the case, inputs and model configuration match. A partial report lists unfinished checks. Treat these as unverified even if no contradictions appear.

The default per-request timeout is 60 seconds. Three timeouts open a 120-second cooldown for that model. Set `LLM_FALLBACK_MODEL` to a text model on the same approved endpoint to switch on timeouts. Explicit vision requests retain their selected model. Each server process admits two concurrent requests across agents. Identity suggestions run in the background and failed suggestions expire after ten minutes.

The default investigation deadline is 900 seconds. Increase `ANALYSIS_TIMEOUT_SECONDS` for long media cases. The status endpoint retires interrupted runs after the deadline plus five seconds. A running synchronous extraction may take longer to return. The agents endpoint exposes the primary model's last latency, queue time and cooldown under `model_health`.

To replay the dual timeout with simulated model responses from this workspace, run

```bash
REPLAY_PDF=sample_cases/CASE-024_EVIDENCE.pdf python3 -m pytest -q tests/test_investigation_recovery.py
node tests/investigation.test.cjs
```

## Run

```bash
python scripts/seed_users.py                  # demo users, password: ChangeMe123!
uvicorn app.main:app --reload --port 8000
```

API docs: http://localhost:8000/docs

## Test

```bash
python -m pytest -q        # 85 tests
```

## Layout

- `app/`: routers, custody (seal/verify), ledger, scanner, crypto, auth, vault writer and consumer
- `scripts/`: seed users, rebuild vault, tamper demo
- `tests/`: unit and API tests
- `vault_template/graph.json`: Obsidian graph settings

Change the demo passwords before any real use.
