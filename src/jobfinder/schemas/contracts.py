"""Version-one contracts. Missing facts never acquire fabricated values."""

from datetime import datetime
from decimal import Decimal
from typing import Literal

from pydantic import (
    BaseModel,
    ConfigDict,
    Field,
    HttpUrl,
    JsonValue,
    field_validator,
    model_validator,
)

JsonScalar = str | int | bool | None


class Contract(BaseModel):
    model_config = ConfigDict(extra="forbid", validate_assignment=True, allow_inf_nan=False)


class Fact[T](Contract):
    value: T | None = None
    status: Literal[
        "known",
        "unknown",
        "explicitly_absent",
        "not_applicable",
        "contradictory",
        "extraction_failed",
    ] = "unknown"
    excerpts: list[str] = Field(default_factory=list)

    @model_validator(mode="after")
    def consistent_status(self):
        if self.status == "known" and self.value is None:
            raise ValueError("A known fact requires a value")
        if self.status != "known" and self.value is not None:
            raise ValueError("Unresolved facts use null; preserve conflicting text in excerpts")
        return self


class PartialDate(Contract):
    value: str = Field(pattern=r"^\d{4}(-\d{2}(-\d{2})?)?$")
    precision: Literal["year", "month", "day"]

    @model_validator(mode="after")
    def valid_date(self):
        from datetime import date

        lengths = {"year": 4, "month": 7, "day": 10}
        if len(self.value) != lengths[self.precision]:
            raise ValueError("Date precision does not match value")
        date.fromisoformat(self.value + {4: "-01-01", 7: "-01", 10: ""}[len(self.value)])
        return self


class Money(Contract):
    minimum: Decimal | None = Field(default=None, ge=0)
    maximum: Decimal | None = Field(default=None, ge=0)
    currency: str | None = Field(default=None, pattern=r"^[A-Z]{3}$")
    period: Literal["hour", "day", "week", "month", "year"] | None = None
    basis: Literal["gross", "net"] | None = None
    hours_per_week: Decimal | None = Field(default=None, gt=0)

    @field_validator("minimum", "maximum", "hours_per_week", mode="before")
    @classmethod
    def exact_input(cls, value):
        if isinstance(value, float):
            raise ValueError("Use decimal strings, Decimal, or integers, not binary floats")
        return value

    @model_validator(mode="after")
    def ordered(self):
        if self.minimum is not None and self.maximum is not None and self.minimum > self.maximum:
            raise ValueError("Invalid salary range")
        return self


class Requirement(Contract):
    reference: str = Field(min_length=1)
    category: Literal[
        "experience", "education", "certification", "language", "technology", "skill", "other"
    ]
    text: str = Field(min_length=1)
    classification: Literal["mandatory", "desirable", "unclear"]
    minimum_years: Decimal | None = Field(default=None, ge=0)
    maximum_years: Decimal | None = Field(default=None, ge=0)
    level: str | None = None
    excerpts: list[str] = Field(default_factory=list)

    @model_validator(mode="after")
    def ordered_experience(self):
        if (
            self.minimum_years is not None
            and self.maximum_years is not None
            and self.minimum_years > self.maximum_years
        ):
            raise ValueError("Invalid experience range")
        return self


class JobData(Contract):
    schema_version: Literal[1] = 1
    title: Fact[str] = Field(default_factory=Fact[str])
    employer_name: Fact[str] = Field(default_factory=Fact[str])
    employer_identity: Fact[str] = Field(default_factory=Fact[str])
    location_raw: Fact[str] = Field(default_factory=Fact[str])
    location_normalized: Fact[str] = Field(default_factory=Fact[str])
    country: Fact[str] = Field(default_factory=Fact[str])
    modality: Fact[str] = Field(default_factory=Fact[str])
    remote_geography: Fact[list[str]] = Field(default_factory=Fact[list[str]])
    onsite_frequency: Fact[str] = Field(default_factory=Fact[str])
    contract_type: Fact[str] = Field(default_factory=Fact[str])
    working_time: Fact[str] = Field(default_factory=Fact[str])
    salary: Fact[Money] = Field(default_factory=Fact[Money])
    benefits: Fact[list[str]] = Field(default_factory=Fact[list[str]])
    responsibilities: Fact[list[str]] = Field(default_factory=Fact[list[str]])
    requirements: Fact[list[Requirement]] = Field(default_factory=Fact[list[Requirement]])
    seniority: Fact[str] = Field(default_factory=Fact[str])
    application_deadline: Fact[PartialDate] = Field(default_factory=Fact[PartialDate])
    extensions: dict[str, dict[str, JsonValue]] = Field(default_factory=dict)

    @model_validator(mode="after")
    def unique_requirements(self):
        references = [r.reference for r in self.requirements.value or []]
        if len(references) != len(set(references)):
            raise ValueError("Duplicate requirement reference")
        return self


class Evidence(Contract):
    kind: Literal[
        "experience", "project", "skill", "education", "certification", "language", "link"
    ]
    title: str = Field(min_length=1)
    organization: str | None = None
    description: str | None = None
    personal_contribution: str | None = None
    context: Literal["professional", "personal", "educational"] | None = None
    start_date: PartialDate | None = None
    end_date: PartialDate | None = None
    current: bool | None = None
    responsibilities: list[str] = Field(default_factory=list)
    technologies: list[str] = Field(default_factory=list)
    outcomes: list[str] = Field(default_factory=list)
    outcomes_verified: bool | None = None
    proficiency: str | None = None
    qualification: str | None = None
    status: str | None = None
    level_origin: Literal["self_reported", "certified"] | None = None
    links: list[HttpUrl] = Field(default_factory=list)
    link_type: str | None = None
    approved_purpose: str | None = None
    supporting_text: list[str] = Field(default_factory=list)


class Criterion(Contract):
    criterion_id: str = Field(min_length=1)
    category: Literal[
        "roles",
        "seniority",
        "sectors",
        "employers",
        "modality",
        "remote_eligibility",
        "location",
        "commute",
        "travel",
        "relocation",
        "salary_minimum",
        "salary_target",
        "contract",
        "hours",
        "working_language",
        "interests",
        "learning",
        "restriction",
    ]
    operator: Literal["equals", "includes", "excludes", "minimum", "maximum", "range", "custom"]
    value: str | bool | Decimal | list[str] | Money
    classification: Literal["mandatory", "flexible"]
    enabled: bool = True
    rationale: str | None = None


class ProfileContent(Contract):
    schema_version: Literal[1] = 1
    professional_summary: str | None = None
    additional_background: list[str] = Field(default_factory=list)
    writing_preferences: dict[str, str] = Field(default_factory=dict)


class Preferences(Contract):
    schema_version: Literal[1] = 1
    criteria: list[Criterion] = Field(default_factory=list)

    @model_validator(mode="after")
    def unique_ids(self):
        ids = [c.criterion_id for c in self.criteria]
        if len(ids) != len(set(ids)):
            raise ValueError("Duplicate criterion ID")
        return self


class Budgets(Contract):
    pages: int = Field(default=1, ge=1)
    listings: int = Field(default=20, ge=1)
    duration_seconds: int = Field(default=120, ge=1)
    retries: int = Field(default=0, ge=0, le=10)
    requests_per_minute: int = Field(default=10, ge=1)


class Capture(Contract):
    source_id: str
    source_listing_id: str | None = Field(default=None, min_length=1)
    original_url: HttpUrl
    original_description: str = Field(min_length=1, max_length=2_000_000)
    raw_fields: dict[str, JsonValue] = Field(default_factory=dict)
    canonical: JobData
    extraction_revision: str = Field(min_length=1)
    captured_at: datetime
    source_published_at: datetime | None = None
    source_updated_at: datetime | None = None
    language: str | None = None
    completeness: Literal["full", "partial", "snippet"]

    @model_validator(mode="after")
    def aware_times(self):
        for value in (self.captured_at, self.source_published_at, self.source_updated_at):
            if value is not None and value.utcoffset() is None:
                raise ValueError("Timestamps must be timezone aware")
        return self


class VectorInput(Contract):
    values: list[float] = Field(min_length=1, max_length=65536)
    normalization: Literal["none", "l2"] = "none"

    @model_validator(mode="after")
    def normalized(self):
        if self.normalization == "l2" and abs(sum(v * v for v in self.values) - 1) > 1e-5:
            raise ValueError("Expected a unit vector")
        return self


class CriterionFinding(Contract):
    criterion_id: str
    result: Literal["meets", "violates", "insufficient_information"]
    compared_facts: dict[str, JsonScalar] = Field(default_factory=dict)
    excerpts: list[str] = Field(default_factory=list)
    reason: str


class EvidenceFinding(Contract):
    requirement_reference: str
    evidence_version_id: str | None = None
    fragment_id: str | None = None
    support_kind: Literal["direct", "transferable", "not_evidenced", "contradictory", "unclear"]
    rationale: str


class EvaluationOutput(Contract):
    schema_version: Literal[1] = 1
    status: Literal["completed", "failed"]
    factual_summary: list[str] = Field(default_factory=list)
    assessment: list[str] = Field(default_factory=list)
    recommendation: str | None = None
    review_priority: str | None = None
    error_codes: list[str] = Field(default_factory=list)
    criteria: list[CriterionFinding] = Field(default_factory=list)
    evidence: list[EvidenceFinding] = Field(default_factory=list)
