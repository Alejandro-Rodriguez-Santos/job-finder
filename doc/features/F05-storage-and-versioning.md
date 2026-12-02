# F05 — Storage, profiles, and versioning

**Phase:** 1 foundation, including known roadmap storage  
**Design status:** Approved for local multi-profile storage  
**Implementation status:** Partial; storage implementation and offline checks present, integrations excluded  
**Last reviewed:** 2026-12-02  
**Approval:** Owner explicitly approved implementation after replacing users/authentication with multiple local profiles/CVs

## 1. Objective and scope

Preserve original listings, structured facts, profile evidence/preferences, decisions, evaluations and history in SQLite through SQLAlchemy and Pydantic. Multiple profiles/CVs support different job searches. The [data model](../data-model.md) defines the approved contract and references executable mappings.

Included: schema, transactional services, source identity, observations, original/extraction/correction versions, profile-specific states, provenance, fake-vector storage, safe initialization and backup/restore. Known later-phase tables exist but their workflows do not.

Excluded: users/accounts/authentication, live connectors, FastAPI/Jinja2 UI, Telegram behavior, full F06 engine, extraction/inference, embedding generation, FTS/search/RAG, scheduling execution and JSON import/export.

## 2. Status and pending decisions

The owner approved multiple profiles instead of application users; common job originals and factual corrections; independent per-profile searches/evaluations/states/decisions; typed versioned contracts; separate source/extraction/correction revisions; local WAL storage; safe non-destructive initialization/backup; and finite float32 little-endian vector storage with synthetic tests. This supersedes all earlier multi-user ownership proposals.

No authentication or tenant-security boundary is claimed. Profile context prevents accidental cross-profile relationships, not access by another OS user/administrator. Future remote deployment requires review. Profile JSON semantics, real embedding models/chunkers, retrieval quality, source access, scheduling/notification policies and retention/deletion remain future decisions. They do not authorize omitting known storage fields or creating empty services.

## 3. Functional flow

1. Select/create a local profile. Prepare typed evidence and publish its membership plus profile/preferences snapshots atomically with an expected revision.
2. Save a profile-linked search and sources/budgets. Create an idempotent queued run with exact profile/preference/configuration snapshots.
3. Worker-side callers submit validated captures; collector itself has no database access.
4. Resolve common source identity. New source content creates a source version; unchanged content reuses it and adds an observation. Re-extraction has its own revision. Failed attempts create observations without empty versions or closure claims.
5. Apply common immutable factual correction overlays. Store evaluations against exact input/configuration versions; profile-specific disagreements do not rewrite originals.
6. Save/dismiss/apply/follow per profile; state and decision event commit together with optimistic concurrency and idempotency.
7. Store attributable fragments/fake vectors and explicit index manifests. Verify current inputs before readiness and reject stale/foreign-profile artifacts.

### Search provenance is not embedding similarity

| Event | SQL result |
|---|---|
| First successful capture | Job/source identity, source version, extraction revision, empty correction revision, run observation |
| Same listing, unchanged, later run or another profile/search | Same source identity/version, another observation; independent profile assessment/state |
| Source content changes | New source version, older original preserved, observation references the new version |
| Extractor changes on the same original | New extraction revision, not a fabricated employer change |
| Capture fails | Failed observation, no empty content version, no automatic closed state |

Embeddings link fragments to numeric vectors/model configuration. They do not establish which run found an offer, source identity, factual equivalence or professional fit.

## 4. Requirements and acceptance criteria

| Requirement | Acceptance | Observable result |
|---|---|---|
| F05-R01 Preserve original and structured data | F05-AC01 | Text/provenance/exact salary/unknown statuses survive reopening |
| F05-R02 Preserve profile boundaries | F05-AC02 | Shared offers, independent per-profile states; cross-profile search/evidence/evaluation references rejected by services and relational constraints |
| F05-R03 Preserve identity and observations | F05-AC03 | Repeated unchanged captures add observations only; changes preserve versions; failures never fabricate empty offers/closure |
| F05-R04 Preserve evaluation/correction provenance | F05-AC04 | Source/extraction/correction/profile/preference/policy/prompt/model/retrieval revisions remain attributable |
| F05-R05 Store rebuildable artifacts | F05-AC05 | Exact fragment parents, compatible finite vectors, same-profile evidence, stale builds excluded; originals survive |
| F05-R06 Keep JSON portability explicit | F05-AC06 | Deferred: approved validated interchange must reject partial/foreign-reference writes and silent omission deletion |
| F05-R07 Initialize and recover safely | F05-AC07 | Foreign keys/constraints/transactions, no incompatible schema mutation, bounded writer contention and verified backup/restore |

## 5. Tools and technical decisions

- Python 3.12+ package, verified here with Python 3.14.8 / SQLite 3.54.0.
- SQLAlchemy 2.0 and Pydantic 2; exact compatible dependencies in `uv.lock`.
- UUID4 text IDs, UTC ISO timestamps, exact decimal salary strings, SHA-256 source/content/input fingerprints.
- SQLite WAL, FULL synchronous, 5000 ms busy timeout, foreign keys per connection. Short `BEGIN IMMEDIATE` write units; no implicit partial-operation retries.
- SQLAlchemy metadata initializes empty databases only. Read-only schema comparison, integrity and reference checks reject incompatibility. No migration framework.
- Vectors are `float32-le-v1` BLOBs, not pickle. No model selection, FTS index or vector server.

## 6. Technical design

Existing implementation: [`src/jobfinder/schemas/`](../../src/jobfinder/schemas/), [`storage/`](../../src/jobfinder/storage/), [`services/`](../../src/jobfinder/services/), and the [`administration CLI`](../../src/jobfinder/cli.py).

`app` contains FastAPI and Jinja2 in the target deployment; the browser never opens SQLite. Future app/worker share this library and the same SQLite file on a local persistent volume. Collector, Ollama and Telegram never mount that volume. SQLite is not a server/container. The [architecture PDF](../Project-Diagram.pdf) and [Excalidraw notes](../Excalidraw/System-Diagrams.md) explain boundaries, not data contracts. No dummy services or Compose placeholders are created.

`Storage` manages common facts/artifacts; `ProfileStorage` requires explicit profile selection for personal direction-specific operations. SQL constraints and supplementary triggers reject invalid provenance. Internal ORM use is trusted code, not a client interface. Future entry points must not bypass services or trust arbitrary client revisions/references.

## 7. Data and persistence

The [data model](../data-model.md#entity-and-field-inventory) inventories profiles/evidence/preferences, sources/searches/runs/checkpoints, jobs/source/extraction versions, observations/corrections, profile decisions/evaluations, fragments/embeddings/manifests, and schedules/notifications/callbacks/drafts.

Original text is immutable and separate from interpreted/corrected data. Employer mandatory/desirable/unclear requirements differ from profile mandatory/flexible preferences. Unknown never becomes zero/false/violation. SQL relationships carry IDs; free-text excerpts do not grant reference authority. JSON import/export is explicitly deferred, not synchronized.

## 8. Errors, limits, and recovery

Contracts reject malformed payloads, naive timestamps, empty captures, unsupported fields, invalid ranges, nonfinite/incompatible vectors and cross-profile inputs. Capture descriptions are limited to two million characters; vectors to 65,536 dimensions. These are storage guards, not future connector/model budgets.

Storage errors distinguish missing/profile-mismatched resources, optimistic/idempotency conflicts and incompatible schema. SQLite/SQLAlchemy integrity/busy errors are not hidden as successful no-ops; callers handle them outside the transaction without logging personal parameters. Source diagnostic codes are separated from model output and originals.

No destructive retention or delete API exists. Backups use SQLite's online API and require a new destination; restoration validates a new file without replacing a live database. Full instructions are in the [README](../../README.md). Never copy only the main file of an active WAL database as a backup.

## 9. Security and privacy

Default runtime location is `$XDG_DATA_HOME/jobfinder/jobfinder.sqlite3` (fallback `~/.local/share/jobfinder/jobfinder.sqlite3`), overridden by explicit path or `JOBFINDER_DATABASE`. New files are private and runtime artifacts are ignored by Git. Adapters/callers must sanitize credentials/session material before submission; arbitrary prose cannot be certified secret-free by schema validation.

Only app/worker may access SQLite. Collector sessions remain separate; Ollama receives selected text only; Telegram uses application operations. These are architectural requirements, not verified container isolation because those services are not implemented. Future panel remains loopback-only; removal of application users does not authorize network exposure. External Telegram user/chat verification is still required when that integration is built.

## 10. Test plan

[`tests/test_storage.py`](../../tests/test_storage.py) uses synthetic data and at least two profiles. Tests do not require portals, personal CVs, network, GPU, downloads or inference. Dependencies must be installed first.

| Test | Requirement / acceptance | Verification |
|---|---|---|
| F05-T01 | R01 / AC01 | Reopen storage; exact salary/original/unknowns preserved |
| F05-T02 | R02 / AC02 | Common offer, independent states, rejected cross-profile evidence/search references |
| F05-T03 | R03 / AC03 | Repeated runs/searches, changes, failures, URL fallback/ID promotion/conflict |
| F05-T04 | R04 / AC04 | Corrections/re-extraction/disagreements and exact evaluation provenance |
| F05-T05 | R05 / AC05 | Fake-vector encoding, model compatibility, foreign-profile rejection and stale publication |
| F05-T06 | R06 / AC06 | Deferred with JSON interchange; not represented as passed |
| F05-T07 | R07 / AC07 | Rollback, immutable history, connection pragmas, incompatible schema preserved |
| F05-T08 | R02,R05 / AC02,AC05 | Profile context, fragment/manifests scope; no retrieval/search path implemented |
| F05-T09 | R07 / AC07 | Concurrent same-listing writers and online backup/restore |

Additional tests cover contract validation, action/run idempotency, stale revisions, source-coverage failures and atomic evaluation validation. Record actual final commands/results in the local tracking note; these are not live pipeline acceptance tests.

Verified on 2026-12-02: `uv sync --locked`, `uv run pytest -q` (**28 passed**), `uv run ruff check .`, `uv run ruff format --check .`, `uv build`, and `uv run jobfinder --help` all passed. CLI init/check/backup/restore are also exercised in isolated subprocess tests. F05-T06 remains deferred, not passed. See the [README](../../README.md) for executable verification and recovery commands.

## 11. Implementation breakdown

### F05-I01 — Review ownership and the data dictionary

- Completed design review: the former multi-user proposal was explicitly rejected in favor of local multiple profiles/CVs; factual corrections common, assessment/state per profile.
- Initial schema includes known roadmap fields and relationships. Future workflow policies remain explicitly unimplemented.

### F05-I02 — Implement relational storage and offline invariants

- Authorized: package/lockfile, contracts/ORM, initialization, transactional profile/search/capture/decision/correction/evaluation services, backup/restore and offline tests.
- Closure is bounded to storage invariants, not a running collector/worker/web pipeline. Schema changes after a populated deployment require a separately reviewed upgrade; never reset data.

### F05-I03 — Add derived-artifact storage and profile interchange

- Authorized/completed scope: fragment/vector/model/index-manifest storage and synthetic checks only.
- Deferred: JSON import/export, lexical/semantic search, model evaluation, RAG and their UI/CLI workflows. F05-AC06/T06 remain open.

## 12. References

- [Feature index](README.md), [data contract](../data-model.md), [project README](../../README.md).
- [LinkedIn connector draft](F03-linkedin-connector.md): no live access permission implied.
- [SQLite foreign keys](https://www.sqlite.org/foreignkeys.html), [WAL](https://www.sqlite.org/wal.html), [online backup](https://www.sqlite.org/backup.html), [SQLAlchemy constraints](https://docs.sqlalchemy.org/en/20/core/constraints.html).
