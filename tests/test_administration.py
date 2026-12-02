import os
import sqlite3
import subprocess
import sys
import time

import pytest
from sqlalchemy import select
from sqlalchemy.exc import IntegrityError, OperationalError

from jobfinder.schemas.contracts import VectorInput
from jobfinder.services.storage import insert
from jobfinder.storage import models as m
from jobfinder.storage.database import Database, IncompatibleSchema


def command(*args):
    result = subprocess.run(
        [sys.executable, "-m", "jobfinder.cli", *map(str, args)],
        capture_output=True,
        text=True,
        timeout=30,
    )
    assert result.returncode == 0, result.stderr
    return result


def test_real_cli_initialize_backup_restore_restart(tmp_path):
    original = tmp_path / "runtime/synthetic.sqlite3"
    saved = tmp_path / "backup/synthetic.sqlite3"
    restored = tmp_path / "restored/synthetic.sqlite3"
    command("--help")
    command("--database", original, "init")
    from jobfinder.services.storage import Storage

    db = Database(original).initialize()
    profile_id = Storage(db).create_profile("Synthetic persisted profile")
    db.close()
    command("--database", original, "check")
    command("--database", original, "init")
    command("--database", original, "backup", saved)
    command("--database", saved, "restore", restored)
    command("--database", restored, "check")
    # A separate Python process, not merely a new engine, reads the committed row.
    read = subprocess.run(
        [
            sys.executable,
            "-c",
            "import sqlite3,sys; c=sqlite3.connect(sys.argv[1]); print(c.execute('SELECT title FROM profiles WHERE id=?',(sys.argv[2],)).fetchone()[0])",
            str(restored),
            profile_id,
        ],
        capture_output=True,
        text=True,
        timeout=30,
    )
    assert read.returncode == 0
    assert read.stdout.strip() == "Synthetic persisted profile"
    assert original.stat().st_mode & 0o777 == 0o600
    assert original.parent.stat().st_mode & 0o777 == 0o700


def test_busy_policy_is_bounded_and_rolls_back(system):
    db, _, _, _ = system
    other = Database(db.path)
    try:
        with db.transaction() as session:
            insert(session, m.Profile, title="Committed holder")
            # Shorten only this test connection's wait; production default is tested elsewhere.
            with other.engine.connect() as connection:
                connection.connection.driver_connection.execute("PRAGMA busy_timeout=30")
                connection.info["write_transaction"] = True
                started = time.monotonic()
                with pytest.raises(OperationalError):
                    with connection.begin():
                        connection.execute(
                            m.Profile.__table__.insert().values(title="Must not persist")
                        )
                assert time.monotonic() - started < 2
                connection.info.pop("write_transaction", None)
        with db.transaction(write=False) as session:
            assert (
                session.scalar(select(m.Profile).where(m.Profile.title == "Must not persist"))
                is None
            )
    finally:
        other.close()


def test_current_pointers_and_run_profile_constraints(system):
    db, _, _, profiles = system
    a, b = profiles
    with pytest.raises(IntegrityError), db.transaction() as session:
        profile = session.get(m.Profile, a["store"].profile_id)
        profile.current_version_id = b["version"]
    with pytest.raises(IntegrityError), db.transaction() as session:
        run = session.get(m.Run, a["run"])
        run.preference_version_id = b["preferences"]
    assert a["store"].get_profile()["profile_version_id"] == a["version"]
    with pytest.raises(ValueError):
        from jobfinder.services.storage import Storage

        Storage(db).profile(None)


def test_modified_schema_rejected_without_repair(system):
    db, _, _, _ = system
    db.close()
    with sqlite3.connect(db.path) as connection:
        connection.execute("DROP TRIGGER immutable_job_versions_update")
    with pytest.raises(IncompatibleSchema):
        Database(db.path).initialize()
    with sqlite3.connect(db.path) as connection:
        assert connection.execute("SELECT count(*) FROM profiles").fetchone()[0] == 2
        assert (
            connection.execute(
                "SELECT count(*) FROM sqlite_master WHERE name='immutable_job_versions_update'"
            ).fetchone()[0]
            == 0
        )


def test_failed_capture_atomicity_and_wrong_source_version_constraint(system):
    db, _, source, profiles = system
    from test_storage import capture

    p = profiles[0]
    first = p["store"].capture(p["run"], capture(source))
    other = p["store"].capture(
        p["run"],
        capture(
            source, source_listing_id="different", original_url="https://example.invalid/job/2"
        ),
    )
    with db.transaction(write=False) as session:
        result = session.scalar(
            select(m.RunSourceResult).where(m.RunSourceResult.run_id == p["run"])
        )
    with pytest.raises(IntegrityError), db.transaction() as session:
        insert(
            session,
            m.RunObservation,
            source_id=source,
            run_source_result_id=result.id,
            job_source_record_id=first["record_id"],
            job_version_id=other["version_id"],
            observed_at=m.now(),
            outcome="unchanged",
        )
    assert len(p["store"].observations(p["run"])) == 2


def test_float32_overflow_and_failed_vector_constraints(system):
    db, storage, _, profiles = system
    p = profiles[0]
    fragment = storage.add_fragment(
        profile_id=p["store"].profile_id,
        evidence_version_id=p["evidence"],
        section_kind="description",
        text="Synthetic",
        start_offset=0,
        end_offset=9,
        chunker_version="v1",
    )
    model = storage.register_model(
        purpose="embedding",
        runtime="synthetic",
        name="fake",
        revision="v1",
        input_convention="v1",
        dimension=1,
    )
    with pytest.raises(ValueError):
        storage.store_embedding(fragment, model, VectorInput(values=[1e100]))
    with pytest.raises(IntegrityError), db.transaction() as session:
        insert(
            session,
            m.Embedding,
            fragment_id=fragment,
            model_spec_id=model,
            input_hash="synthetic",
            vector_blob=b"bad",
            dimension=1,
            normalization="none",
            status="ready",
        )
    with db.transaction() as session:
        insert(
            session,
            m.Embedding,
            fragment_id=fragment,
            model_spec_id=model,
            input_hash="failed-synthetic",
            vector_blob=None,
            dimension=1,
            normalization="none",
            status="failed",
            error_code="synthetic_failure",
        )
    with pytest.raises(ValueError):
        p["store"].start_index([fragment], configuration_version="v1", model_id=model)


def test_no_accidental_database_selected_by_environment(tmp_path, monkeypatch):
    from jobfinder.storage.database import default_path

    monkeypatch.delenv("JOBFINDER_DATABASE", raising=False)
    monkeypatch.setenv("XDG_DATA_HOME", str(tmp_path / "private"))
    assert default_path() == tmp_path / "private/jobfinder/jobfinder.sqlite3"
    explicit = tmp_path / "explicit.sqlite3"
    monkeypatch.setenv("JOBFINDER_DATABASE", str(explicit))
    assert default_path() == explicit
    assert not explicit.exists()  # Configuration lookup never initializes storage.


def test_schema_has_roadmap_storage_not_user_accounts(system):
    db, _, _, _ = system
    tables = set(m.Base.metadata.tables)
    assert {
        "schedules",
        "notification_events",
        "callback_receipts",
        "drafts",
        "draft_evidence",
        "run_checkpoints",
        "index_build_fragments",
    } <= tables
    assert "users" not in tables
    assert all("user_id" not in t.c for t in m.Base.metadata.tables.values())
    assert os.path.isfile(db.path)


def test_uninitialized_storage_and_insecure_empty_file_rejected(tmp_path):
    from jobfinder.services.storage import Storage
    from jobfinder.storage.database import StorageError

    path = tmp_path / "not-initialized.sqlite3"
    db = Database(path)
    with pytest.raises(StorageError):
        Storage(db).create_profile("Must not create a database implicitly")
    assert not path.exists()
    path.touch(mode=0o644)
    path.chmod(0o644)
    with pytest.raises(StorageError, match="permissions"):
        db.initialize()
    assert path.stat().st_size == 0
    assert path.stat().st_mode & 0o777 == 0o644
    db.close()


def test_snapshots_cannot_gain_children_after_publication(system):
    db, storage, _, profiles = system
    from jobfinder.schemas.contracts import Evidence

    p = profiles[0]
    extra = p["store"].add_evidence(Evidence(kind="skill", title="Synthetic new skill"))
    with pytest.raises(IntegrityError), db.transaction() as session:
        insert(
            session,
            m.ProfileVersionEvidence,
            profile_id=p["store"].profile_id,
            profile_version_id=p["version"],
            evidence_version_id=extra,
        )
    assert len(p["store"].get_profile()["evidence"]) == 1
    assert storage.profile(p["store"].profile_id).get_profile()["revision"] == 1


def test_noop_decision_receipt_prevents_later_key_reuse(system):
    _, _, source, profiles = system
    from test_storage import capture

    from jobfinder.storage.database import Conflict

    p = profiles[0]
    job = p["store"].capture(p["run"], capture(source))["job_id"]
    assert p["store"].decide(job, "new", expected_revision=0, idempotency_key="noop") is None
    p["store"].decide(job, "saved", expected_revision=0, idempotency_key="save")
    # Replayed no-op does not overwrite the newer decision.
    assert p["store"].decide(job, "new", expected_revision=0, idempotency_key="noop") is None
    assert p["store"].get_state(job)["status"] == "saved"
    with pytest.raises(Conflict):
        p["store"].decide(job, "dismissed", expected_revision=1, idempotency_key="noop")


def test_future_notification_and_manifest_relational_constraints(system):
    db, storage, source, profiles = system
    from test_storage import capture

    p = profiles[0]
    first = p["store"].capture(p["run"], capture(source))
    other = p["store"].capture(p["run"], capture(source, source_listing_id="other"))
    with pytest.raises(IntegrityError), db.transaction() as session:
        insert(
            session,
            m.NotificationEvent,
            profile_id=p["store"].profile_id,
            job_id=first["job_id"],
            job_version_id=other["version_id"],
            event_kind="synthetic",
            deduplication_key="bad-job",
            payload_json={},
            status="pending",
        )
    fragment = storage.add_fragment(
        profile_id=p["store"].profile_id,
        evidence_version_id=p["evidence"],
        section_kind="description",
        text="Synthetic",
        start_offset=0,
        end_offset=9,
        chunker_version="v1",
    )
    model = storage.register_model(
        purpose="embedding",
        runtime="synthetic",
        name="fake",
        revision="v1",
        input_convention="v1",
        dimension=1,
    )
    vector = storage.store_embedding(fragment, model, VectorInput(values=[1]))
    with pytest.raises(IntegrityError), db.transaction() as session:
        build = insert(
            session,
            m.IndexBuild,
            profile_id=profiles[1]["store"].profile_id,
            index_kind="embedding_manifest",
            configuration_version="synthetic",
            input_fingerprint="synthetic",
            status="building",
        )
        insert(
            session,
            m.IndexBuildFragment,
            build_id=build.id,
            fragment_id=fragment,
            embedding_id=vector,
        )


def test_observation_preserves_new_url_and_nested_source_fields(system):
    db, _, source, profiles = system
    from test_storage import capture

    p = profiles[0]
    data = {"synthetic": {"nested": ["original", {"salary_text": "123.45"}]}}
    first = p["store"].capture(p["run"], capture(source, raw_fields=data))
    changed_url = "https://example.invalid/new-path?utm_source=new-observation"
    observed = p["store"].capture(
        p["run"], capture(source, original_url=changed_url, raw_fields=data)
    )
    fallback = p["store"].capture(
        p["run"], capture(source, original_url=changed_url, source_listing_id=None, raw_fields=data)
    )
    assert first["version_id"] == observed["version_id"] == fallback["version_id"]
    with db.transaction(write=False) as session:
        assert session.get(m.JobVersion, first["version_id"]).raw_fields_json == data
        urls = list(session.scalars(select(m.RunObservation.original_url)))
        assert urls.count(changed_url) == 2


def test_failed_embedding_can_be_rebuilt_but_ready_vector_is_immutable(system):
    db, storage, _, profiles = system
    from jobfinder.services.storage import digest

    p = profiles[0]
    fragment_id = storage.add_fragment(
        profile_id=p["store"].profile_id,
        evidence_version_id=p["evidence"],
        section_kind="description",
        text="Synthetic",
        start_offset=0,
        end_offset=9,
        chunker_version="v1",
    )
    model_id = storage.register_model(
        purpose="embedding",
        runtime="synthetic",
        name="fake",
        revision="v1",
        input_convention="v1",
        dimension=1,
    )
    with db.transaction() as session:
        fragment = session.get(m.ContentFragment, fragment_id)
        failed = insert(
            session,
            m.Embedding,
            fragment_id=fragment_id,
            model_spec_id=model_id,
            input_hash=digest([fragment.content_hash, model_id, "v1", "none"]),
            dimension=1,
            normalization="none",
            status="failed",
            error_code="synthetic",
        )
        failed_id = failed.id
    assert storage.store_embedding(fragment_id, model_id, VectorInput(values=[1])) == failed_id
    with pytest.raises(IntegrityError), db.transaction() as session:
        session.get(m.Embedding, failed_id).vector_blob = b"xxxx"
    build = p["store"].start_index([fragment_id], configuration_version="v1", model_id=model_id)
    assert p["store"].finish_index(build) == "ready"
    with db.transaction(write=False) as session:
        assert session.get(m.IndexBuild, build).model_spec_id == model_id
