# Feature specification template

Copy this structure into `FNN-short-feature-name.md`. Replace placeholders before approval; mark unresolved sections Pending and genuinely irrelevant sections Not applicable with a reason. Use English for project documentation. Keep design, implementation, and test execution claims separate.

**ID:** FNN  
**Title:** Pending  
**Phase:** Pending  
**Design status:** Draft  
**Implementation status:** Not started  
**Last reviewed:** YYYY-MM-DD  
**Approval:** Pending explicit owner approval

## 1. Objective and scope

State the user outcome, included capabilities, and explicit non-goals.

## 2. Status and pending decisions

Separate confirmed requirements, proposed decisions, unverified assumptions, blockers, and questions for the owner. Identify who or what can resolve each blocker. Approval of one increment does not approve unresolved design elsewhere.

## 3. Functional flow

Describe prerequisites, user actions, system responses, visible results, alternatives, and manual intervention. Use a diagram only when useful.

## 4. Requirements and acceptance criteria

| Requirement | Behavior | Acceptance criterion | Observable result |
|---|---|---|---|
| FNN-R01 | Pending | FNN-AC01 | Pending |

Cover failures and uncertainty as well as successful behavior. Acceptance criteria must be testable without claiming unexecuted tests passed.

## 5. Tools and technical decisions

Record each choice, rationale, alternatives, constraints, and verification status. Investigate permitted access and API availability before approving an integration. Distinguish tool availability from permission to use it for the intended purpose.

## 6. Technical design

Define components, responsibilities, boundaries, interfaces, and execution sequence. Label file paths and method signatures as existing or proposed. Reference necessary feature dependencies.

## 7. Data and persistence

Define inputs, outputs, validation, provenance, unknown/absent/failure distinctions, relationships, versioning, and transaction boundaries. Reference a shared data model rather than reproducing it. Explain compatibility and initialization implications; never imply ORM changes upgrade existing tables automatically.

## 8. Errors, limits, and recovery

Define budgets, timeouts, retry limits, cancellation, partial success, durable state, overlap behavior, and recovery or required intervention. Leave undecided numeric settings explicit rather than inventing approved values.

## 9. Security and privacy

Specify trusted/untrusted inputs, credentials, permissions, process boundaries, logging restrictions, external traffic, and allowed user actions.

## 10. Test plan

| Test | Requirement / criterion | Setup and action | Expected result | Execution status / evidence |
|---|---|---|---|---|
| FNN-T01 | FNN-R01 / FNN-AC01 | Pending | Pending | Not executed |

Cover normal, alternate, and error flows with synthetic/sanitized fixtures. Separate routine offline tests from explicitly authorized live checks. Add real evidence only after execution.

## 11. Implementation breakdown

### FNN-I01 — Increment title

- **Scope:** Pending.
- **Dependencies:** Pending.
- **Deliverables:** Pending.
- **Closure criteria:** Refer to relevant acceptance/test IDs.
- **Authorization:** Pending.

The local TODO links directly to the chosen increment. Split work into independently verifiable slices; do not copy this breakdown into every tracking document.

## 12. References

Link the feature index, dependencies, and existing shared documents using relative links. For external research, include the official URL, consultation date, relevant section, and what it establishes or leaves uncertain. Do not invent consulted sources.
