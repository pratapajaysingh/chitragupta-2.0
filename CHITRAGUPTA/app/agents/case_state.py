"""Checkpoint 2: shared case state and media evidence contract."""
from datetime import datetime
from typing import Annotated, Literal, TypedDict

from langgraph.graph import END, START, StateGraph
from pydantic import BaseModel, ConfigDict, Field, StringConstraints, model_validator

from ..vault.writer import ClaimInput
from ..claim_semantics import claim_context

Text = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1)]
Offset = Annotated[int, Field(strict=True, ge=0)]
CaseId = Annotated[str, Field(pattern=r"^CASE-[0-9]{3,}$")]
FileId = Annotated[str, Field(pattern=r"^EV-[0-9]{4,}$")]
ClaimId = Annotated[str, Field(pattern=r"^CL-[0-9]{4,}$")]


class Contract(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)


class AudioSegment(Contract):
    modality: Literal["audio"]
    start_ms: Offset
    end_ms: Offset

    @model_validator(mode="after")
    def check_duration(self):
        if self.end_ms <= self.start_ms:
            raise ValueError("audio segment must have positive duration")
        return self


class VideoFrame(Contract):
    modality: Literal["video"]
    start_ms: Offset
    frame_index: Offset


class MediaClaim(Contract):
    model_config = ConfigDict(protected_namespaces=("model_validate", "model_dump"))

    case_id: CaseId
    claim_id: ClaimId
    source_file_id: FileId
    source: Annotated[AudioSegment | VideoFrame, Field(discriminator="modality")]
    event_type: Text
    text: Text
    confidence: float | None = Field(ge=0, le=1, allow_inf_nan=False, strict=True)
    model_id: Text
    # Wall clock time is supplied only when independently established.
    when: datetime | None = None

    def to_vault_input(self):
        ref = self.source
        location = (f"audio {ref.start_ms}-{ref.end_ms} ms" if isinstance(ref, AudioSegment)
                    else f"video frame {ref.frame_index} at {ref.start_ms} ms")
        when = self.when.isoformat() if self.when else None
        context = claim_context(dict(text=self.text, source_ref=location,
                                     source_file_id=self.source_file_id, when=when))
        context["extraction_text_basis"] = "Automated media analysis output. Review the cited media segment."
        context["observation_type"] = self.event_type
        context["source_location"]["media_segment"] = ref.model_dump()
        return ClaimInput(claim_id=self.claim_id, source_file_id=self.source_file_id,
                          source_ref=location, claim_type=ref.modality + "_event",
                          text=self.text, confidence=self.confidence,
                          when=when, context=context)


class CaseBatch(Contract):
    case_id: CaseId
    run_id: Text
    verified_file_ids: tuple[FileId, ...]
    audio_claims: tuple[MediaClaim, ...] = ()
    video_claims: tuple[MediaClaim, ...] = ()

    @model_validator(mode="after")
    def check_sources(self):
        for modality, claims in (("audio", self.audio_claims), ("video", self.video_claims)):
            for claim in claims:
                if claim.case_id != self.case_id or claim.source_file_id not in self.verified_file_ids:
                    raise ValueError("claim outside case evidence set")
                if claim.source.modality != modality:
                    raise ValueError("claim in wrong stream")
        return self


class GlobalCaseState(TypedDict, total=False):
    case_id: str
    run_id: str
    verified_file_ids: list[str]
    audio_claims: list[dict]
    video_claims: list[dict]
    media_claims: list[dict]


def merge_observations(state: GlobalCaseState):
    batch = CaseBatch.model_validate({k: state[k] for k in CaseBatch.model_fields if k in state})
    unique = {}
    for claim in (*batch.audio_claims, *batch.video_claims):
        if unique.setdefault(claim.claim_id, claim) != claim:
            raise ValueError(f"conflicting claim ID {claim.claim_id}")
    ordered = sorted(unique.values(), key=lambda c: (c.source_file_id, c.source.start_ms, c.claim_id))
    return {"media_claims": [item.model_dump(mode="json") for item in ordered]}


def build_case_state_graph():
    """Compile the media merge stage for use by the analysis coordinator."""
    graph = StateGraph(GlobalCaseState)
    graph.add_node("merge_observations", merge_observations)
    graph.add_edge(START, "merge_observations")
    graph.add_edge("merge_observations", END)
    return graph.compile()
