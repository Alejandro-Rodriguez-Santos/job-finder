"""Initial schema: relationships are SQL, nested facts are versioned validated JSON."""

from datetime import UTC, datetime
from uuid import uuid4

from sqlalchemy import (
    JSON,
    Boolean,
    CheckConstraint,
    Column,
    ForeignKey,
    ForeignKeyConstraint,
    Index,
    Integer,
    LargeBinary,
    String,
    Text,
    UniqueConstraint,
    text,
)
from sqlalchemy.orm import DeclarativeBase


def identifier():
    return str(uuid4())


def now():
    return datetime.now(UTC).isoformat(timespec="microseconds")


def ref(target, nullable=False):
    return Column(String, ForeignKey(target, ondelete="RESTRICT"), nullable=nullable)


def enum_check(column, *values):
    return CheckConstraint(f"{column} IN ({','.join(repr(v) for v in values)})")


class Base(DeclarativeBase):
    pass


class Row:
    id = Column(String, primary_key=True, default=identifier)
    created_at = Column(String, nullable=False, default=now)


class SchemaInfo(Base):
    __tablename__ = "schema_info"
    version = Column(Integer, primary_key=True)
    created_at = Column(String, nullable=False, default=now)


class Profile(Row, Base):
    __tablename__ = "profiles"
    title = Column(String, nullable=False)
    archived_at = Column(String)
    revision = Column(Integer, nullable=False, default=0)
    current_version_id = Column(String)
    current_preference_id = Column(String)
    updated_at = Column(String, nullable=False, default=now)
    __table_args__ = (
        ForeignKeyConstraint(
            ["id", "current_version_id"], ["profile_versions.profile_id", "profile_versions.id"]
        ),
        ForeignKeyConstraint(
            ["id", "current_preference_id"],
            ["preference_versions.profile_id", "preference_versions.id"],
        ),
        CheckConstraint("revision >= 0"),
    )


class ProfileVersion(Row, Base):
    __tablename__ = "profile_versions"
    profile_id = ref("profiles.id")
    version_number = Column(Integer, nullable=False)
    schema_version = Column(Integer, nullable=False, default=1)
    content_json = Column(JSON, nullable=False)
    content_hash = Column(String, nullable=False)
    evidence_count = Column(Integer, nullable=False, default=0)
    __table_args__ = (
        UniqueConstraint("profile_id", "id"),
        UniqueConstraint("profile_id", "version_number"),
        CheckConstraint("version_number > 0"),
    )


class ProfileEvidence(Row, Base):
    __tablename__ = "profile_evidence"
    profile_id = ref("profiles.id")
    kind = Column(String, nullable=False)
    current_version_id = Column(String)
    archived_at = Column(String)
    __table_args__ = (
        UniqueConstraint("profile_id", "id"),
        ForeignKeyConstraint(
            ["profile_id", "id", "current_version_id"],
            [
                "evidence_versions.profile_id",
                "evidence_versions.evidence_id",
                "evidence_versions.id",
            ],
        ),
        enum_check(
            "kind",
            "experience",
            "project",
            "skill",
            "education",
            "certification",
            "language",
            "link",
        ),
    )


class EvidenceVersion(Row, Base):
    __tablename__ = "evidence_versions"
    profile_id = ref("profiles.id")
    evidence_id = Column(String, nullable=False)
    version_number = Column(Integer, nullable=False)
    schema_version = Column(Integer, nullable=False, default=1)
    payload_json = Column(JSON, nullable=False)
    content_hash = Column(String, nullable=False)
    support_count = Column(Integer, nullable=False, default=0)
    __table_args__ = (
        ForeignKeyConstraint(
            ["profile_id", "evidence_id"], ["profile_evidence.profile_id", "profile_evidence.id"]
        ),
        UniqueConstraint("profile_id", "id"),
        UniqueConstraint("profile_id", "evidence_id", "id"),
        UniqueConstraint("evidence_id", "version_number"),
        CheckConstraint("version_number > 0"),
    )


class EvidenceSupport(Base):
    __tablename__ = "evidence_support"
    profile_id = ref("profiles.id")
    evidence_version_id = Column(String, primary_key=True)
    supporting_version_id = Column(String, primary_key=True)
    __table_args__ = (
        ForeignKeyConstraint(
            ["profile_id", "evidence_version_id"],
            ["evidence_versions.profile_id", "evidence_versions.id"],
        ),
        ForeignKeyConstraint(
            ["profile_id", "supporting_version_id"],
            ["evidence_versions.profile_id", "evidence_versions.id"],
        ),
        CheckConstraint("evidence_version_id != supporting_version_id"),
    )


class ProfileVersionEvidence(Base):
    __tablename__ = "profile_version_evidence"
    profile_id = ref("profiles.id")
    profile_version_id = Column(String, primary_key=True)
    evidence_version_id = Column(String, primary_key=True)
    __table_args__ = (
        ForeignKeyConstraint(
            ["profile_id", "profile_version_id"],
            ["profile_versions.profile_id", "profile_versions.id"],
        ),
        ForeignKeyConstraint(
            ["profile_id", "evidence_version_id"],
            ["evidence_versions.profile_id", "evidence_versions.id"],
        ),
    )


class PreferenceSet(Row, Base):
    __tablename__ = "preference_sets"
    profile_id = ref("profiles.id")
    __table_args__ = (UniqueConstraint("profile_id"), UniqueConstraint("profile_id", "id"))


class PreferenceVersion(Row, Base):
    __tablename__ = "preference_versions"
    profile_id = ref("profiles.id")
    preference_set_id = Column(String, nullable=False)
    version_number = Column(Integer, nullable=False)
    schema_version = Column(Integer, nullable=False, default=1)
    criteria_json = Column(JSON, nullable=False)
    content_hash = Column(String, nullable=False)
    __table_args__ = (
        ForeignKeyConstraint(
            ["profile_id", "preference_set_id"],
            ["preference_sets.profile_id", "preference_sets.id"],
        ),
        UniqueConstraint("profile_id", "id"),
        UniqueConstraint("preference_set_id", "version_number"),
        CheckConstraint("version_number > 0"),
    )


class Source(Row, Base):
    __tablename__ = "sources"
    code = Column(String, nullable=False, unique=True)
    name = Column(String, nullable=False)
    adapter_version = Column(String, nullable=False)
    supported_access_method = Column(String, nullable=False)
    capabilities_json = Column(JSON, nullable=False, default=dict)
    limitations_json = Column(JSON, nullable=False, default=list)


class SourceConnection(Row, Base):
    __tablename__ = "source_connections"
    source_id = ref("sources.id")
    label = Column(String, nullable=False)
    access_method = Column(String, nullable=False)
    session_reference = Column(String)
    status = Column(String, nullable=False, default="unconfigured")
    __table_args__ = (UniqueConstraint("source_id", "id"),)


class SearchConfiguration(Row, Base):
    __tablename__ = "search_configurations"
    profile_id = ref("profiles.id")
    name = Column(String, nullable=False)
    revision = Column(Integer, nullable=False, default=1)
    criteria_json = Column(JSON, nullable=False)
    budgets_json = Column(JSON, nullable=False)
    enabled = Column(Boolean, nullable=False, default=True)
    updated_at = Column(String, nullable=False, default=now)
    __table_args__ = (UniqueConstraint("profile_id", "id"), CheckConstraint("revision > 0"))


class SearchSource(Base):
    __tablename__ = "search_sources"
    search_id = Column(String, ForeignKey("search_configurations.id"), primary_key=True)
    source_id = Column(String, ForeignKey("sources.id"), primary_key=True)
    connection_id = Column(String)
    settings_json = Column(JSON, nullable=False, default=dict)
    __table_args__ = (
        UniqueConstraint("search_id", "source_id"),
        ForeignKeyConstraint(
            ["source_id", "connection_id"],
            ["source_connections.source_id", "source_connections.id"],
        ),
    )


class Schedule(Row, Base):
    __tablename__ = "schedules"
    profile_id = ref("profiles.id")
    search_id = Column(String, nullable=False)
    enabled = Column(Boolean, nullable=False, default=False)
    timezone = Column(String, nullable=False)
    trigger_json = Column(JSON, nullable=False)
    overlap_policy = Column(String, nullable=False)
    retry_policy_json = Column(JSON, nullable=False)
    next_run_at = Column(String)
    __table_args__ = (
        ForeignKeyConstraint(
            ["profile_id", "search_id"],
            ["search_configurations.profile_id", "search_configurations.id"],
        ),
        UniqueConstraint("profile_id", "search_id", "id"),
    )


class Run(Row, Base):
    __tablename__ = "runs"
    profile_id = ref("profiles.id")
    search_id = Column(String, nullable=False)
    profile_version_id = Column(String, nullable=False)
    preference_version_id = Column(String, nullable=False)
    origin = Column(String, nullable=False)
    schedule_id = Column(String)
    configuration_snapshot_json = Column(JSON, nullable=False)
    idempotency_key = Column(String, nullable=False)
    status = Column(String, nullable=False, default="queued")
    requested_at = Column(String, nullable=False, default=now)
    started_at = Column(String)
    finished_at = Column(String)
    heartbeat_at = Column(String)
    cancel_requested_at = Column(String)
    claim_token = Column(String)
    lease_expires_at = Column(String)
    attempt_number = Column(Integer, nullable=False, default=0)
    max_attempts = Column(Integer, nullable=False, default=1)
    next_retry_at = Column(String)
    counts_json = Column(JSON, nullable=False, default=dict)
    diagnostics_json = Column(JSON, nullable=False, default=list)
    __table_args__ = (
        ForeignKeyConstraint(
            ["profile_id", "search_id"],
            ["search_configurations.profile_id", "search_configurations.id"],
        ),
        ForeignKeyConstraint(
            ["profile_id", "profile_version_id"],
            ["profile_versions.profile_id", "profile_versions.id"],
        ),
        ForeignKeyConstraint(
            ["profile_id", "preference_version_id"],
            ["preference_versions.profile_id", "preference_versions.id"],
        ),
        ForeignKeyConstraint(
            ["profile_id", "search_id", "schedule_id"],
            ["schedules.profile_id", "schedules.search_id", "schedules.id"],
        ),
        UniqueConstraint("profile_id", "id"),
        UniqueConstraint("profile_id", "idempotency_key"),
        enum_check(
            "status",
            "queued",
            "running",
            "completed",
            "partial",
            "failed",
            "cancelled",
            "interrupted",
        ),
        enum_check("origin", "manual", "scheduled"),
        CheckConstraint(
            "(origin = 'scheduled' AND schedule_id IS NOT NULL) OR (origin = 'manual' AND schedule_id IS NULL)"
        ),
        CheckConstraint("attempt_number >= 0 AND max_attempts > 0"),
        Index("ix_runs_profile_time", "profile_id", "requested_at"),
    )


class RunCheckpoint(Row, Base):
    __tablename__ = "run_checkpoints"
    run_id = ref("runs.id")
    stage = Column(String, nullable=False)
    checkpoint_key = Column(String, nullable=False)
    payload_json = Column(JSON, nullable=False)
    __table_args__ = (UniqueConstraint("run_id", "stage", "checkpoint_key"),)


class RunSourceResult(Row, Base):
    __tablename__ = "run_source_results"
    run_id = ref("runs.id")
    source_id = ref("sources.id")
    connection_id = Column(String)
    status = Column(String, nullable=False, default="queued")
    started_at = Column(String)
    finished_at = Column(String)
    coverage_json = Column(JSON, nullable=False, default=dict)
    counts_json = Column(JSON, nullable=False, default=dict)
    diagnostics_json = Column(JSON, nullable=False, default=list)
    attempt_number = Column(Integer, nullable=False, default=0)
    next_retry_at = Column(String)
    __table_args__ = (
        UniqueConstraint("run_id", "source_id"),
        UniqueConstraint("source_id", "id"),
        ForeignKeyConstraint(
            ["source_id", "connection_id"],
            ["source_connections.source_id", "source_connections.id"],
        ),
        enum_check(
            "status",
            "queued",
            "running",
            "completed",
            "partial",
            "failed",
            "cancelled",
            "interrupted",
        ),
    )


class Job(Row, Base):
    __tablename__ = "jobs"
    first_seen_at = Column(String, nullable=False)
    last_seen_at = Column(String, nullable=False)
    lifecycle_status = Column(String, nullable=False, default="unknown")
    __table_args__ = (enum_check("lifecycle_status", "unknown", "open", "closed"),)


class JobSourceRecord(Row, Base):
    __tablename__ = "job_source_records"
    job_id = ref("jobs.id")
    source_id = ref("sources.id")
    source_listing_id = Column(String)
    original_url = Column(Text, nullable=False)
    normalized_url = Column(Text, nullable=False)
    first_seen_at = Column(String, nullable=False)
    last_seen_at = Column(String, nullable=False)
    current_version_id = Column(String)
    __table_args__ = (
        UniqueConstraint("source_id", "source_listing_id"),
        UniqueConstraint("source_id", "id"),
        ForeignKeyConstraint(
            ["id", "current_version_id"], ["job_versions.job_source_record_id", "job_versions.id"]
        ),
        Index(
            "uq_source_url_fallback",
            "source_id",
            "normalized_url",
            unique=True,
            sqlite_where=text("source_listing_id IS NULL"),
        ),
        Index("ix_source_url", "source_id", "normalized_url"),
    )


class JobVersion(Row, Base):
    __tablename__ = "job_versions"
    job_source_record_id = ref("job_source_records.id")
    version_number = Column(Integer, nullable=False)
    schema_version = Column(Integer, nullable=False, default=1)
    source_fingerprint = Column(String, nullable=False)
    original_description = Column(Text, nullable=False)
    raw_fields_json = Column(JSON, nullable=False)
    capture_at = Column(String, nullable=False)
    source_published_at = Column(String)
    source_updated_at = Column(String)
    language = Column(String)
    completeness = Column(String, nullable=False)
    access_result = Column(String, nullable=False, default="captured")
    __table_args__ = (
        UniqueConstraint("job_source_record_id", "version_number"),
        UniqueConstraint("job_source_record_id", "id"),
        CheckConstraint("version_number > 0 AND length(original_description) > 0"),
        enum_check("completeness", "full", "partial", "snippet"),
        enum_check("access_result", "captured"),
    )


class JobExtractionRevision(Row, Base):
    __tablename__ = "job_extraction_revisions"
    job_version_id = ref("job_versions.id")
    revision_number = Column(Integer, nullable=False)
    schema_version = Column(Integer, nullable=False, default=1)
    extractor_version = Column(String, nullable=False)
    canonical_json = Column(JSON, nullable=False)
    content_hash = Column(String, nullable=False)
    title = Column(String)
    employer_name = Column(String)
    location_raw = Column(String)
    location_normalized = Column(String)
    country = Column(String)
    modality = Column(String)
    contract_type = Column(String)
    working_time = Column(String)
    salary_minimum = Column(String)  # Exact decimal text, never SQLite REAL.
    salary_maximum = Column(String)
    currency = Column(String)
    pay_period = Column(String)
    pay_basis = Column(String)
    application_deadline = Column(String)
    __table_args__ = (
        UniqueConstraint("job_version_id", "revision_number"),
        UniqueConstraint("job_version_id", "id"),
        CheckConstraint("revision_number > 0"),
        Index("ix_extraction_title", "title"),
    )


class RunObservation(Row, Base):
    __tablename__ = "run_observations"
    source_id = ref("sources.id")
    run_source_result_id = Column(String, nullable=False)
    job_source_record_id = Column(String)
    job_version_id = Column(String)
    observed_at = Column(String, nullable=False)
    outcome = Column(String, nullable=False)
    diagnostics_json = Column(JSON, nullable=False, default=list)
    external_locator = Column(String)
    original_url = Column(Text)
    normalized_url = Column(Text)
    __table_args__ = (
        ForeignKeyConstraint(
            ["source_id", "run_source_result_id"],
            ["run_source_results.source_id", "run_source_results.id"],
        ),
        ForeignKeyConstraint(
            ["source_id", "job_source_record_id"],
            ["job_source_records.source_id", "job_source_records.id"],
        ),
        ForeignKeyConstraint(
            ["job_source_record_id", "job_version_id"],
            ["job_versions.job_source_record_id", "job_versions.id"],
        ),
        enum_check("outcome", "new", "changed", "unchanged", "failed"),
        CheckConstraint(
            "(outcome = 'failed' AND job_version_id IS NULL) OR (outcome != 'failed' AND job_version_id IS NOT NULL AND job_source_record_id IS NOT NULL)"
        ),
        Index("ix_observation_run_time", "run_source_result_id", "observed_at"),
        Index("ix_observation_source_url", "source_id", "normalized_url"),
    )


class CorrectionSet(Row, Base):
    __tablename__ = "correction_sets"
    extraction_id = ref("job_extraction_revisions.id")
    revision_number = Column(Integer, nullable=False)
    parent_set_id = Column(String)
    content_hash = Column(String, nullable=False)
    correction_count = Column(Integer, nullable=False, default=0)
    __table_args__ = (
        UniqueConstraint("extraction_id", "id"),
        UniqueConstraint("extraction_id", "revision_number"),
        ForeignKeyConstraint(
            ["extraction_id", "parent_set_id"],
            ["correction_sets.extraction_id", "correction_sets.id"],
        ),
        CheckConstraint("revision_number >= 0"),
    )


class Correction(Row, Base):
    __tablename__ = "corrections"
    correction_set_id = ref("correction_sets.id")
    field_path = Column(String, nullable=False)
    original_value_json = Column(JSON, nullable=False)
    corrected_value_json = Column(JSON, nullable=False)
    reason = Column(String, nullable=False)
    evidence_json = Column(JSON, nullable=False, default=list)
    __table_args__ = (UniqueConstraint("correction_set_id", "field_path"),)


class ProfileJobState(Base):
    __tablename__ = "profile_job_states"
    profile_id = Column(String, ForeignKey("profiles.id"), primary_key=True)
    job_id = Column(String, ForeignKey("jobs.id"), primary_key=True)
    status = Column(String, nullable=False, default="new")
    reason = Column(String)
    revision = Column(Integer, nullable=False, default=0)
    changed_at = Column(String, nullable=False, default=now)
    __table_args__ = (
        enum_check("status", "new", "saved", "dismissed", "applied", "following"),
        CheckConstraint("revision >= 0"),
    )


class JobDecisionEvent(Row, Base):
    __tablename__ = "job_decision_events"
    profile_id = ref("profiles.id")
    job_id = ref("jobs.id")
    previous_state = Column(String, nullable=False)
    new_state = Column(String, nullable=False)
    reason = Column(String)
    channel = Column(String, nullable=False)
    idempotency_key = Column(String, nullable=False)
    state_revision = Column(Integer, nullable=False)
    acted_at = Column(String, nullable=False, default=now)
    __table_args__ = (
        UniqueConstraint("profile_id", "idempotency_key"),
        ForeignKeyConstraint(
            ["profile_id", "job_id"], ["profile_job_states.profile_id", "profile_job_states.job_id"]
        ),
        enum_check("previous_state", "new", "saved", "dismissed", "applied", "following"),
        enum_check("new_state", "new", "saved", "dismissed", "applied", "following"),
    )


class DecisionReceipt(Row, Base):
    __tablename__ = "decision_receipts"
    profile_id = ref("profiles.id")
    idempotency_key = Column(String, nullable=False)
    request_hash = Column(String, nullable=False)
    event_id = ref("job_decision_events.id", nullable=True)
    state_revision = Column(Integer, nullable=False)
    __table_args__ = (UniqueConstraint("profile_id", "idempotency_key"),)


class PossibleDuplicate(Row, Base):
    __tablename__ = "possible_duplicates"
    left_job_id = ref("jobs.id")
    right_job_id = ref("jobs.id")
    confidence = Column(String)
    evidence_json = Column(JSON, nullable=False)
    review_status = Column(String, nullable=False, default="pending")
    decision_at = Column(String)
    __table_args__ = (
        UniqueConstraint("left_job_id", "right_job_id"),
        CheckConstraint("left_job_id < right_job_id"),
    )


class ModelSpec(Row, Base):
    __tablename__ = "model_specs"
    purpose = Column(String, nullable=False)
    runtime = Column(String, nullable=False)
    model_name = Column(String, nullable=False)
    immutable_revision = Column(String, nullable=False)
    artifact_digest = Column(String)
    dimension = Column(Integer)
    input_convention_version = Column(String, nullable=False)
    distance_metric = Column(String)
    license_reference = Column(String)
    __table_args__ = (
        UniqueConstraint(
            "runtime", "model_name", "immutable_revision", "input_convention_version", "purpose"
        ),
        CheckConstraint("dimension IS NULL OR dimension > 0"),
    )


class Evaluation(Row, Base):
    __tablename__ = "evaluations"
    profile_id = ref("profiles.id")
    correction_set_id = ref("correction_sets.id")
    profile_version_id = Column(String, nullable=False)
    preference_version_id = Column(String, nullable=False)
    policy_version = Column(String, nullable=False)
    prompt_version = Column(String, nullable=False)
    model_spec_id = ref("model_specs.id")
    retrieval_config_version = Column(String, nullable=False)
    input_fingerprint = Column(String, nullable=False)
    status = Column(String, nullable=False)
    summary_json = Column(JSON, nullable=False)
    assessment_json = Column(JSON, nullable=False)
    recommendation = Column(String)
    review_priority = Column(String)
    errors_json = Column(JSON, nullable=False, default=list)
    criterion_count = Column(Integer, nullable=False, default=0)
    evidence_count = Column(Integer, nullable=False, default=0)
    __table_args__ = (
        ForeignKeyConstraint(
            ["profile_id", "profile_version_id"],
            ["profile_versions.profile_id", "profile_versions.id"],
        ),
        ForeignKeyConstraint(
            ["profile_id", "preference_version_id"],
            ["preference_versions.profile_id", "preference_versions.id"],
        ),
        UniqueConstraint("profile_id", "id"),
        UniqueConstraint("profile_id", "profile_version_id", "id"),
        UniqueConstraint("profile_id", "input_fingerprint"),
        enum_check("status", "completed", "failed"),
    )


class CriterionResult(Row, Base):
    __tablename__ = "criterion_results"
    evaluation_id = ref("evaluations.id")
    criterion_id = Column(String, nullable=False)
    classification = Column(String, nullable=False)
    result = Column(String, nullable=False)
    facts_json = Column(JSON, nullable=False)
    evidence_json = Column(JSON, nullable=False)
    reason = Column(String, nullable=False)
    __table_args__ = (
        UniqueConstraint("evaluation_id", "criterion_id"),
        enum_check("result", "meets", "violates", "insufficient_information"),
        enum_check("classification", "mandatory", "flexible"),
    )


class ContentFragment(Row, Base):
    __tablename__ = "content_fragments"
    profile_id = Column(String)
    evidence_version_id = Column(String)
    correction_set_id = ref("correction_sets.id", nullable=True)
    section_kind = Column(String, nullable=False)
    ordinal = Column(Integer, nullable=False)
    text = Column(Text, nullable=False)
    start_offset = Column(Integer, nullable=False)
    end_offset = Column(Integer, nullable=False)
    content_hash = Column(String, nullable=False)
    chunker_version = Column(String, nullable=False)
    __table_args__ = (
        ForeignKeyConstraint(
            ["profile_id", "evidence_version_id"],
            ["evidence_versions.profile_id", "evidence_versions.id"],
        ),
        CheckConstraint(
            "(evidence_version_id IS NOT NULL AND profile_id IS NOT NULL AND correction_set_id IS NULL) OR (evidence_version_id IS NULL AND profile_id IS NULL AND correction_set_id IS NOT NULL)"
        ),
        CheckConstraint("ordinal >= 0 AND start_offset >= 0 AND end_offset > start_offset"),
        UniqueConstraint("evidence_version_id", "section_kind", "ordinal", "chunker_version"),
        UniqueConstraint("correction_set_id", "section_kind", "ordinal", "chunker_version"),
        UniqueConstraint("profile_id", "evidence_version_id", "id"),
    )


class EvaluationEvidence(Row, Base):
    __tablename__ = "evaluation_evidence"
    profile_id = ref("profiles.id")
    profile_version_id = Column(String, nullable=False)
    evaluation_id = Column(String, nullable=False)
    requirement_reference = Column(String, nullable=False)
    evidence_version_id = Column(String)
    fragment_id = Column(String)
    support_kind = Column(String, nullable=False)
    rationale = Column(String, nullable=False)
    __table_args__ = (
        ForeignKeyConstraint(
            ["profile_id", "profile_version_id", "evaluation_id"],
            ["evaluations.profile_id", "evaluations.profile_version_id", "evaluations.id"],
        ),
        ForeignKeyConstraint(
            ["profile_version_id", "evidence_version_id"],
            [
                "profile_version_evidence.profile_version_id",
                "profile_version_evidence.evidence_version_id",
            ],
        ),
        ForeignKeyConstraint(
            ["profile_id", "evidence_version_id", "fragment_id"],
            [
                "content_fragments.profile_id",
                "content_fragments.evidence_version_id",
                "content_fragments.id",
            ],
        ),
        CheckConstraint("fragment_id IS NULL OR evidence_version_id IS NOT NULL"),
        enum_check(
            "support_kind", "direct", "transferable", "not_evidenced", "contradictory", "unclear"
        ),
    )


class EvaluationDisagreement(Row, Base):
    __tablename__ = "evaluation_disagreements"
    profile_id = ref("profiles.id")
    evaluation_id = Column(String, nullable=False)
    reason = Column(String, nullable=False)
    __table_args__ = (
        ForeignKeyConstraint(
            ["profile_id", "evaluation_id"], ["evaluations.profile_id", "evaluations.id"]
        ),
    )


class Embedding(Row, Base):
    __tablename__ = "embeddings"
    fragment_id = ref("content_fragments.id")
    model_spec_id = ref("model_specs.id")
    input_hash = Column(String, nullable=False)
    vector_blob = Column(LargeBinary)
    dimension = Column(Integer, nullable=False)
    dtype = Column(String, nullable=False, default="float32-le-v1")
    normalization = Column(String, nullable=False)
    status = Column(String, nullable=False)
    error_code = Column(String)
    __table_args__ = (
        UniqueConstraint("fragment_id", "model_spec_id", "input_hash"),
        CheckConstraint("dimension > 0"),
        CheckConstraint(
            "(status = 'ready' AND vector_blob IS NOT NULL AND length(vector_blob) = dimension * 4 AND error_code IS NULL) OR (status = 'failed' AND vector_blob IS NULL AND error_code IS NOT NULL)"
        ),
        enum_check("dtype", "float32-le-v1"),
        enum_check("normalization", "none", "l2"),
    )


class IndexBuild(Row, Base):
    __tablename__ = "index_builds"
    profile_id = ref("profiles.id")
    model_spec_id = ref("model_specs.id", nullable=True)
    index_kind = Column(String, nullable=False)
    configuration_version = Column(String, nullable=False)
    input_fingerprint = Column(String, nullable=False)
    status = Column(String, nullable=False)
    started_at = Column(String, nullable=False, default=now)
    finished_at = Column(String)
    error_code = Column(String)
    counts_json = Column(JSON, nullable=False, default=dict)
    __table_args__ = (enum_check("status", "building", "ready", "stale", "failed"),)


class IndexBuildFragment(Base):
    __tablename__ = "index_build_fragments"
    build_id = Column(String, ForeignKey("index_builds.id"), primary_key=True)
    fragment_id = Column(String, ForeignKey("content_fragments.id"), primary_key=True)
    embedding_id = ref("embeddings.id", nullable=True)


class NotificationChannel(Row, Base):
    __tablename__ = "notification_channels"
    channel = Column(String, nullable=False)
    external_user_id = Column(String, nullable=False)
    external_chat_id = Column(String, nullable=False)
    enabled = Column(Boolean, nullable=False, default=False)
    verified_at = Column(String)
    __table_args__ = (UniqueConstraint("channel", "external_user_id", "external_chat_id"),)


class NotificationEvent(Row, Base):
    __tablename__ = "notification_events"
    profile_id = ref("profiles.id")
    job_id = ref("jobs.id")
    job_version_id = ref("job_versions.id", nullable=True)
    evaluation_id = Column(String)
    event_kind = Column(String, nullable=False)
    deduplication_key = Column(String, nullable=False)
    payload_json = Column(JSON, nullable=False)
    status = Column(String, nullable=False)
    __table_args__ = (
        UniqueConstraint("profile_id", "deduplication_key"),
        ForeignKeyConstraint(
            ["profile_id", "evaluation_id"], ["evaluations.profile_id", "evaluations.id"]
        ),
    )


class NotificationDelivery(Row, Base):
    __tablename__ = "notification_deliveries"
    event_id = ref("notification_events.id")
    channel_id = ref("notification_channels.id")
    attempt_number = Column(Integer, nullable=False)
    status = Column(String, nullable=False)
    external_message_id = Column(String)
    next_retry_at = Column(String)
    sent_at = Column(String)
    error_code = Column(String)
    __table_args__ = (
        UniqueConstraint("event_id", "channel_id", "attempt_number"),
        CheckConstraint("attempt_number > 0"),
    )


class CallbackReceipt(Row, Base):
    __tablename__ = "callback_receipts"
    channel_id = ref("notification_channels.id")
    profile_id = ref("profiles.id")
    job_id = ref("jobs.id")
    delivery_id = ref("notification_deliveries.id")
    external_callback_id = Column(String, nullable=False, unique=True)
    expected_state_revision = Column(Integer, nullable=False)
    action = Column(String, nullable=False)
    status = Column(String, nullable=False)
    processed_at = Column(String)
    error_code = Column(String)


class Draft(Row, Base):
    __tablename__ = "drafts"
    profile_id = ref("profiles.id")
    evaluation_id = Column(String, nullable=False)
    profile_version_id = Column(String, nullable=False)
    correction_set_id = ref("correction_sets.id")
    draft_type = Column(String, nullable=False)
    prompt_version = Column(String, nullable=False)
    model_spec_id = ref("model_specs.id")
    generated_text = Column(Text, nullable=False)
    status = Column(String, nullable=False)
    __table_args__ = (
        ForeignKeyConstraint(
            ["profile_id", "profile_version_id", "evaluation_id"],
            ["evaluations.profile_id", "evaluations.profile_version_id", "evaluations.id"],
        ),
    )


class DraftEvidence(Base):
    __tablename__ = "draft_evidence"
    draft_id = Column(String, ForeignKey("drafts.id"), primary_key=True)
    evidence_version_id = Column(String, ForeignKey("evidence_versions.id"), primary_key=True)


class DraftRevision(Row, Base):
    __tablename__ = "draft_revisions"
    draft_id = ref("drafts.id")
    revision_number = Column(Integer, nullable=False)
    edited_text = Column(Text, nullable=False)
    __table_args__ = (
        UniqueConstraint("draft_id", "revision_number"),
        CheckConstraint("revision_number > 0"),
    )


IMMUTABLE_TABLES = (
    "profile_versions",
    "evidence_versions",
    "evidence_support",
    "profile_version_evidence",
    "preference_versions",
    "job_versions",
    "job_extraction_revisions",
    "run_observations",
    "correction_sets",
    "corrections",
    "job_decision_events",
    "decision_receipts",
    "model_specs",
    "evaluations",
    "criterion_results",
    "evaluation_evidence",
    "evaluation_disagreements",
    "content_fragments",
    "drafts",
    "draft_evidence",
    "draft_revisions",
    "index_build_fragments",
)
