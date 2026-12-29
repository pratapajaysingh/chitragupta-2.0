import os
import httpx
from typing import Literal
from pydantic import BaseModel, ConfigDict, Field, model_validator

class Event(BaseModel):
    model_config = ConfigDict(protected_namespaces=("model_validate", "model_dump"))

    event_type: Literal["gunfire","explosion","scream","disturbance"]
    start_ms: int = Field(ge=0, strict=True)
    end_ms: int = Field(gt=0, strict=True)
    confidence: float = Field(ge=0, le=1)
    model_id: str

    @model_validator(mode="after")
    def check_interval(self):
        if self.end_ms <= self.start_ms:
            raise ValueError("Invalid audio interval")
        return self

async def acoustic_events(wav):
    url = os.environ["PANNS_API_URL"]
    token = os.environ["PANNS_API_TOKEN"]
    async with httpx.AsyncClient(timeout=600, trust_env=False) as client:
        with wav.open("rb") as stream:
            response = await client.post(url, headers={"Authorization": "Bearer "+token},
                                         files={"audio": ("audio.wav", stream, "audio/wav")})
    response.raise_for_status()
    return [Event.model_validate(item).model_dump() for item in response.json()["events"]]
