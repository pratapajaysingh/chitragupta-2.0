"""Private model PC entry point: uvicorn app.acoustic_service:app"""
import hmac
import os
import wave
from fastapi import APIRouter, Depends, FastAPI, File, HTTPException, Request, UploadFile
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from .agents.acoustic import detect


router = APIRouter()

@router.post("/acoustic/events")
def events(request: Request, audio: UploadFile = File(...), credentials: HTTPAuthorizationCredentials = Depends(HTTPBearer())):
    token = os.environ.get("PANNS_API_TOKEN")
    if not token or not hmac.compare_digest(credentials.credentials.encode(), token.encode()):
        raise HTTPException(403)
    try:
        return {"events": request.app.state.detector(audio.file, float(os.getenv("PANNS_THRESHOLD", "0.5")))}
    except (wave.Error, EOFError) as exc:
        raise HTTPException(422, "Invalid WAV") from exc


def create_app(detector=detect):
    service = FastAPI()
    service.state.detector = detector
    service.include_router(router)
    return service


app = create_app()
