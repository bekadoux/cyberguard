from typing import Annotated, Literal
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field

Category = Literal[
    "phishing", "malware", "account_compromise", "data_exposure", "lost_device",
    "policy_violation", "service_disruption", "other"
]


class IncidentContext(BaseModel):
    model_config = ConfigDict(extra="forbid")
    job_id: UUID
    incident_id: UUID
    incident_revision: int = Field(ge=1)
    title: str = Field(min_length=1, max_length=200)
    description: str = Field(min_length=1, max_length=10000)
    affected_system: str | None = Field(default=None, max_length=500)


class Triage(BaseModel):
    suggested_category: Category | None = None
    category_probabilities: dict[str, float] = Field(default_factory=dict)
    potential_impact: float | None = Field(default=None, ge=0, le=3)
    # New real runs use the eight domain-rubric keys; older immutable rows may
    # retain the original four. Empty scores are valid in labelled fake fixtures.
    indicator_probabilities: dict[str, float] = Field(default_factory=dict)
    needs_human_review: bool = True
    model: str
    # Underlying choice confidence is NOT treated as a calibrated risk score.
    raw_model_confidence: float | None = None


class Brief(BaseModel):
    summary: str = Field(min_length=1, max_length=900)
    reported_facts: list[str] = Field(max_length=5)
    unknowns: list[str] = Field(max_length=5)
    follow_up_questions: list[str] = Field(max_length=5)
    suggested_steps: list[str] = Field(max_length=5)


# Match Go's required handoff text: no NUL, at least one non-whitespace
# character. Preserve the original value and count padding toward the limit.
DisclosureText = Annotated[
    str, Field(min_length=1, pattern=r'^[^\x00]*[^\s\x00][^\x00]*$')
]
MeasureType = Literal["containment", "investigation", "notification", "escalation"]
MeasureCost = Literal["low", "medium", "high"]
DisclosurePriority = Literal["P1", "P2", "P3", "P4"]


class DisclosureMeasure(BaseModel):
    model_config = ConfigDict(extra="forbid")
    id: str = Field(pattern=r"^M0[1-9]$")
    type: MeasureType
    title: DisclosureText = Field(max_length=500)
    cost: MeasureCost
    time: DisclosureText = Field(max_length=100)
    reason: DisclosureText = Field(max_length=500)


class DisclosureBase(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)
    schema_version: Literal["1.0"] = "1.0"
    stage: Literal[1] = 1


class SkippedDisclosure(DisclosureBase):
    label: Literal["not_scored"]
    reason: Literal[
        "attention", "outside_scope", "insufficient_information", "model_unavailable"
    ]
    risk_level: Literal["R0"] = "R0"
    measures: list[DisclosureMeasure] = Field(default_factory=list, max_length=0)


class ScoredDisclosure(DisclosureBase):
    label: Literal["likely", "possible"]
    model_version: DisclosureText = Field(max_length=100)
    score: float = Field(ge=0, le=1)
    credentials_entered: bool
    risk_level: Literal["R1", "R2", "R3"]
    priority: DisclosurePriority
    rules_version: Literal["1.0"] = "1.0"
    cost_ceiling: MeasureCost
    response_target: DisclosureText = Field(max_length=100)
    measures: list[DisclosureMeasure] = Field(min_length=1, max_length=9)
    explanation: str | None = Field(default=None, max_length=2000)


class Assessment(BaseModel):
    schema_version: Literal["1.0"] = "1.0"
    is_fake: bool = False
    triage: Triage
    brief: Brief
    disclosure: ScoredDisclosure | SkippedDisclosure | None = Field(
        default=None, discriminator="label", exclude_if=lambda value: value is None
    )
    disclaimer: str = "AI-generated draft for analyst review; not verified evidence or an automated response decision."


class Job(BaseModel):
    id: UUID
    incident_id: UUID
    kind: str
    status: Literal["queued", "running", "completed", "failed"]
    incident_revision: int
    attempt_count: int
    created_at: str
    updated_at: str
    finished_at: str | None
    error_code: str | None
