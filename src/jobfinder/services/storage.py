"""Short, atomic operations. No browsing, inference, or external I/O in transactions."""

import hashlib
import json
import struct
from datetime import UTC
from urllib.parse import parse_qsl, urlencode, urlsplit, urlunsplit

from sqlalchemy import func, or_, select

from jobfinder.schemas.contracts import (
    Budgets,
    Capture,
    EvaluationOutput,
    Evidence,
    JobData,
    Preferences,
    ProfileContent,
    VectorInput,
)
from jobfinder.storage import models as m
from jobfinder.storage.database import Conflict, StorageError


def digest(value):
    return hashlib.sha256(
        json.dumps(
            value, sort_keys=True, separators=(",", ":"), ensure_ascii=False, allow_nan=False
        ).encode()
    ).hexdigest()


def payload(model):
    return model.model_dump(mode="json")


def utc(value):
    if value.utcoffset() is None:
        raise ValueError("Timezone required")
    return value.astimezone(UTC).isoformat(timespec="microseconds")


def normalized_url(value):
    parts = urlsplit(str(value))
    if (
        parts.scheme not in {"http", "https"}
        or not parts.hostname
        or parts.username
        or parts.password
    ):
        raise ValueError("Expected an HTTP URL without credentials")
    # Only known tracking parameters. Preserve path, scheme, query ordering and unknown parameters.
    query = [
        (k, v)
        for k, v in parse_qsl(parts.query, keep_blank_values=True)
        if not k.lower().startswith("utm_") and k.lower() not in {"gclid", "fbclid"}
    ]
    return urlunsplit(
        (parts.scheme.lower(), parts.netloc.lower(), parts.path, urlencode(query), "")
    )


def require(session, cls, record_id):
    row = session.get(cls, record_id)
    if row is None:
        raise StorageError(f"Missing {cls.__tablename__} resource")
    return row


def insert(session, cls, **values):
    row = cls(**values)
    session.add(row)
    session.flush()
    return row


def next_revision(session, cls, parent_column, parent_id, number="version_number"):
    return (
        session.scalar(
            select(func.max(getattr(cls, number))).where(getattr(cls, parent_column) == parent_id)
        )
        or 0
    ) + 1


class Storage:
    def __init__(self, database):
        self.db = database

    def create_profile(self, title):
        if not title.strip():
            raise ValueError("Profile title required")
        with self.db.transaction() as session:
            profile = insert(session, m.Profile, title=title)
            insert(session, m.PreferenceSet, profile_id=profile.id)
            return profile.id

    def profile(self, profile_id):
        if not profile_id:
            raise ValueError("Explicit profile context required")
        return ProfileStorage(self.db, profile_id)

    def register_source(self, code, name, adapter_version="synthetic-v1", access_method="manual"):
        with self.db.transaction() as session:
            return insert(
                session,
                m.Source,
                code=code,
                name=name,
                adapter_version=adapter_version,
                supported_access_method=access_method,
            ).id

    def register_model(
        self,
        *,
        purpose,
        runtime,
        name,
        revision,
        input_convention,
        dimension=None,
        artifact_digest=None,
        distance_metric=None,
        license_reference=None,
    ):
        if not all((purpose, runtime, name, revision, input_convention)):
            raise ValueError("Immutable model/configuration identity required")
        if purpose == "embedding" and (dimension is None or dimension <= 0):
            raise ValueError("Embedding dimension required")
        with self.db.transaction() as session:
            return insert(
                session,
                m.ModelSpec,
                purpose=purpose,
                runtime=runtime,
                model_name=name,
                immutable_revision=revision,
                input_convention_version=input_convention,
                dimension=dimension,
                artifact_digest=artifact_digest,
                distance_metric=distance_metric,
                license_reference=license_reference,
            ).id

    def _extraction(self, session, version_id, data, extractor):
        data = JobData.model_validate(payload(data))
        canonical = payload(data)
        existing = session.scalar(
            select(m.JobExtractionRevision).where(
                m.JobExtractionRevision.job_version_id == version_id,
                m.JobExtractionRevision.extractor_version == extractor,
                m.JobExtractionRevision.content_hash == digest(canonical),
            )
        )
        if existing:
            return existing
        values = {
            key: getattr(data, key).value
            for key in (
                "title",
                "employer_name",
                "location_raw",
                "location_normalized",
                "country",
                "modality",
                "contract_type",
                "working_time",
            )
        }
        salary = data.salary.value
        if salary:
            values.update(
                salary_minimum=str(salary.minimum) if salary.minimum is not None else None,
                salary_maximum=str(salary.maximum) if salary.maximum is not None else None,
                currency=salary.currency,
                pay_period=salary.period,
                pay_basis=salary.basis,
            )
        values["application_deadline"] = (
            data.application_deadline.value.value if data.application_deadline.value else None
        )
        extraction = insert(
            session,
            m.JobExtractionRevision,
            job_version_id=version_id,
            revision_number=next_revision(
                session, m.JobExtractionRevision, "job_version_id", version_id, "revision_number"
            ),
            extractor_version=extractor,
            canonical_json=canonical,
            content_hash=digest(canonical),
            **values,
        )
        insert(
            session,
            m.CorrectionSet,
            extraction_id=extraction.id,
            revision_number=0,
            content_hash=digest(canonical),
        )
        return extraction

    def reextract(self, version_id, data: JobData, extractor_version):
        with self.db.transaction() as session:
            require(session, m.JobVersion, version_id)
            return self._extraction(session, version_id, data, extractor_version).id

    def effective_data(self, correction_set_id):
        with self.db.transaction(write=False) as session:
            return self._effective(session, correction_set_id)

    def _effective(self, session, correction_set_id):
        correction_set = require(session, m.CorrectionSet, correction_set_id)
        extraction = require(session, m.JobExtractionRevision, correction_set.extraction_id)
        data = json.loads(json.dumps(extraction.canonical_json))
        for correction in session.scalars(
            select(m.Correction).where(m.Correction.correction_set_id == correction_set_id)
        ):
            data[correction.field_path.removeprefix("/")] = correction.corrected_value_json
        return JobData.model_validate(data)

    def correct(self, extraction_id, changes, *, expected_revision, reason):
        """Replace whole typed top-level facts; cumulative immutable overlays, JSON null is explicit."""
        if (
            not changes
            or not reason.strip()
            or any(
                key not in JobData.model_fields or key in {"schema_version", "extensions"}
                for key in changes
            )
        ):
            raise ValueError("Provide supported fact names and a reason")
        with self.db.transaction() as session:
            extraction = require(session, m.JobExtractionRevision, extraction_id)
            previous = session.scalar(
                select(m.CorrectionSet)
                .where(m.CorrectionSet.extraction_id == extraction_id)
                .order_by(m.CorrectionSet.revision_number.desc())
            )
            if previous.revision_number != expected_revision:
                raise Conflict("Correction revision changed")
            effective = payload(self._effective(session, previous.id))
            effective.update(changes)
            validated = payload(JobData.model_validate(effective))
            differences = {
                key: value
                for key, value in validated.items()
                if value != extraction.canonical_json[key]
            }
            result = insert(
                session,
                m.CorrectionSet,
                extraction_id=extraction_id,
                revision_number=expected_revision + 1,
                parent_set_id=previous.id,
                content_hash=digest(validated),
                correction_count=len(differences),
            )
            prior = {
                c.field_path: c
                for c in session.scalars(
                    select(m.Correction).where(m.Correction.correction_set_id == previous.id)
                )
            }
            for key, value in validated.items():
                if value != extraction.canonical_json[key]:
                    path = "/" + key
                    insert(
                        session,
                        m.Correction,
                        correction_set_id=result.id,
                        field_path=path,
                        original_value_json=extraction.canonical_json[key],
                        corrected_value_json=value,
                        reason=reason if key in changes else prior[path].reason,
                        evidence_json=value.get("excerpts", []) if isinstance(value, dict) else [],
                    )
            return result.id

    def add_fragment(
        self,
        *,
        section_kind,
        text,
        start_offset,
        end_offset,
        chunker_version,
        ordinal=0,
        correction_set_id=None,
        evidence_version_id=None,
        profile_id=None,
    ):
        if not chunker_version or bool(correction_set_id) == bool(evidence_version_id):
            raise ValueError("Exactly one immutable fragment parent required")
        with self.db.transaction() as session:
            if evidence_version_id:
                evidence = require(session, m.EvidenceVersion, evidence_version_id)
                if (
                    not profile_id
                    or evidence.profile_id != profile_id
                    or section_kind not in Evidence.model_fields
                ):
                    raise ValueError("Invalid profile evidence source")
                source_value = evidence.payload_json[section_kind]
                if not isinstance(source_value, str):
                    raise ValueError("Choose a textual evidence field")
            elif section_kind == "original_description":
                correction = require(session, m.CorrectionSet, correction_set_id)
                extraction = require(session, m.JobExtractionRevision, correction.extraction_id)
                source_value = require(
                    session, m.JobVersion, extraction.job_version_id
                ).original_description
            else:
                data = self._effective(session, correction_set_id)
                if section_kind not in JobData.model_fields or not hasattr(
                    getattr(data, section_kind), "value"
                ):
                    raise ValueError("Choose a textual canonical fact")
                source_value = getattr(data, section_kind).value
            if (
                not isinstance(source_value, str)
                or not (0 <= start_offset < end_offset <= len(source_value))
                or source_value[start_offset:end_offset] != text
            ):
                raise ValueError("Fragment offsets do not map to source text")
            return insert(
                session,
                m.ContentFragment,
                profile_id=profile_id,
                evidence_version_id=evidence_version_id,
                correction_set_id=correction_set_id,
                section_kind=section_kind,
                ordinal=ordinal,
                text=text,
                start_offset=start_offset,
                end_offset=end_offset,
                content_hash=digest(text),
                chunker_version=chunker_version,
            ).id

    def store_embedding(self, fragment_id, model_id, vector: VectorInput):
        vector = VectorInput.model_validate(payload(vector))
        try:
            encoded = struct.pack("<" + "f" * len(vector.values), *vector.values)
        except (OverflowError, struct.error) as error:
            raise ValueError("Vector cannot be encoded as float32") from error
        with self.db.transaction() as session:
            fragment = require(session, m.ContentFragment, fragment_id)
            model = require(session, m.ModelSpec, model_id)
            if model.purpose != "embedding" or model.dimension != len(vector.values):
                raise ValueError("Incompatible embedding model/dimension")
            input_hash = digest(
                [
                    fragment.content_hash,
                    model.id,
                    model.input_convention_version,
                    vector.normalization,
                ]
            )
            existing = session.scalar(
                select(m.Embedding).where(
                    m.Embedding.fragment_id == fragment_id,
                    m.Embedding.model_spec_id == model_id,
                    m.Embedding.input_hash == input_hash,
                )
            )
            if existing:
                if existing.status == "failed":
                    existing.vector_blob = encoded
                    existing.status = "ready"
                    existing.error_code = None
                    return existing.id
                if existing.vector_blob != encoded:
                    raise Conflict("Different vector for the same immutable input")
                return existing.id
            return insert(
                session,
                m.Embedding,
                fragment_id=fragment_id,
                model_spec_id=model_id,
                input_hash=input_hash,
                vector_blob=encoded,
                dimension=model.dimension,
                normalization=vector.normalization,
                status="ready",
            ).id


class ProfileStorage(Storage):
    def __init__(self, database, profile_id):
        super().__init__(database)
        self.profile_id = profile_id

    def _profile(self, session):
        return require(session, m.Profile, self.profile_id)

    def _owned(self, session, cls, record_id):
        self._profile(session)
        result = session.scalar(
            select(cls).where(cls.id == record_id, cls.profile_id == self.profile_id)
        )
        if result is None:
            raise StorageError("Resource does not belong to selected profile")
        return result

    def add_evidence(self, evidence: Evidence, *, evidence_id=None, supporting_versions=()):
        evidence = Evidence.model_validate(payload(evidence))
        with self.db.transaction() as session:
            self._profile(session)
            item = (
                self._owned(session, m.ProfileEvidence, evidence_id)
                if evidence_id
                else insert(
                    session, m.ProfileEvidence, profile_id=self.profile_id, kind=evidence.kind
                )
            )
            if item.kind != evidence.kind:
                raise ValueError("Evidence kind cannot change")
            for version_id in supporting_versions:
                self._owned(session, m.EvidenceVersion, version_id)
            version = insert(
                session,
                m.EvidenceVersion,
                profile_id=self.profile_id,
                evidence_id=item.id,
                version_number=next_revision(session, m.EvidenceVersion, "evidence_id", item.id),
                payload_json=payload(evidence),
                content_hash=digest([payload(evidence), sorted(supporting_versions)]),
                support_count=len(supporting_versions),
            )
            for version_id in supporting_versions:
                insert(
                    session,
                    m.EvidenceSupport,
                    profile_id=self.profile_id,
                    evidence_version_id=version.id,
                    supporting_version_id=version_id,
                )
            item.current_version_id = version.id
            return version.id

    def revise(
        self,
        content: ProfileContent,
        preferences: Preferences,
        evidence_versions,
        *,
        expected_revision,
    ):
        content = ProfileContent.model_validate(payload(content))
        preferences = Preferences.model_validate(payload(preferences))
        if len(set(evidence_versions)) != len(evidence_versions):
            raise ValueError("Duplicate evidence membership")
        with self.db.transaction() as session:
            profile = self._profile(session)
            if profile.revision != expected_revision:
                raise Conflict("Profile revision changed")
            items = [self._owned(session, m.EvidenceVersion, v) for v in evidence_versions]
            if len({v.evidence_id for v in items}) != len(items):
                raise ValueError("Only one version of an evidence item per snapshot")
            membership = set(evidence_versions)
            for support in session.scalars(
                select(m.EvidenceSupport).where(
                    m.EvidenceSupport.evidence_version_id.in_(evidence_versions)
                )
            ):
                if support.supporting_version_id not in membership:
                    raise ValueError("Supporting evidence must be part of this snapshot")
            version = insert(
                session,
                m.ProfileVersion,
                profile_id=self.profile_id,
                version_number=expected_revision + 1,
                content_json=payload(content),
                content_hash=digest([payload(content), sorted(evidence_versions)]),
                evidence_count=len(evidence_versions),
            )
            for evidence_version in evidence_versions:
                insert(
                    session,
                    m.ProfileVersionEvidence,
                    profile_id=self.profile_id,
                    profile_version_id=version.id,
                    evidence_version_id=evidence_version,
                )
            preference_set = session.scalar(
                select(m.PreferenceSet).where(m.PreferenceSet.profile_id == self.profile_id)
            )
            pref = insert(
                session,
                m.PreferenceVersion,
                profile_id=self.profile_id,
                preference_set_id=preference_set.id,
                version_number=expected_revision + 1,
                criteria_json=payload(preferences),
                content_hash=digest(payload(preferences)),
            )
            profile.current_version_id, profile.current_preference_id = version.id, pref.id
            profile.revision += 1
            profile.updated_at = m.now()
            return version.id, pref.id

    def create_search(self, name, source_ids, *, criteria=None, budgets=None):
        budgets = Budgets.model_validate(payload(budgets or Budgets()))
        with self.db.transaction() as session:
            self._profile(session)
            search = insert(
                session,
                m.SearchConfiguration,
                profile_id=self.profile_id,
                name=name,
                criteria_json=criteria or {},
                budgets_json=payload(budgets),
            )
            for source_id in source_ids:
                require(session, m.Source, source_id)
                insert(session, m.SearchSource, search_id=search.id, source_id=source_id)
            return search.id

    def start_run(self, search_id, idempotency_key):
        if not idempotency_key:
            raise ValueError("Idempotency key required")
        with self.db.transaction() as session:
            search = self._owned(session, m.SearchConfiguration, search_id)
            profile = self._profile(session)
            existing = session.scalar(
                select(m.Run).where(
                    m.Run.profile_id == self.profile_id, m.Run.idempotency_key == idempotency_key
                )
            )
            if existing:
                if existing.search_id != search_id:
                    raise Conflict("Idempotency key already used for a different search")
                return existing.id
            if (
                not search.enabled
                or not profile.current_version_id
                or not profile.current_preference_id
            ):
                raise ValueError("An enabled search and versioned profile/preferences are required")
            bindings = list(
                session.scalars(select(m.SearchSource).where(m.SearchSource.search_id == search_id))
            )
            if not bindings:
                raise ValueError("Search has no configured sources")
            snapshot = {
                "name": search.name,
                "revision": search.revision,
                "criteria": search.criteria_json,
                "budgets": search.budgets_json,
                "sources": [
                    {
                        "source_id": b.source_id,
                        "connection_id": b.connection_id,
                        "settings": b.settings_json,
                    }
                    for b in bindings
                ],
            }
            run = insert(
                session,
                m.Run,
                profile_id=self.profile_id,
                search_id=search_id,
                profile_version_id=profile.current_version_id,
                preference_version_id=profile.current_preference_id,
                origin="manual",
                configuration_snapshot_json=snapshot,
                idempotency_key=idempotency_key,
            )
            for binding in bindings:
                insert(
                    session,
                    m.RunSourceResult,
                    run_id=run.id,
                    source_id=binding.source_id,
                    connection_id=binding.connection_id,
                )
            return run.id

    def capture(self, run_id, capture: Capture):
        capture = Capture.model_validate(payload(capture))
        url = normalized_url(capture.original_url)
        timestamp = utc(capture.captured_at)
        with self.db.transaction() as session:
            self._owned(session, m.Run, run_id)
            result = session.scalar(
                select(m.RunSourceResult).where(
                    m.RunSourceResult.run_id == run_id,
                    m.RunSourceResult.source_id == capture.source_id,
                )
            )
            if result is None:
                raise ValueError("Capture source is not part of this run")
            by_id = (
                session.scalar(
                    select(m.JobSourceRecord).where(
                        m.JobSourceRecord.source_id == capture.source_id,
                        m.JobSourceRecord.source_listing_id == capture.source_listing_id,
                    )
                )
                if capture.source_listing_id
                else None
            )
            by_url = list(
                session.scalars(
                    select(m.JobSourceRecord).where(
                        m.JobSourceRecord.source_id == capture.source_id,
                        or_(
                            m.JobSourceRecord.normalized_url == url,
                            m.JobSourceRecord.id.in_(
                                select(m.RunObservation.job_source_record_id).where(
                                    m.RunObservation.source_id == capture.source_id,
                                    m.RunObservation.normalized_url == url,
                                )
                            ),
                        ),
                    )
                )
            )
            record = by_id
            if not record:
                candidates = [
                    r
                    for r in by_url
                    if not capture.source_listing_id or r.source_listing_id is None
                ]
                if len(candidates) > 1:
                    raise Conflict("Ambiguous URL identity; explicit review required")
                record = candidates[0] if candidates else None
            if by_id and any(r.id != by_id.id and r.source_listing_id is None for r in by_url):
                raise Conflict("Source ID and fallback URL point to different records")
            if record and capture.source_listing_id and record.source_listing_id is None:
                record.source_listing_id = capture.source_listing_id
            if not record:
                job = insert(session, m.Job, first_seen_at=timestamp, last_seen_at=timestamp)
                record = insert(
                    session,
                    m.JobSourceRecord,
                    job_id=job.id,
                    source_id=capture.source_id,
                    source_listing_id=capture.source_listing_id,
                    original_url=str(capture.original_url),
                    normalized_url=url,
                    first_seen_at=timestamp,
                    last_seen_at=timestamp,
                )
            job = require(session, m.Job, record.job_id)
            raw = capture.model_dump(
                mode="json",
                include={
                    "original_description",
                    "raw_fields",
                    "source_published_at",
                    "source_updated_at",
                    "language",
                    "completeness",
                },
            )
            for key in ("source_published_at", "source_updated_at"):
                value = getattr(capture, key)
                raw[key] = utc(value) if value is not None else None
            fingerprint = digest(raw)
            current = (
                session.get(m.JobVersion, record.current_version_id)
                if record.current_version_id
                else None
            )
            outcome = "unchanged"
            if current is None or current.source_fingerprint != fingerprint:
                outcome = "new" if current is None else "changed"
                current = insert(
                    session,
                    m.JobVersion,
                    job_source_record_id=record.id,
                    version_number=next_revision(
                        session, m.JobVersion, "job_source_record_id", record.id
                    ),
                    source_fingerprint=fingerprint,
                    original_description=capture.original_description,
                    raw_fields_json=capture.raw_fields,
                    capture_at=timestamp,
                    source_published_at=utc(capture.source_published_at)
                    if capture.source_published_at
                    else None,
                    source_updated_at=utc(capture.source_updated_at)
                    if capture.source_updated_at
                    else None,
                    language=capture.language,
                    completeness=capture.completeness,
                )
                record.current_version_id = current.id
            extraction = self._extraction(
                session, current.id, capture.canonical, capture.extraction_revision
            )
            record.last_seen_at = max(record.last_seen_at, timestamp)
            job.last_seen_at = max(job.last_seen_at, timestamp)
            record.first_seen_at = min(record.first_seen_at, timestamp)
            job.first_seen_at = min(job.first_seen_at, timestamp)
            insert(
                session,
                m.RunObservation,
                source_id=capture.source_id,
                run_source_result_id=result.id,
                job_source_record_id=record.id,
                job_version_id=current.id,
                observed_at=timestamp,
                outcome=outcome,
                original_url=str(capture.original_url),
                normalized_url=url,
            )
            correction = session.scalar(
                select(m.CorrectionSet)
                .where(m.CorrectionSet.extraction_id == extraction.id)
                .order_by(m.CorrectionSet.revision_number.desc())
            )
            return {
                "job_id": job.id,
                "record_id": record.id,
                "version_id": current.id,
                "extraction_id": extraction.id,
                "correction_set_id": correction.id,
                "outcome": outcome,
            }

    def failed_capture(self, run_id, source_id, *, error_code, record_id=None):
        if not error_code or not error_code.replace("_", "").isalnum():
            raise ValueError("Use a sanitized diagnostic code, not exception text")
        with self.db.transaction() as session:
            self._owned(session, m.Run, run_id)
            result = session.scalar(
                select(m.RunSourceResult).where(
                    m.RunSourceResult.run_id == run_id, m.RunSourceResult.source_id == source_id
                )
            )
            if result is None:
                raise ValueError("Source is not part of this run")
            return insert(
                session,
                m.RunObservation,
                source_id=source_id,
                run_source_result_id=result.id,
                job_source_record_id=record_id,
                observed_at=m.now(),
                outcome="failed",
                diagnostics_json=[{"code": error_code}],
            ).id

    def decide(
        self, job_id, status, *, expected_revision, idempotency_key, reason=None, channel="local"
    ):
        if (
            status not in {"new", "saved", "dismissed", "applied", "following"}
            or not idempotency_key
        ):
            raise ValueError("Invalid state or missing idempotency key")
        with self.db.transaction() as session:
            self._profile(session)
            require(session, m.Job, job_id)
            request_hash = digest([job_id, status, reason, channel, expected_revision])
            receipt = session.scalar(
                select(m.DecisionReceipt).where(
                    m.DecisionReceipt.profile_id == self.profile_id,
                    m.DecisionReceipt.idempotency_key == idempotency_key,
                )
            )
            if receipt:
                if receipt.request_hash != request_hash:
                    raise Conflict("Idempotency key reused for a different action")
                return receipt.event_id
            state = session.get(m.ProfileJobState, (self.profile_id, job_id))
            if state is None:
                state = insert(
                    session, m.ProfileJobState, profile_id=self.profile_id, job_id=job_id
                )
            if state.revision != expected_revision:
                raise Conflict("Job state changed; refresh before acting")
            if state.status == status and state.reason == reason:
                insert(
                    session,
                    m.DecisionReceipt,
                    profile_id=self.profile_id,
                    idempotency_key=idempotency_key,
                    request_hash=request_hash,
                    event_id=None,
                    state_revision=state.revision,
                )
                return None
            event = insert(
                session,
                m.JobDecisionEvent,
                profile_id=self.profile_id,
                job_id=job_id,
                previous_state=state.status,
                new_state=status,
                reason=reason,
                channel=channel,
                idempotency_key=idempotency_key,
                state_revision=state.revision + 1,
            )
            state.status, state.reason = status, reason
            state.revision += 1
            state.changed_at = event.acted_at
            insert(
                session,
                m.DecisionReceipt,
                profile_id=self.profile_id,
                idempotency_key=idempotency_key,
                request_hash=request_hash,
                event_id=event.id,
                state_revision=state.revision,
            )
            return event.id

    def get_state(self, job_id):
        with self.db.transaction(write=False) as session:
            self._profile(session)
            require(session, m.Job, job_id)
            state = session.get(m.ProfileJobState, (self.profile_id, job_id))
            return (
                {"status": state.status, "revision": state.revision, "reason": state.reason}
                if state
                else {"status": "new", "revision": 0, "reason": None}
            )

    def get_profile(self):
        with self.db.transaction(write=False) as session:
            profile = self._profile(session)
            content = (
                require(session, m.ProfileVersion, profile.current_version_id)
                if profile.current_version_id
                else None
            )
            preferences = (
                require(session, m.PreferenceVersion, profile.current_preference_id)
                if profile.current_preference_id
                else None
            )
            evidence_ids = (
                list(
                    session.scalars(
                        select(m.ProfileVersionEvidence.evidence_version_id).where(
                            m.ProfileVersionEvidence.profile_version_id
                            == profile.current_version_id
                        )
                    )
                )
                if content
                else []
            )
            return {
                "id": profile.id,
                "title": profile.title,
                "revision": profile.revision,
                "profile_version_id": profile.current_version_id,
                "preference_version_id": profile.current_preference_id,
                "content": ProfileContent.model_validate(content.content_json) if content else None,
                "preferences": Preferences.model_validate(preferences.criteria_json)
                if preferences
                else None,
                "evidence": [
                    {
                        "version_id": evidence_id,
                        "payload": Evidence.model_validate(
                            require(session, m.EvidenceVersion, evidence_id).payload_json
                        ),
                    }
                    for evidence_id in evidence_ids
                ],
            }

    def observations(self, run_id):
        with self.db.transaction(write=False) as session:
            self._owned(session, m.Run, run_id)
            rows = session.scalars(
                select(m.RunObservation)
                .join(
                    m.RunSourceResult, m.RunObservation.run_source_result_id == m.RunSourceResult.id
                )
                .where(m.RunSourceResult.run_id == run_id)
                .order_by(m.RunObservation.observed_at, m.RunObservation.id)
            )
            return [
                {
                    "id": row.id,
                    "source_id": row.source_id,
                    "record_id": row.job_source_record_id,
                    "version_id": row.job_version_id,
                    "outcome": row.outcome,
                    "observed_at": row.observed_at,
                    "diagnostics": row.diagnostics_json,
                }
                for row in rows
            ]

    def get_evaluation(self, evaluation_id):
        with self.db.transaction(write=False) as session:
            row = self._owned(session, m.Evaluation, evaluation_id)
            return {
                column.name: getattr(row, column.name) for column in m.Evaluation.__table__.columns
            }

    def finish_source(self, run_id, source_id, *, status, coverage, error_codes=()):
        if status not in {"completed", "partial", "failed", "cancelled", "interrupted"}:
            raise ValueError("Terminal source status required")
        if not isinstance(coverage, dict) or type(coverage.get("access_succeeded")) is not bool:
            raise ValueError("Coverage must explicitly state access_succeeded")
        if status == "completed" and not coverage["access_succeeded"]:
            raise ValueError("No source access is not successful empty coverage")
        with self.db.transaction() as session:
            self._owned(session, m.Run, run_id)
            result = session.scalar(
                select(m.RunSourceResult).where(
                    m.RunSourceResult.run_id == run_id, m.RunSourceResult.source_id == source_id
                )
            )
            if result is None:
                raise ValueError("Source is not part of this run")
            outcomes = dict(
                session.execute(
                    select(m.RunObservation.outcome, func.count())
                    .where(m.RunObservation.run_source_result_id == result.id)
                    .group_by(m.RunObservation.outcome)
                ).all()
            )
            if status == "completed" and outcomes.get("failed", 0):
                raise ValueError("Failed captures require partial or failed source status")
            result.status, result.finished_at = status, m.now()
            result.coverage_json, result.counts_json = coverage, outcomes
            result.diagnostics_json = [{"code": code} for code in error_codes]

    def finish_run(self, run_id):
        with self.db.transaction() as session:
            run = self._owned(session, m.Run, run_id)
            results = list(
                session.scalars(select(m.RunSourceResult).where(m.RunSourceResult.run_id == run_id))
            )
            statuses = {r.status for r in results}
            if statuses & {"queued", "running"}:
                raise Conflict("Source work is not terminal")
            run.status = (
                "completed"
                if statuses == {"completed"}
                else "partial"
                if statuses & {"completed", "partial"}
                else "failed"
            )
            run.finished_at = m.now()
            totals = {}
            for result in results:
                for key, value in result.counts_json.items():
                    totals[key] = totals.get(key, 0) + value
            run.counts_json = totals
            return run.status

    def record_evaluation(
        self,
        *,
        correction_set_id,
        profile_version_id,
        preference_version_id,
        policy_version,
        prompt_version,
        model_spec_id,
        retrieval_config_version,
        output: EvaluationOutput,
    ):
        output = EvaluationOutput.model_validate(payload(output))
        if not all((policy_version, prompt_version, retrieval_config_version)):
            raise ValueError("All evaluation configuration revisions required")
        with self.db.transaction() as session:
            self._owned(session, m.ProfileVersion, profile_version_id)
            preferences = self._owned(session, m.PreferenceVersion, preference_version_id)
            require(session, m.ModelSpec, model_spec_id)
            data = self._effective(session, correction_set_id)
            criteria = {
                c.criterion_id: c
                for c in Preferences.model_validate(preferences.criteria_json).criteria
            }
            membership = set(
                session.scalars(
                    select(m.ProfileVersionEvidence.evidence_version_id).where(
                        m.ProfileVersionEvidence.profile_version_id == profile_version_id
                    )
                )
            )
            requirements = {r.reference for r in data.requirements.value or []}
            for finding in output.criteria:
                if finding.criterion_id not in criteria:
                    raise ValueError("Unknown preference criterion")
            if len({c.criterion_id for c in output.criteria}) != len(output.criteria):
                raise ValueError("Duplicate criterion result")
            for finding in output.evidence:
                if finding.requirement_reference not in requirements:
                    raise ValueError("Unknown job requirement reference")
                if finding.evidence_version_id and finding.evidence_version_id not in membership:
                    raise ValueError("Evidence was not part of the evaluated profile snapshot")
                if finding.fragment_id:
                    fragment = require(session, m.ContentFragment, finding.fragment_id)
                    if (
                        not finding.evidence_version_id
                        or fragment.evidence_version_id != finding.evidence_version_id
                    ):
                        raise ValueError("Fragment does not match evaluated evidence")
            identity = {
                "profile_id": self.profile_id,
                "correction_set_id": correction_set_id,
                "profile_version_id": profile_version_id,
                "preference_version_id": preference_version_id,
                "policy_version": policy_version,
                "prompt_version": prompt_version,
                "model_spec_id": model_spec_id,
                "retrieval_config_version": retrieval_config_version,
            }
            fingerprint = digest(identity)
            existing = session.scalar(
                select(m.Evaluation).where(
                    m.Evaluation.profile_id == self.profile_id,
                    m.Evaluation.input_fingerprint == fingerprint,
                )
            )
            if existing:
                raise Conflict(
                    "This exact evaluation input is already stored; use a new configuration revision"
                )
            evaluation = insert(
                session,
                m.Evaluation,
                **identity,
                input_fingerprint=fingerprint,
                status=output.status,
                summary_json=output.factual_summary,
                assessment_json=output.assessment,
                recommendation=output.recommendation,
                review_priority=output.review_priority,
                errors_json=output.error_codes,
                criterion_count=len(output.criteria),
                evidence_count=len(output.evidence),
            )
            for finding in output.criteria:
                insert(
                    session,
                    m.CriterionResult,
                    evaluation_id=evaluation.id,
                    criterion_id=finding.criterion_id,
                    classification=criteria[finding.criterion_id].classification,
                    result=finding.result,
                    facts_json=finding.compared_facts,
                    evidence_json=finding.excerpts,
                    reason=finding.reason,
                )
            for finding in output.evidence:
                insert(
                    session,
                    m.EvaluationEvidence,
                    profile_id=self.profile_id,
                    profile_version_id=profile_version_id,
                    evaluation_id=evaluation.id,
                    **finding.model_dump(),
                )
            return evaluation.id

    def disagree(self, evaluation_id, reason):
        if not reason.strip():
            raise ValueError("Reason required")
        with self.db.transaction() as session:
            self._owned(session, m.Evaluation, evaluation_id)
            return insert(
                session,
                m.EvaluationDisagreement,
                profile_id=self.profile_id,
                evaluation_id=evaluation_id,
                reason=reason,
            ).id

    def _index_fingerprint(self, session):
        profile = self._profile(session)
        sources = []
        for record in session.scalars(select(m.JobSourceRecord).order_by(m.JobSourceRecord.id)):
            extraction = session.scalar(
                select(m.JobExtractionRevision)
                .where(m.JobExtractionRevision.job_version_id == record.current_version_id)
                .order_by(m.JobExtractionRevision.revision_number.desc())
            )
            if extraction:
                correction = session.scalar(
                    select(m.CorrectionSet)
                    .where(m.CorrectionSet.extraction_id == extraction.id)
                    .order_by(m.CorrectionSet.revision_number.desc())
                )
                sources.append((record.id, record.current_version_id, extraction.id, correction.id))
        return digest([profile.current_version_id, profile.current_preference_id, sources])

    def _current_fragment(self, session, fragment):
        profile = self._profile(session)
        if fragment.evidence_version_id:
            return (
                fragment.profile_id == self.profile_id
                and session.get(
                    m.ProfileVersionEvidence,
                    (profile.current_version_id, fragment.evidence_version_id),
                )
                is not None
            )
        correction = require(session, m.CorrectionSet, fragment.correction_set_id)
        extraction = require(session, m.JobExtractionRevision, correction.extraction_id)
        version = require(session, m.JobVersion, extraction.job_version_id)
        record = require(session, m.JobSourceRecord, version.job_source_record_id)
        return (
            record.current_version_id == version.id
            and extraction.revision_number
            == session.scalar(
                select(func.max(m.JobExtractionRevision.revision_number)).where(
                    m.JobExtractionRevision.job_version_id == version.id
                )
            )
            and correction.revision_number
            == session.scalar(
                select(func.max(m.CorrectionSet.revision_number)).where(
                    m.CorrectionSet.extraction_id == extraction.id
                )
            )
        )

    def start_index(self, fragment_ids, *, configuration_version, model_id):
        if (
            not fragment_ids
            or not configuration_version
            or len(set(fragment_ids)) != len(fragment_ids)
        ):
            raise ValueError("Unique fragments and configuration version required")
        with self.db.transaction() as session:
            self._profile(session)
            require(session, m.ModelSpec, model_id)
            artifacts = []
            for fragment_id in fragment_ids:
                fragment = require(session, m.ContentFragment, fragment_id)
                if not self._current_fragment(session, fragment):
                    raise ValueError("Fragment is historical or belongs to another profile")
                embeddings = list(
                    session.scalars(
                        select(m.Embedding).where(
                            m.Embedding.fragment_id == fragment_id,
                            m.Embedding.model_spec_id == model_id,
                            m.Embedding.status == "ready",
                        )
                    )
                )
                if len(embeddings) != 1:
                    raise ValueError("A compatible ready embedding is required")
                artifacts.append((fragment_id, embeddings[0].id))
            build = insert(
                session,
                m.IndexBuild,
                profile_id=self.profile_id,
                index_kind="embedding_manifest",
                model_spec_id=model_id,
                configuration_version=configuration_version,
                input_fingerprint=self._index_fingerprint(session),
                status="building",
                counts_json={"fragments": len(artifacts)},
            )
            for fragment_id, embedding_id in artifacts:
                insert(
                    session,
                    m.IndexBuildFragment,
                    build_id=build.id,
                    fragment_id=fragment_id,
                    embedding_id=embedding_id,
                )
            return build.id

    def finish_index(self, build_id):
        with self.db.transaction() as session:
            build = self._owned(session, m.IndexBuild, build_id)
            if build.status != "building":
                raise Conflict("Index is no longer building")
            build.status = (
                "ready" if build.input_fingerprint == self._index_fingerprint(session) else "stale"
            )
            build.finished_at = m.now()
            return build.status

    def ready_embedding_ids(self, build_id):
        """Storage manifest inspection only, not a semantic search implementation."""
        with self.db.transaction(write=False) as session:
            build = self._owned(session, m.IndexBuild, build_id)
            if build.status != "ready" or build.input_fingerprint != self._index_fingerprint(
                session
            ):
                return []
            return list(
                session.scalars(
                    select(m.IndexBuildFragment.embedding_id).where(
                        m.IndexBuildFragment.build_id == build_id
                    )
                )
            )
