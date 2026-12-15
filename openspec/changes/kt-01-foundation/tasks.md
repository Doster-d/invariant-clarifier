# Tasks

## 1. Requirements and planning records

- [x] 1.1 Add `CORE_0001`-`CORE_0006` and `SVC_CORE_0001`-`SVC_CORE_0006` to the reqstool
  system registry and core filters.
- [x] 1.2 Create the OpenSpec proposal, capability specs, and design for KT-01.
- [x] 1.3 Record and verify the architecture decision in SpecMgr.

## 2. Architecture and contract artifacts

- [x] 2.1 Create the first SAD with component boundaries, artifact ownership, lifecycle boundaries,
  G1/G2 conditions, and deferred decisions.
- [x] 2.2 Create the first-increment contract document with candidate, observation, verdict,
  selection, response, approval, and persistence semantics.
- [x] 2.3 Add the KT-01 control scenario for duplicate removal and the expected accept, reject,
  and defer outcomes.
- [x] 2.4 Record the KT-02 implementation handoff: implementation functions must receive
  `@Requirements` decorators for `CORE_0001`-`CORE_0006`, and tests must receive `@SVCs`
  decorators for `SVC_CORE_0001`-`SVC_CORE_0006`.

## 3. Normative and research documents

- [x] 3.1 Update the SRS for re-connection to an Invariant-initialized project, agent action on
  behalf of the user, source and basis preservation, and the G1/G2 wording.
- [x] 3.2 Update the individual plan and ROADMAP to link the KT-01 artifacts and preserve the
  Python 3.14 compatibility decision as a later migration task.
- [x] 3.3 Update the experiment protocol with the common A-D output format and the scope boundary
  for CEL, hidden observations, incomplete sets, and fail-to-pass.

## 4. Product documentation site

- [x] 4.1 Create a documentation product manifest that marks implemented, planned, absent, and
  unknown capabilities from repository evidence.
- [x] 4.2 Create a safe `docs-site/` navigation tree for the architecture and developer baseline.
  Do not publish the repository-wide `docs/` directory.
- [x] 4.3 Add the Zensical configuration and local styling without adding a GitHub Pages workflow.
- [x] 4.4 Add the initial architecture, quickstart, development, states, glossary, and KT-01
  status pages.
- [x] 4.5 Record documentation review status and unresolved unknowns. Run the planner and scaffold
  checks.

## 5. Issue response drafts

- [x] 5.1 Prepare ready-to-paste response drafts for Issues #2-#7 with completed work, evidence,
  remaining checks, and next actions.
- [x] 5.2 Keep external Issue publication and milestone status changes outside this repository
  change.

## 6. Verification and atomic commits

- [x] 6.1 Validate reqstool YAML and record the expected incomplete implementation status.
- [x] 6.2 Validate OpenSpec with `openspec validate --all --strict`.
- [x] 6.3 Run focused Markdown, documentation-plan, and existing repository checks that cover
  changed artifacts.
- [x] 6.4 Review the diff and keep atomic commit boundaries: requirements/contracts, normative
  documents, product documentation, and issue response drafts.
