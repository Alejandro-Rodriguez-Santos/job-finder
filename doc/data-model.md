# JobFinder — Data model

**Status:** approved local multi-profile storage contract; implemented mappings are in [`models.py`](../src/jobfinder/storage/models.py).  
**Last reviewed:** 2026-12-02  
**Related feature:** [F05 — Storage and versioning](features/F05-storage-and-versioning.md)

## Confirmed direction and review boundaries

The owner replaced the earlier multi-user proposal with a single local operator and multiple profiles/CVs. There are no users, account provisioning, authentication tables, `user_id` columns, or tenant isolation claims. Each profile may represent a different professional direction. Profiles are independent editable roots, each with a current immutable snapshot; there is no globally unique active profile. Profiles may be archived without deleting history.

SQLite is authoritative. Job source facts and factual corrections are common to all profiles. Searches, runs, evaluations, disagreements, job states, decision history, schedules, notification events, drafts, and index manifests select a profile. Saving or dismissing an offer for one profile does not affect another profile. Profile selection is application context, not a security identity.

The schema includes known future entities but does not implement their workflows. JSON import/export, extraction, F06 rules, inference, retrieval, browser UI, live collection, scheduling, and Telegram behavior remain separate increments. No Alembic or custom migration framework is present.

## Ownership and relational integrity

- Every profile-specific parent exposes `(profile_id, id)` when a child needs a composite reference. Profile/evidence/preference snapshots, searches, runs, schedules, evaluation inputs, and assessment disagreements cannot reference a different profile's records.
- Evidence membership references exact immutable versions from the same profile. A snapshot contains at most one version of each evidence item through service validation. Support references use SQL rows, not free-form IDs in JSON; their exact supporting versions must also be in the submitted snapshot.
- Current-version pointers reference the same parent, not merely an existing version ID.
- Job versions reference one source record; observations reference the source result, source record, and actual version consistently. Failed observations have no version and may have no resolved source record.
- Evaluation evidence must belong to the evaluated profile snapshot; optional fragments must reference that exact evidence version. Draft evidence must belong to the draft's profile snapshot. Additional SQLite triggers validate manifest/model, notification/job/evaluation, callback/channel/profile/job, and draft/input consistency.
- Foreign keys are enabled on every application connection. Foreign key deletion defaults to restriction; immutable history tables also reject SQL UPDATE/DELETE through triggers. There is no purge/account-deletion operation.
- Internal ORM/session access is trusted application code, not a public API or an authentication boundary. Entry points must use the shared services, not arbitrary client SQL.

## Common conventions

| Concern | Representation / invariant |
|---|---|
| IDs | Application-generated UUID4 strings; stable opaque identifiers |
| Timestamps | UTC ISO 8601 text with microseconds; source publication/update, capture, observation, request and execution times are distinct |
| Mutable rows | Revision checks for profile publication and profile/job decisions; explicit timestamps where relevant |
| Immutable versions | Parent ID, increasing version/revision number, creation time, schema version and deterministic SHA-256 |
| Money | Pydantic `Decimal`, JSON decimal strings, SQL decimal text projections; no binary floating-point salaries; text is not suitable for numeric SQL ordering without an exact-decimal strategy |
| Missing facts | `Fact` contains `value`, `status`, and excerpts. Status: known, unknown, explicitly_absent, not_applicable, contradictory, extraction_failed. Unresolved values are null, not false/zero |
| Collections | Known empty means no items identified in that capture; it does not prove that the employer has no requirements. Unknown collection is null with unknown status |
| JSON | Typed, versioned nested payloads, not synchronization or a substitute for relational references |
| Hashes | Sorted-key compact UTF-8 JSON with SHA-256; no NaN/infinity; hashes are not identity or permission |
| Enums | SQL CHECK constraints for core lifecycle/result states; Pydantic enums for nested facts. Future opaque policy/configuration strings do not imply implemented behavior |
| Runtime data | Outside the repository by default; newly created database/backup files mode 0600 and application-created directories mode 0700 |

## Entity and field inventory

The executable column inventory and relational constraints are in [`models.py`](../src/jobfinder/storage/models.py); all `Row` entities include `id` and `created_at`. The tables below explain field semantics rather than duplicating every SQL declaration.

### A. Profiles, evidence, and preferences

| Table | Stored data and constraints |
|---|---|
| `profiles` | Title, archive time, optimistic revision, current profile/preference pointers, update time |
| `profile_versions` | Profile, version number, schema version, professional summary, additional background, writing preferences, content/membership hash |
| `profile_evidence` | Stable profile-local evidence identity, kind, current evidence-version pointer, archive time |
| `evidence_versions` | Evidence/profile, version number, schema version, validated typed payload and hash |
| `evidence_support` | Exact evidence-version to supporting-version relation within one profile |
| `profile_version_evidence` | Immutable snapshot membership, same-profile composite references |
| `preference_sets` | One stable preference container per profile |
| `preference_versions` | Profile/container, version number, schema version, criterion payload and hash |

Evidence retains experience title/organization/dates/date precision/current status/responsibilities/technologies/outcomes/supporting text; project description/personal contribution/professional-personal-educational context/verified outcomes/links; skill name/context/user-supplied proficiency; education/certification institution or issuer/qualification/status/dates; language name/level/self-reported or certified origin; and approved link URL/type/purpose. Unknown values stay null. Links do not imply their content has been reviewed. Stable support IDs are SQL relationships. Evidence can be prepared before publishing a profile snapshot; publication validates and atomically switches profile/preferences pointers.

Preference criteria retain stable criterion IDs, category, operator, typed value, mandatory/flexible classification, enabled flag and optional rationale. Categories cover roles, seniority, sectors, employers, modality, remote eligibility, location, commute, travel, relocation, minimum/target salary, contract, hours, working-language willingness, interests, learning and custom restrictions. Operators: equals, includes, excludes, minimum, maximum, range, custom. This stores policy; it does not implement F06 or silently turn learning willingness into demonstrated skill.

### B. Sources, searches, and execution

| Table | Stored data and constraints |
|---|---|
| `sources` | Unique code, name, adapter version, permitted access-method identifier, capabilities and limitations; no credentials |
| `source_connections` | Source, label, access method, status, opaque session reference; never cookies/tokens or arbitrary runtime paths |
| `search_configurations` | Profile, name, revision, criteria, budgets, enabled flag and update time |
| `search_sources` | Unique search/source binding, optional same-source connection, settings |
| `runs` | Same-profile search/profile/preference snapshots, origin/schedule, full configuration snapshot, profile-scoped idempotency key, lifecycle, request/start/finish/heartbeat/cancel times, claim token, lease expiry, attempt/max attempts, next retry, counts/diagnostics |
| `run_checkpoints` | Run, stage, checkpoint key and durable payload; unique run/stage/key |
| `run_source_results` | Unique run/source, same-source connection, lifecycle/times, coverage, attempt/retry information, counts and diagnostics |

Run states are queued/running/completed/partial/failed/cancelled/interrupted. Scheduled origin requires a same-profile/same-search schedule; manual origin forbids it. Storage creates durable queued manual runs but does not execute or claim them. Claims, leases, checkpoints, schedules and retry policies are reserved data, not a functioning worker.

Budgets store page/listing/time/retry/request-rate limits. Current synthetic defaults are one page, 20 listings, 120 seconds, zero retries and 10 requests/minute; no connector is authorized by those values. Terminal source coverage explicitly states whether access succeeded. Counts are observation-attempt counts grouped by new/changed/unchanged/failed, not distinct-opportunity or evaluated/relevant totals. Further pipeline statistics can be recorded in the existing counts payload once their semantics are specified.

### C. Jobs, versions, observations, and decisions

| Table | Stored data and constraints |
|---|---|
| `jobs` | Common logical opportunity, first/last seen, lifecycle unknown/open/closed; captures alone do not set closure |
| `job_source_records` | Job/source, external ID, original and normalized URL, first/last seen, same-record current-version pointer |
| `job_versions` | Immutable source text/raw fields, source fingerprint, schema/version number, capture and stated source times, language, completeness and captured access result |
| `job_extraction_revisions` | Job version, extraction revision number/implementation identity, typed canonical JSON/hash, validated query projections |
| `run_observations` | Source/result/record/version, observation time, actual original/normalized capture URLs, new/changed/unchanged/failed outcome, diagnostics and optional sanitized external locator |
| `correction_sets` | Extraction, cumulative revision number, same-extraction parent and effective-data hash; revision zero is explicitly empty |
| `corrections` | Set, unique fact path, source-extracted value, corrected value, rationale and supporting excerpts |
| `profile_job_states` | Composite profile/job key, new/saved/dismissed/applied/following state, reason, revision and change time |
| `job_decision_events` | Profile/job, previous/new state, rationale, channel, idempotency key, resulting state revision and action time |
| `decision_receipts` | Profile-scoped idempotency key, exact request hash, optional decision event and resulting revision; no-op actions are remembered without inventing state-change events |
| `possible_duplicates` | Ordered unique non-self job pair, confidence, evidence, review status/time; no destructive automatic merge |

Identity uses source/stable source ID, with normalized URL fallback. A fallback record is promoted when an ID becomes known. Conflicting candidates require review; distinct stable IDs are not merged because they share a URL or similar text. Each successful observation preserves its actual URL, including URL changes for an existing stable ID; previously observed normalized aliases participate in later URL fallback. URL normalization removes fragments and only `utm_*`, `gclid`, `fbclid`; original URLs remain. Credentials in URL authority are rejected. Adapters remain responsible for sanitizing private query parameters and payloads.

Source fingerprint inputs: original description, raw source fields, normalized stated publication/update times, language and completeness. Capture timestamps, canonical extraction, summaries and corrections are excluded. Comparing to the current source version supports changed content that later reverts as another historical version. Unchanged captures still create observations and may create a separately identified extraction revision if its implementation/output changes. Failed captures create no content version.

Canonical facts cover role/employer identity, raw and normalized location/country, modality, remote geographic restrictions, on-site frequency, contract/hours, structured salary/basis, benefits, responsibilities, seniority, deadline, requirements with experience ranges/levels, classified mandatory/desirable/unclear, and namespaced extensions. Every fact carries uncertainty/excerpts. Requirement categories cover experience, education, certifications, languages, technologies, skills and other requirements.

Query projections live on extraction revisions: title, employer, location/country, modality, contract/hours, salary range/currency/period/basis and deadline. Publication date lives on the source version. They derive from canonical JSON in the same transaction. Services never edit projections independently. Corrections currently replace whole top-level typed facts and create cumulative overlays; originals/projections remain historical. Factual corrections apply across profiles. Assessment disagreements are profile-specific.

### D. Evaluations and input provenance

| Table | Stored data and constraints |
|---|---|
| `evaluations` | Profile, exact correction/extraction/source chain, profile/preference versions, policy/prompt/model/retrieval versions, full-input fingerprint, completed/failed status, factual summary, separate assessment, recommendation, priority and error codes |
| `criterion_results` | Evaluation, stable criterion ID from its preference snapshot, mandatory/flexible classification, meets/violates/insufficient_information, facts, excerpts and reason |
| `evaluation_evidence` | Evaluation/profile snapshot, job requirement reference, optional exact evidence/fragment, direct/transferable/not_evidenced/contradictory/unclear finding and rationale |
| `evaluation_disagreements` | Same-profile evaluation, reason and creation time; does not mutate prior assessment |

Services validate embedded criterion/requirement identifiers before writing relational rows. No numeric fit score or rules engine is introduced. Exact evaluation inputs cannot be silently overwritten; a deliberate policy/prompt/configuration revision identifies a new evaluation. Historical input snapshots survive profile edits, re-extraction and corrections.

### E. Retrieval fragments, embeddings, and index state

| Table | Stored data and constraints |
|---|---|
| `model_specs` | Purpose/runtime/name/immutable revision/artifact digest/input convention/dimensions/distance metric/license reference; immutable identity, no selected real model |
| `content_fragments` | Exactly one correction-set or profile/evidence-version parent, section/ordinal/text/Unicode offsets/hash/chunker version |
| `embeddings` | Fragment/model/input hash, vector BLOB, dimensions, dtype/format, normalization, ready/failed status and error code |
| `index_builds` | Profile, index kind/configuration/model, source/profile fingerprint, building/ready/stale/failed status, times/errors/counts |
| `index_build_fragments` | Exact build/fragment/embedding manifest; profile/model/fragment consistency enforced |

Vector encoding is `float32-le-v1`, little-endian IEEE 754, four bytes per dimension, finite values, normalization none or verified L2. No pickle, inference, downloading or vector server. Fake vectors test persistence and model compatibility. Input identity covers fragment hash, immutable model/input convention and normalization.

Fragments map an exact string slice of a named original-description/canonical textual fact/evidence field. Complex-list chunking requires a later documented mapping using existing section/chunker metadata, not invented offsets. Job fragments are common; evidence fragments belong to one profile. A profile index cannot contain another profile's evidence. Latest source version/extraction/correction and current profile snapshot are the default scope. Publication rechecks the fingerprint; inspection excludes already-published manifests when the inputs later change. Conservative invalidation may rebuild more than necessary. There is no lexical/vector candidate search, FTS virtual table, ranking or RAG implementation.

### F. Known later-phase storage

| Table | Stored data and constraints |
|---|---|
| `schedules` | Profile/search, enabled, timezone, trigger, overlap/retry policy, next run |
| `notification_events` | Profile/job, optional source version/evaluation, event kind, deduplication key, payload/status |
| `notification_channels` | Operator's external channel/user/chat binding, enabled/verification time; no bot tokens |
| `notification_deliveries` | Event/channel/attempt, status, external message ID, retry/sent time/error |
| `callback_receipts` | Verified channel/delivery/profile/job binding, unique external callback ID, expected state revision, action/status/processed time/error |
| `drafts` | Profile/evaluation/profile-version/correction-set, type, prompt/model, original generated text/status |
| `draft_evidence` | Exact evidence versions from the evaluated profile snapshot |
| `draft_revisions` | Draft/revision number, edited text, creation time; generated text remains unchanged |

These are storage reservations, not implemented notification delivery, authorization, scheduling, generation or sending. External channel verification remains required before enabling Telegram. No application authentication/session tables are needed for the approved local operator model; remote access requires a separate design.

## Profile JSON interchange

Deferred. Future explicit interchange must version the document, validate typed evidence/preferences, resolve references only within the selected profile, preview changes, detect conflicts and reject partial writes. Omitted fields must not silently delete data. No automatic file watching/synchronization and no import/export command currently exist. A database backup is different from a profile export.

## Indexes and transaction boundaries

Unique keys protect source IDs/URL fallback, profile versions, evidence versions, same-profile relations, run/action idempotency, state identity, duplicate pairs and fragment/model/input identity. Time indexes cover runs and observations; title projection and source URL indexes support basic lookup. Additional measured query indexes can be added later without changing stored facts.

Every service mutation uses a brief `BEGIN IMMEDIATE` transaction. WAL allows readers alongside the single writer; busy timeout is 5000 ms, FULL synchronous durability, no automatic retry of a partly executed unit of work. A busy error is explicit; callers may retry a whole idempotent operation within a separately bounded policy. No network/model work occurs while holding a write transaction. Reads use explicit deferred transactions. Immutable snapshots record expected child counts; insertion triggers prevent adding extra membership/correction/evaluation rows after the complete transaction is published.

## Initialization, backup, and recovery

`jobfinder init` creates a complete schema only in a new or explicitly empty file. Existing nonempty files are checked read-only against the expected tables, indexes, constraints and triggers plus schema version, integrity and foreign-key checks before WAL configuration. An incompatible file stops with a diagnostic; it is never reset, altered or upgraded. SQLAlchemy metadata creation is not migration.

Backups use SQLite's online backup API, including committed WAL data. Backups and restores require a new destination and validate the resulting schema/integrity/references. Restore does not replace an active database; stop app/worker, restore to a new path, verify it, and deliberately change deployment configuration. Preserve the old file. Runtime permissions and local-filesystem requirements also apply to backups.
