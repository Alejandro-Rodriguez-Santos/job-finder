# JobFinder

Local-first job-search assistant under development. The working increment is **SQL storage**, not a live job-search pipeline.

## Implemented

- Multiple local profiles/CVs, immutable evidence/profile/preference revisions.
- Common source listings and source versions; separate extraction revisions and factual correction overlays.
- Profile-specific searches/runs, decisions/states, evaluations and disagreements.
- Relational run observations, diagnostics, idempotency and optimistic concurrency.
- Fragment/model/fake-embedding storage and current-input index manifests, without inference/search.
- Safe SQLite initialization, compatibility checks, backup and restoration to new files.
- Known future scheduling/notification/callback/draft tables; no execution of these features.

No application users, authentication, web server, live connector, worker runner, Telegram integration, model execution, RAG, full rules engine, or profile JSON interchange is implemented. No real personal data is bundled.

## Development and verification

Requires Python 3.12+ and [uv](https://docs.astral.sh/uv/). Python 3.14.8 / SQLite 3.54.0 were used for this increment. Dependencies are pinned in `uv.lock`; installation may download dependencies, routine tests do not use the network.

```bash
uv sync --locked
uv run pytest -q
uv run ruff check .
uv run ruff format --check .
uv run jobfinder --help
```

Tests create isolated synthetic databases, reopen engines, exercise two profiles, concurrent writers, constraints, original/history conservation, corrections, fake-vector compatibility/staleness, rollback and backup/restore. They do not prove a functioning portal connector, model, UI or authentication boundary.

## Local database administration

Default: `$XDG_DATA_HOME/jobfinder/jobfinder.sqlite3`, falling back to `~/.local/share/jobfinder/jobfinder.sqlite3`. Set `JOBFINDER_DATABASE` or use `--database` to select an explicit file. Keep databases, originals, backups, sessions and personal exports outside the repository. New database/backup files are created with mode 0600; newly created private directories with mode 0700. Existing directory permissions are not silently changed.

```bash
uv run jobfinder init
uv run jobfinder check
```

Initialization only creates the schema in a new/empty file. A populated file is inspected read-only before writable configuration; incompatible tables, constraints, indexes, triggers, version or integrity stop the operation. Existing files with group/world permissions are rejected without changing their permissions; review them and explicitly set mode 0600. Library transactions require successful initialization/validation first. Changing ORM classes does not upgrade existing databases. No Alembic, custom migrator, reset or overwrite command exists.

### Backup and restore

Use new destination paths. The following explicit paths are examples; their parent directories are created privately when absent:

```bash
uv run jobfinder backup "$HOME/.local/share/jobfinder-backups/snapshot-001.sqlite3"
uv run jobfinder --database "$HOME/.local/share/jobfinder-backups/snapshot-001.sqlite3" check
uv run jobfinder --database "$HOME/.local/share/jobfinder-backups/snapshot-001.sqlite3" restore "$HOME/.local/share/jobfinder-restored/restored-001.sqlite3"
uv run jobfinder --database "$HOME/.local/share/jobfinder-restored/restored-001.sqlite3" check
```

Backup uses SQLite's online backup API, not an unsafe copy of the active main file. It includes committed WAL data. Existing destinations are refused, including existing empty files. Restore creates and verifies a new file, never replaces the live database. For deployment recovery, stop app/worker, restore to a fresh path, check it, then deliberately switch their shared database configuration. Retain the previous file. A backup may lag subsequent commits and is not a profile JSON export. Backup retention is manual.

## Library boundary

`Storage(Database(...).initialize())` provides common source/model/correction/artifact operations. `storage.profile(profile_id)` returns `ProfileStorage` for profile-specific operations; an explicit profile is mandatory. Profile selection is not authentication. Services validate profile consistency and SQL composite keys/triggers reinforce relationships. Direct ORM/session access is trusted internal code and must not be exposed to a client.

Profile publication accepts complete explicitly selected snapshot membership and an expected revision; unlike future JSON imports, it is not an implicit merge operation. Evidence preparation does not change a published snapshot. Factual corrections replace a whole typed top-level fact, keep a cumulative overlay and never edit source text. Evaluations retain exact source/extraction/correction/profile/preference/configuration provenance. State decisions are independent per profile and reject stale revisions or conflicting idempotency keys.

## SQLite and deployment

- WAL, foreign keys on every connection, FULL synchronous and a 5000 ms busy timeout.
- Short `BEGIN IMMEDIATE` writes serialize read-modify-write use cases; read transactions are deferred. No browsing/model calls during transactions.
- No hidden retries: on contention, retry a whole idempotent operation only under a bounded caller policy. Do not retry arbitrary partial callbacks.
- Use a local filesystem, not NFS/network storage. SQLite has one writer, not unlimited write concurrency.
- Target architecture: app contains FastAPI/Jinja2, browser accesses app only. App and worker share this Python layer and the same SQLite file/directory mounted read-write on a persistent local volume. Mount the directory, not just the file: WAL/SHM files live beside it. Both processes need compatible filesystem permissions.
- Collector, Ollama and Telegram do **not** mount the SQLite volume. Collector returns captures; worker persists them. Telegram will use application operations. No SQLite server/container or placeholder Compose services are provided.
- Container mounts/OS isolation are not claimed verified until actual services are built. Future panel remains loopback-only; external deployment requires a separate security decision.

## Specifications

- [Feature index](doc/features/README.md)
- [F05 storage](doc/features/F05-storage-and-versioning.md)
- [Data model and full field semantics](doc/data-model.md)
- [Agreed architecture diagram](doc/Project-Diagram.pdf)

JSON import/export, actual model selection/chunking/retrieval, source access, schedules, notification policy and retention/deletion are intentionally pending. Known storage entities are already represented; no future automatic schema upgrade is implied.
