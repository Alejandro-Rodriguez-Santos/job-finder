# JobFinder — Feature specifications

Technical specifications are organized by product capability, not by library. IDs are stable references, not implementation order. This index describes planned scope, not working features.

## Catalog

| ID | Feature | Phase | Design status | Implementation status | Main dependencies | Specification |
|---|---|---|---|---|---|---|
| F01 | Profile and evidence | 1 | Pending | Not started | Versioned profile and evidence storage | Not drafted |
| F02 | Searches and complete manual runs | 1 | Pending | Not started | Source adapter, durable worker, F04–F07 | Not drafted |
| F03 | LinkedIn connector | 1, subject to permitted access | Draft; access research pending | Not started | Supported access method, adapter contracts | [LinkedIn connector](F03-linkedin-connector.md) |
| F04 | Normalization and extraction | 1 | Pending | Not started | Canonical contracts, source snapshots | Not drafted |
| F05 | Storage, profiles, and versioning | 1 foundation | Approved local multi-profile storage | Partial: SQL services and offline checks; JSON interchange deferred | Typed canonical contracts and profile consistency | [Storage and versioning](F05-storage-and-versioning.md) |
| F06 | Acceptance rules | 1 | Pending | Not started | F01, F04, F05 | Not drafted |
| F07 | Local fit assessment and factual summaries | 1 | Pending | Not started | F01, F04–F06, local model evaluation | Not drafted |
| F08 | Browser control panel and review | 1 | Pending | Not started | F01, F02, F04–F07 | Not drafted |
| F09 | Scheduled runs | 3 | Pending | Not started | F02, F08, persistent scheduling | Not drafted |
| F10 | Telegram notifications and actions | 3 | Pending | Not started | Persisted results/events, shared job-state services | Not drafted |
| F11 | Personalized drafts | 4 | Pending | Not started | Verified profile evidence, selected job and assessment | Not drafted |

Local embeddings, hybrid retrieval, and RAG over job history are explicit learning/demo goals. F05 implements common job/profile-specific evidence fragments, fake-vector storage and model/index metadata, not generation or retrieval. Whole-profile evaluation remains a valid baseline; optional profile-evidence retrieval needs separate evaluation. No cloud inference is authorized.

## Reading and work order

1. Use the [template](TEMPLATE.md) to draft one feature at a time; do not generate empty documents for the entire catalog.
2. The owner approved [F05-I01](F05-storage-and-versioning.md#f05-i01--review-ownership-and-the-data-dictionary) and the [local multi-profile data model](../data-model.md), explicitly replacing the earlier multi-user proposal: no users/authentication, common jobs, independent per-profile decisions. Storage implementation was explicitly authorized.
3. Use and verify the F05 foundation before adding application/worker entry points. Resolve [F03 access research](F03-linkedin-connector.md#f03-i01--resolve-permitted-access) before connector implementation; storage does not authorize account automation.
4. Specify and implement the selected slice in dependency order. A manual-import fallback is not evidence that a live connector works.
5. Add scheduling and Telegram in Phase 3, then drafts in Phase 4. Telegram may request drafts only after draft generation exists.

## Status and traceability conventions

- Design: Pending, In research, Draft, Approved. Approval must be explicit; completing a document is not approval.
- Implementation: Not started, In progress, Partial, Implemented, Verified. Record the scope and evidence supporting a verified claim.
- Requirements: `F03-R01`; acceptance criteria: `F03-AC01`; tests: `F03-T01`; increments: `F03-I01`. Link criteria and tests to requirements.
- Proposed paths, interfaces, tools, and test commands are not existing implementation. Label them accordingly.
- Specifications define agreed behavior; the local task list selects work, and local tracking notes record actual changes and checks. Versionable specifications remain understandable without local agent files.
- Feature specifications cannot silently override product-wide constraints. Escalate conflicts and record approved changes consistently.

## Shared documentation

- [Data model](../data-model.md): local profiles/CVs/evidence, common job originals, versions, observations, profile-specific evaluations/decisions, fragments/embeddings, and known later-phase storage.
- [Architecture diagram](../Project-Diagram.pdf) and [Excalidraw notes](../Excalidraw/System-Diagrams.md): app/worker share SQL storage; collector/Ollama/Telegram have no direct SQLite volume access. See the [project README](../../README.md) for operational constraints.
- Two future user journeys share the same stored records: exploration through exact/textual/semantic search without generation, and personalized assessment using explicit rules plus local generation and attributable evidence. This storage increment implements neither journey.

Storage implementation and synthetic verification are documented in F05. No live pipeline, web UI, connector, model or Telegram behavior is claimed.
