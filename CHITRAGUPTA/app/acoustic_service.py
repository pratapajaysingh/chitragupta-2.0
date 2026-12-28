"""Private model PC entry point: uvicorn app.acoustic_service:app"""
import hmac
import os
import wave
from fastapi import Depends, FastAPI, File, HTTPException, UploadFile
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from .agents.acoustic import detect

app = FastAPI()

@app.post("/acoustic/events")
def events(audio: UploadFile = File(...), credentials: HTTPAuthorizationCredentials = Depends(HTTPBearer())):
    token = os.environ.get("PANNS_API_TOKEN")
    if not token or not hmac.compare_digest(credentials.credentials.encode(), token.encode()):
        raise HTTPException(403)
    try:
        return {"events": detect(audio.file, float(os.getenv("PANNS_THRESHOLD", "0.5")))}
    except (wave.Error, EOFError) as exc:
        raise HTTPException(422, "Invalid WAV") from exc
