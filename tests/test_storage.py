import math
import sqlite3
import struct
from concurrent.futures import ThreadPoolExecutor
from datetime import UTC, datetime
from decimal import Decimal

import pytest
from pydantic import ValidationError
from sqlalchemy import func, select, text
from sqlalchemy.exc import IntegrityError

from jobfinder.schemas.contracts import (
    Capture,
    Criterion,
    CriterionFinding,
    EvaluationOutput,
    EvidenceFinding,
    Fact,
    JobData,
    Money,
    PartialDate,
    Preferences,
    ProfileContent,
    Requirement,
    VectorInput,
)
from jobfinder.services.storage import Storage, insert, normalized_url
from jobfinder.storage import models as m
from jobfinder.storage.database import (
    Conflict,
    Database,
    IncompatibleSchema,
    StorageError,
    backup,
    restore,
)


def capture(source, **changes):
    values = dict(
        source_id=source,
        source_listing_id="synthetic-1",
        original_url="https://example.invalid/job/1?utm_source=synthetic",
        original_description="Synthetic role: build reliable systems.",
        canonical=JobData(title=Fact(value="Synthetic Engineer", status="known")),
        extraction_revision="synthetic-extractor-v1",
        captured_at=datetime.now(UTC),
        completeness="full",
    )
    values.update(changes)
    return Capture(**values)


def count(db, cls):
    with db.transaction(write=False) as session:
        return session.scalar(select(func.count()).select_from(cls))


def test_f05_t01_restart_exact_salary_unknowns(system):
    db, storage, source, profiles = system
    data = JobData(
        salary=Fact(
            value=Money(minimum=Decimal("123456.7890123456789"), currency="EUR"), status="known"
        )
    )
    stored = profiles[0]["store"].capture(profiles[0]["run"], capture(source, canonical=data))
    db.close()
    restarted = Database(db.path).initialize()
    try:
        with restarted.transaction(write=False) as session:
            extraction = session.get(m.JobExtractionRevision, stored["extraction_id"])
            assert extraction.salary_minimum == "123456.7890123456789"
            assert extraction.canonical_json["salary"]["value"]["minimum"] == "123456.7890123456789"
            assert extraction.canonical_json["modality"] == {
                "value": None,
                "status": "unknown",
                "excerpts": [],
            }
            assert session.get(m.JobVersion, stored["version_id"]).original_description.startswith(
                "Synthetic role"
            )
            assert session.get(m.JobSourceRecord, stored["record_id"]).original_url.endswith(
                "utm_source=synthetic"
            )
    finally:
        restarted.close()


def test_f05_t02_profiles_share_jobs_not_decisions(system):
    db, _, source, profiles = system
    a, b = [p["store"] for p in profiles]
    first = a.capture(profiles[0]["run"], capture(source))
    second = b.capture(profiles[1]["run"], capture(source))
    assert first["job_id"] == second["job_id"]
    a.decide(first["job_id"], "saved", expected_revision=0, idempotency_key="save")
    b.decide(first["job_id"], "dismissed", expected_revision=0, idempotency_key="dismiss")
    assert a.get_state(first["job_id"])["status"] == "saved"
    assert b.get_state(first["job_id"])["status"] == "dismissed"
    assert count(db, m.Job) == 1
    assert count(db, m.JobVersion) == 1
    assert count(db, m.RunObservation) == 2
    with pytest.raises(StorageError):
        a.start_run(profiles[1]["search"], "foreign")
    with pytest.raises(StorageError):
        a.revise(ProfileContent(), Preferences(), [profiles[1]["evidence"]], expected_revision=1)
    with pytest.raises(IntegrityError), db.transaction() as session:
        insert(
            session,
            m.ProfileVersionEvidence,
            profile_id=a.profile_id,
            profile_version_id=profiles[0]["version"],
            evidence_version_id=profiles[1]["evidence"],
        )


def test_f05_t03_identity_versions_observations_and_failure(system):
    db, _, source, profiles = system
    p = profiles[0]
    scoped = p["store"]
    first = scoped.capture(p["run"], capture(source))
    run2 = scoped.start_run(p["search"], "run2")
    unchanged = scoped.capture(run2, capture(source))
    other_search = scoped.create_search("Another query", [source])
    other_run = scoped.start_run(other_search, "other-search")
    assert scoped.capture(other_run, capture(source))["version_id"] == first["version_id"]
    changed = scoped.capture(
        run2, capture(source, original_description="Synthetic role: teach mathematics.")
    )
    scoped.failed_capture(run2, source, error_code="access_failed", record_id=first["record_id"])
    assert unchanged["outcome"] == "unchanged"
    assert changed["outcome"] == "changed"
    assert changed["job_id"] == first["job_id"]
    assert count(db, m.JobVersion) == 2
    assert count(db, m.RunObservation) == 5
    with db.transaction(write=False) as session:
        observation = session.scalar(
            select(m.RunObservation).where(m.RunObservation.outcome == "failed")
        )
        assert observation.job_version_id is None
        assert session.get(m.Job, first["job_id"]).lifecycle_status == "unknown"
        assert (
            session.get(m.JobVersion, first["version_id"]).original_description
            != session.get(m.JobVersion, changed["version_id"]).original_description
        )


def test_url_fallback_promotes_to_source_id_without_merging_distinct_ids(system):
    db, _, source, profiles = system
    p = profiles[0]
    a = p["store"].capture(p["run"], capture(source, source_listing_id=None))
    b = p["store"].capture(p["run"], capture(source))
    assert a["record_id"] == b["record_id"]
    c = p["store"].capture(p["run"], capture(source, source_listing_id="different-stable-id"))
    assert c["record_id"] != b["record_id"]
    with pytest.raises(Conflict):
        p["store"].capture(p["run"], capture(source, source_listing_id=None))
    assert count(db, m.Job) == 2
    assert (
        normalized_url("https://example.invalid/job?id=1&utm_source=x#view")
        == "https://example.invalid/job?id=1"
    )
    with pytest.raises(ValueError):
        normalized_url("https://secret:password@example.invalid/job")


def test_f05_t04_corrections_reextraction_and_evaluation_provenance(system):
    db, storage, source, profiles = system
    p = profiles[0]
    requirement = Requirement(
        reference="req-1", category="skill", text="Synthetic skill", classification="mandatory"
    )
    original = JobData(requirements=Fact(value=[requirement], status="known"))
    first = p["store"].capture(p["run"], capture(source, canonical=original))
    corrected = storage.correct(
        first["extraction_id"],
        {"title": {"value": "Corrected title", "status": "known"}},
        expected_revision=0,
        reason="Synthetic source verification",
    )
    assert storage.effective_data(corrected).title.value == "Corrected title"
    assert storage.effective_data(first["correction_set_id"]).title.value is None
    model = storage.register_model(
        purpose="generation",
        runtime="synthetic",
        name="fake",
        revision="immutable-1",
        input_convention="v1",
    )
    output = EvaluationOutput(
        status="completed",
        factual_summary=["Synthetic summary"],
        assessment=["Synthetic assessment"],
        evidence=[
            EvidenceFinding(
                requirement_reference="req-1",
                evidence_version_id=p["evidence"],
                support_kind="transferable",
                rationale="Synthetic rationale",
            )
        ],
    )
    evaluation = p["store"].record_evaluation(
        correction_set_id=corrected,
        profile_version_id=p["version"],
        preference_version_id=p["preferences"],
        policy_version="v1",
        prompt_version="v1",
        model_spec_id=model,
        retrieval_config_version="none-v1",
        output=output,
    )
    with pytest.raises(StorageError):
        profiles[1]["store"].disagree(evaluation, "Not my assessment")
    p["store"].disagree(evaluation, "Synthetic disagreement")
    new_extraction = storage.reextract(
        first["version_id"],
        JobData(title=Fact(value="New extraction", status="known")),
        "extractor-v2",
    )
    assert new_extraction != first["extraction_id"]
    assert count(db, m.JobVersion) == 1
    assert count(db, m.JobExtractionRevision) == 2
    with db.transaction(write=False) as session:
        row = session.get(m.Evaluation, evaluation)
        assert row.correction_set_id == corrected
        assert row.profile_version_id == p["version"]
        assert row.prompt_version == "v1"
    with pytest.raises(Conflict):
        storage.correct(
            first["extraction_id"],
            {"title": {"value": "Race", "status": "known"}},
            expected_revision=0,
            reason="Outdated",
        )


def test_f05_t05_fake_vectors_profile_scope_model_compatibility_stale_publication(system):
    db, storage, source, profiles = system
    p, foreign = profiles
    first = p["store"].capture(p["run"], capture(source))
    fragment = storage.add_fragment(
        correction_set_id=first["correction_set_id"],
        section_kind="original_description",
        text="Synthetic",
        start_offset=0,
        end_offset=9,
        chunker_version="synthetic-v1",
    )
    model = storage.register_model(
        purpose="embedding",
        runtime="synthetic",
        name="fake",
        revision="immutable-1",
        input_convention="v1",
        dimension=3,
    )
    vector = storage.store_embedding(
        fragment, model, VectorInput(values=[0, 0, 1], normalization="l2")
    )
    assert (
        storage.store_embedding(fragment, model, VectorInput(values=[0, 0, 1], normalization="l2"))
        == vector
    )
    with db.transaction(write=False) as session:
        assert struct.unpack("<fff", session.get(m.Embedding, vector).vector_blob) == (0, 0, 1)
    with pytest.raises(ValueError):
        storage.store_embedding(fragment, model, VectorInput(values=[1, 0]))
    evidence_fragment = storage.add_fragment(
        profile_id=foreign["store"].profile_id,
        evidence_version_id=foreign["evidence"],
        section_kind="description",
        text="Synthetic",
        start_offset=0,
        end_offset=9,
        chunker_version="v1",
    )
    storage.store_embedding(evidence_fragment, model, VectorInput(values=[1, 0, 0]))
    with pytest.raises(ValueError):
        p["store"].start_index([evidence_fragment], configuration_version="v1", model_id=model)
    build = p["store"].start_index([fragment], configuration_version="v1", model_id=model)
    assert p["store"].finish_index(build) == "ready"
    assert p["store"].ready_embedding_ids(build) == [vector]
    delayed = p["store"].start_index([fragment], configuration_version="v2", model_id=model)
    p["store"].capture(
        p["run"], capture(source, original_description="A materially different synthetic role")
    )
    assert p["store"].finish_index(delayed) == "stale"
    assert p["store"].ready_embedding_ids(build) == []
    with pytest.raises(StorageError):
        foreign["store"].ready_embedding_ids(build)
    assert count(db, m.JobVersion) == 2


def test_f05_t07_rollback_immutable_history_constraints_and_safe_init(system, tmp_path):
    db, _, source, profiles = system
    with pytest.raises(RuntimeError), db.transaction() as session:
        insert(session, m.Profile, title="Rolled back")
        raise RuntimeError("Synthetic interruption")
    assert count(db, m.Profile) == 2
    with pytest.raises(IntegrityError), db.transaction() as session:
        session.execute(text("UPDATE profile_versions SET content_hash = 'changed'"))
    first = profiles[0]["store"].capture(profiles[0]["run"], capture(source))
    with pytest.raises(IntegrityError), db.transaction() as session:
        session.execute(
            text("DELETE FROM job_versions WHERE id = :id"), {"id": first["version_id"]}
        )
    with db.transaction(write=False) as session:
        assert session.scalar(text("PRAGMA foreign_keys")) == 1
        assert session.scalar(text("PRAGMA journal_mode")) == "wal"
        assert session.scalar(text("PRAGMA synchronous")) == 2
        assert session.scalar(text("PRAGMA busy_timeout")) == 5000
    assert Database(db.path).initialize().path == db.path
    incompatible = tmp_path / "unrelated.sqlite3"
    with sqlite3.connect(incompatible) as connection:
        connection.execute("CREATE TABLE original (value TEXT)")
        connection.execute("INSERT INTO original VALUES ('preserve me')")
    before = incompatible.read_bytes()
    with pytest.raises(IncompatibleSchema):
        Database(incompatible).initialize()
    assert incompatible.read_bytes() == before
    # A schema marker alone is not sufficient compatibility verification.
    malformed = tmp_path / "missing-table.sqlite3"
    with sqlite3.connect(malformed) as connection:
        connection.execute(
            "CREATE TABLE schema_info (version INTEGER PRIMARY KEY, created_at TEXT)"
        )
        connection.execute("INSERT INTO schema_info VALUES (1, 'synthetic')")
    with pytest.raises(IncompatibleSchema):
        Database(malformed).initialize()


def test_f05_t09_concurrent_identity_and_online_backup_restore(system, tmp_path):
    db, _, source, profiles = system

    def write(profile):
        other = Database(db.path).initialize()
        try:
            scoped = Storage(other).profile(profile["store"].profile_id)
            return scoped.capture(profile["run"], capture(source))
        finally:
            other.close()

    with ThreadPoolExecutor(max_workers=2) as pool:
        rows = list(pool.map(write, profiles))
    assert rows[0]["version_id"] == rows[1]["version_id"]
    assert count(db, m.Job) == 1
    saved = tmp_path / "backups/synthetic.sqlite3"
    backup(db.path, saved)
    with pytest.raises(FileExistsError):
        backup(db.path, saved)
    restored_path = tmp_path / "restored/synthetic.sqlite3"
    restore(saved, restored_path)
    recovered = Database(restored_path).initialize()
    try:
        assert count(recovered, m.RunObservation) == 2
        assert count(recovered, m.Profile) == 2
    finally:
        recovered.close()
    with pytest.raises(FileExistsError):
        restore(saved, db.path)
    assert saved.stat().st_mode & 0o777 == 0o600


def test_profile_optimistic_concurrency_and_action_idempotency(system):
    db, _, source, profiles = system
    p = profiles[0]
    pv, _ = p["store"].revise(ProfileContent(), Preferences(), [p["evidence"]], expected_revision=1)
    with pytest.raises(Conflict):
        p["store"].revise(ProfileContent(), Preferences(), [], expected_revision=1)
    assert pv != p["version"]
    assert count(db, m.ProfileVersion) == 3
    first = p["store"].capture(p["run"], capture(source))
    event = p["store"].decide(
        first["job_id"], "following", expected_revision=0, idempotency_key="action"
    )
    assert (
        p["store"].decide(
            first["job_id"], "following", expected_revision=0, idempotency_key="action"
        )
        == event
    )
    assert (
        p["store"].decide(
            first["job_id"], "following", expected_revision=1, idempotency_key="same-state"
        )
        is None
    )
    with pytest.raises(Conflict):
        p["store"].decide(first["job_id"], "saved", expected_revision=0, idempotency_key="stale")
    with pytest.raises(Conflict):
        p["store"].decide(first["job_id"], "saved", expected_revision=1, idempotency_key="action")
    assert count(db, m.JobDecisionEvent) == 1
    assert p["store"].start_run(p["search"], "first-run") == p["run"]


def test_run_diagnostics_and_unknown_are_not_empty_success(system):
    _, _, source, profiles = system
    p = profiles[0]
    p["store"].failed_capture(p["run"], source, error_code="access_failed")
    with pytest.raises(ValueError):
        p["store"].finish_source(
            p["run"], source, status="completed", coverage={"access_succeeded": False}
        )
    p["store"].finish_source(
        p["run"],
        source,
        status="failed",
        coverage={"access_succeeded": False},
        error_codes=["access_failed"],
    )
    assert p["store"].finish_run(p["run"]) == "failed"


@pytest.mark.parametrize("value", [math.nan, math.inf, -math.inf])
def test_vector_nonfinite_rejected(value):
    with pytest.raises(ValidationError):
        VectorInput(values=[value])


def test_contract_validation_and_no_partial_evaluation(system):
    db, storage, source, profiles = system
    with pytest.raises(ValidationError):
        Fact[bool](value=False, status="unknown")
    assert Fact[bool](value=False, status="known").value is False
    with pytest.raises(ValidationError):
        PartialDate(value="2026-02-31", precision="day")
    with pytest.raises(ValidationError):
        Money(minimum=Decimal("20"), maximum=Decimal("10"))
    with pytest.raises(ValidationError):
        capture(source, original_description="")
    p = profiles[0]
    criterion = Criterion(
        criterion_id="salary",
        category="salary_minimum",
        operator="minimum",
        value=Money(minimum=Decimal("30000"), currency="EUR"),
        classification="mandatory",
    )
    pv, pref = p["store"].revise(
        ProfileContent(), Preferences(criteria=[criterion]), [p["evidence"]], expected_revision=1
    )
    first = p["store"].capture(p["run"], capture(source))
    model = storage.register_model(
        purpose="generation", runtime="synthetic", name="fake", revision="v1", input_convention="v1"
    )
    params = dict(
        correction_set_id=first["correction_set_id"],
        profile_version_id=pv,
        preference_version_id=pref,
        policy_version="v1",
        prompt_version="v1",
        model_spec_id=model,
        retrieval_config_version="none",
    )
    with pytest.raises(ValueError):
        p["store"].record_evaluation(
            **params,
            output=EvaluationOutput(
                status="completed",
                criteria=[
                    CriterionFinding(criterion_id="foreign", result="meets", reason="Invalid")
                ],
            ),
        )
    assert count(db, m.Evaluation) == 0
    p["store"].record_evaluation(
        **params,
        output=EvaluationOutput(
            status="completed",
            criteria=[
                CriterionFinding(
                    criterion_id="salary",
                    result="insufficient_information",
                    reason="Salary unknown",
                )
            ],
        ),
    )
    with db.transaction(write=False) as session:
        result = session.scalar(select(m.CriterionResult))
        assert result.classification == "mandatory"
        assert result.result == "insufficient_information"
