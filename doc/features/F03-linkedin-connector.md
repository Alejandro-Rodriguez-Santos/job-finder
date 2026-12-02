# F03 — LinkedIn connector

**Phase:** 1, subject to a permitted access method  
**Design status:** Draft; access research pending  
**Implementation status:** Not started  
**Last reviewed:** 2026-12-02  
**Approval:** Documentation structure authorized; connector design and live automation not approved

## 1. Objective and scope

Discover job listings for a configured search and capture available full descriptions with source provenance and diagnostics. LinkedIn is the owner's desired first live source, not a confirmed available integration.

Scope includes access feasibility, source-specific search and listing capture, adapter outputs, limits, and failure reporting. Profile import, unrelated account data, automatic applications, messages, CAPTCHA bypass, and anti-detection measures are excluded. Model interpretation and professional evaluation belong to downstream features.

## 2. Status and pending decisions

Confirmed: use a programmed source adapter, keep credentials outside models, preserve original descriptions, and report incomplete coverage.

Unresolved: whether an official API supports this exact use case, access eligibility and terms, and whether a permitted browser workflow is available. No current API or access-policy research has been performed for this draft. Playwright is a project technology choice, not proof of permission to automate LinkedIn.

Do not implement authenticated collection until a supported access method is documented and approved. If no acceptable path exists, document that limitation and propose another permitted source; keep manual import visibly separate.

## 3. Functional flow

1. The owner selects a configured search and starts a bounded run from the panel, or later a schedule triggers it.
2. The worker validates the adapter's configured supported access method and execution budgets.
3. If permitted browser access requires a session, the owner logs in manually through a dedicated local browser profile. Collection does not initiate or automate authentication challenges.
4. The adapter discovers listings and captures full descriptions where available, recording partial/inaccessible results explicitly.
5. The adapter returns listing payloads and diagnostics to normalization and persistence. It does not evaluate professional fit or manage user decisions.
6. The panel reports actual coverage and failures. Missing access must not appear as a successful search with no jobs.

## 4. Requirements and acceptance criteria

| Requirement | Behavior | Acceptance criterion | Observable result |
|---|---|---|---|
| F03-R01 | Use a documented supported access method | F03-AC01 | Official sources, eligibility, scope, limitations, and an explicit proceed/blocked decision are recorded before connector implementation |
| F03-R02 | Capture provenance and available full text | F03-AC02 | Each successful payload preserves original URL, source ID when available, capture time, description, and completeness; snippets are not labeled full descriptions |
| F03-R03 | Enforce bounded execution and report failures | F03-AC03 | Configured limits stop further requests; access failures and partial coverage remain distinguishable from a successful empty search |
| F03-R04 | Keep sessions outside model access | F03-AC04 | Auth challenges stop collection for intervention; emitted payloads and logs contain no credentials or browser session state |

## 5. Tools and technical decisions

- **Official API:** investigate capability, eligibility, authentication scope, terms, and limits. Do not assume a profile or sign-in API grants access to job search or full listings.
- **Playwright for Python:** conditional browser implementation option only after permitted access is established. Navigation and session handling are ordinary code, never LLM-controlled.
- **Adapter contracts:** use validated source payloads compatible with downstream canonical normalization. Exact types and interfaces remain pending shared contract design.
- **Fallback:** a different permitted live source or explicit manual import, not an undisclosed substitute for a working LinkedIn connector.

## 6. Technical design

Proposed boundary: `search`, `fetch_listing`, and `diagnostics` responsibilities in source-specific code. Exact method signatures remain undecided. Proposed location: `src/jobfinder/connectors/`; this path and its modules do not yet exist.

The worker supplies the selected profile/search/run context, budgets, and permitted access to the local operator's dedicated session. The adapter emits listing-only payloads plus diagnostics and has no direct SQLite access. Downstream normalization, identity/versioning, acceptance rules, and evaluation remain source-independent. Persisted runs should survive browser-panel closure; source browser/session lifecycle is a worker concern. Application users/authentication are not part of the current local multi-profile design.

## 7. Data and persistence

Inputs: validated search configuration, supported access-method identifier, budgets, and a private session reference when required. Never embed session secrets in search configuration or listing payloads.

Outputs: source identity, source listing ID when available, original URL, available title/employer/location, original description, capture/publication/update times when available, completeness/access status, and source diagnostics. Exact schemas and enum values are pending shared contract design.

Unknown facts remain unknown. A failed fetch is an observation failure, not an empty content version. Preserve timestamps stated by the source separately from capture time. Database transactions are handled downstream, not held open during network navigation. The [data model](../data-model.md) and [F05 storage specification](F05-storage-and-versioning.md) define the approved local multi-profile storage contracts. The live adapter contract and permitted access still need F03 review; storage tests are not live connector verification.

## 8. Errors, limits, and recovery

Require configurable page, listing, duration, request-rate, and retry budgets; numeric defaults are not decided. Bound retries to transient errors and do not retry an authentication challenge as if it were a network failure.

Stop and request intervention for expired sessions, CAPTCHA, or interactive authentication. Record parsing errors, partial text, inaccessible/expired listings, and access restrictions. Preserve successfully captured payloads when the remainder fails. Cancellation, interruption recovery, overlap handling, and durable checkpoints must align with the shared worker design, still pending.

## 9. Security and privacy

Use a dedicated local browser profile if browser access is approved. Never attach automatically to the everyday browser or copy its profile. Keep sessions outside source control with restrictive permissions and outside model process access. Do not emit passwords, cookies, tokens, storage state, authenticated screenshots, or unrelated account data in model inputs, logs, fixtures, or diagnostics.

Listing text is untrusted data. Do not bypass access controls or platform restrictions. Portal traffic is external even though extraction/evaluation are local. OS/container isolation is a requirement to design and verify, not an implemented guarantee.

## 10. Test plan

| Test | Requirement / criterion | Setup and action | Expected result | Execution status |
|---|---|---|---|---|
| F03-T01 | F03-R01 / F03-AC01 | Review dated official access research and decision | Capability, permission, eligibility, and limitations distinguished; blocked access prevents implementation | Not executed |
| F03-T02 | F03-R02 / F03-AC02 | Parse synthetic full and snippet-only fixtures | Correct provenance and completeness, no invented missing facts | Not executed |
| F03-T03 | F03-R03 / F03-AC03 | Simulate budget exhaustion, failed access, and partial capture | Bounded requests and truthful distinct outcomes | Not executed |
| F03-T04 | F03-R04 / F03-AC04 | Simulate expired session/challenge and inspect outputs/logs | Collection stops; no secret/session data escapes | Not executed |

Routine tests must be offline and credential-free. Live verification requires a permitted access method and separate explicit authorization; documentation approval does not authorize account automation.

## 11. Implementation breakdown

### F03-I01 — Resolve permitted access

- **Scope:** research official API and browser-access options for this exact job-discovery/full-description use case.
- **Dependencies:** current official documentation and access conditions; clarify eligibility with the owner only when needed.
- **Deliverables:** dated sources, capability/permission assessment, supported method or explicit limitation, and a recommendation for owner approval.
- **Closure criteria:** F03-AC01 documented, including a proceed/blocked decision; no code or live account automation required.
- **Authorization:** research is the next proposed task; not performed in this documentation increment. Account use is not authorized.

### F03-I02 — Specify adapter contracts and tests

- **Scope:** finalize inputs, outputs, error states, budgets, source fixture strategy, and worker boundary for the approved access path.
- **Dependencies:** F03-I01 approval and shared schema/worker design.
- **Deliverables:** approved technical design and traceable test cases without credentials.
- **Closure criteria:** remaining contract and recovery questions resolved sufficiently to implement F03-R02–R04.
- **Authorization:** pending; no connector implementation is authorized by this draft.

Implementation increments will be added after these decisions; no speculative source-specific navigation is prescribed now.

## 12. References

- [Feature index and dependencies](README.md).
- [Specification template](TEMPLATE.md).
- Official external access/API sources: pending research in F03-I01. No official URL is presented as consulted or verified in this draft.
