# Tasks

## 1. Workspace and distribution boundaries

- [x] 1.1 Add the `experiments` uv workspace member and separate Hatchling project metadata.
- [x] 1.2 Move the task contract and research CLI into the research namespace and remove root wheel
      `force-include`.
- [x] 1.3 Move Harbor adapters and the synthetic smoke script under the research package tree.
- [x] 1.4 Build both wheels and sdists, inspect contents and `METADATA`, and verify no research
      files enter the application artifacts.
- [x] 1.5 Install application and research artifacts in separate clean environments outside the
      checkout.

## 2. Live runtime seam

- [x] 2.1 Replace task-aware application live state with a generic context-based application
      runtime.
- [x] 2.2 Move task projection and `LiveExperimentSession` orchestration into the research package.
- [x] 2.3 Remove the root `experiment` command and add `ic-experiment run` with the preserved
      provider and strategy arguments.
- [x] 2.4 Keep hidden agent context out of participant rendering and durable metadata.
- [x] 2.5 Add a legacy snapshot fixture and verify task, mode, strategy, provider identity, usage,
      and revision restoration.

## 3. Tests, traceability, and CI

- [x] 3.1 Move research tests and synthetic fixtures to `experiments/tests` and keep root tests
      application-only.
- [x] 3.2 Add the package-boundary requirement `CORE_APP_0006` and SVC `SVC_CORE_APP_0006`.
- [x] 3.3 Add artifact boundary and clean-install acceptance tests for both distributions.
- [x] 3.4 Run application and research test suites from the repository checks and CI.
- [x] 3.5 Add requirement and SVC annotations to the package-boundary acceptance test.

## 4. Documentation and migration

- [x] 4.1 Add the current package split design and command migration to this OpenSpec change.
- [x] 4.2 Update current application and research installation, CLI, architecture, and test
      documentation.
- [x] 4.3 Update project scripts and CI path filters without changing historical KT-03/KT-04
      artifacts.

## 5. Verification and limits

- [x] 5.1 Run focused application and research tests, lint, type checks, and package builds for the
      current slice.
- [x] 5.2 Run the full repository checks after CI and documentation changes.
- [x] 5.3 Record unresolved external limitations and confirm that no KT-03/KT-04/KT-05 scientific
      gate is closed by this refactor.
