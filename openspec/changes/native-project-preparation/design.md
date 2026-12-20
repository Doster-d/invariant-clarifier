# Design

## Context

The local service evaluates CEL and can commit JSON projections. The application
trusts caller-supplied preparation flags on that path. The target architecture
requires native project files and technically ready checks before G2.

## Goals / Non-Goals

- Verify one approved synthetic change using the actual project tools and files.
- Keep Reqstool as the sole normative requirement and SVC registry.
- Keep generated Python out of the state-owning service process.
- Do not design a generic shell executor, a second normative store, or a release path.

## Decisions

### Native artifact authority

Validate the native Reqstool registry before exporting it without filters or
ID selectors. Read fully qualified identities and external revisions from that
same snapshot. Effective automated SVCs linked to the root requirement gate
preparation; draft and non-automated cases do not. Lifecycle is not proof of
approval. The accepted SpecMgr decision must name the QA, OpenSpec change,
exact qualified requirement and case revisions, and the approved local rule
fingerprint. The links in the OpenSpec tasks must resolve to the source files
used by the validated Reqstool export. The target project owns those sources,
CEL and pytest. Unchanged authority files participate in validation and
restart checks without being staged or rewritten.

### Preparation evidence

Declare required case-to-test bindings before running pytest. The runner must
show collection and completion of setup, call, and teardown for every required
node. A known mismatch from a definite CEL `F` may count as prepared. It must
not count as a passing acceptance result. Missing tests, unclassified red,
failed setup or teardown, and CEL `ERROR`, `U`, or `NA` block preparation.
Observe the actual collected pytest paths. Reject a result from another
checkout even when both checkouts expose the same node IDs. The trusted local
runner provides a disposable snapshot of the approved Git baseline.

### Commit and G2

Record the base revision, allowed artifact paths, and approved intent before
changing native files. Use the existing service journal and Git boundary to
commit only that operation's paths. Verify the exact file bytes and requirement
revisions evaluated by the validators and runner before granting G2. Preserve
unrelated index and worktree entries. Do not copy failed native-mode requests to
the JSON projection fallback. Revalidate the authorized commit after restart.
Native preparation is a trusted local operation, not a free-form MCP tool.
Select native mode before preparation to prevent the demo gate from accepting
caller-reported checks for that session.

## Risks / Trade-offs

- A report can be structurally valid but not match the files. Bind reports to
  the exact baseline, test files, CEL expressions, and approved artifact scope.
- Generated Python can access its execution environment. Run it externally in
  the authorized test environment with explicit input and resource limits.
- Native tools have separate formats and update rules. Validate with the
  installed version of each tool rather than parsing loosely equivalent prose.
