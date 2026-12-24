# Spec Delta

## Purpose

This capability provides a participant-driven mode-D session for one validated local experiment
bundle. It keeps the deterministic clarification core as the authority for candidate evaluation,
decisions, revisions, and persistence.

## ADDED Requirements

### Requirement: CORE_APP_0002.3

The system SHALL apply accept, reject, defer, and propose decisions from participant-entered text
without generating a participant answer automatically.

#### Scenario: SVC_CORE_APP_0002.3

- **WHEN** SVC_CORE_APP_0002.3 is run
- **THEN** it passes

### Requirement: CORE_APP_0003.1

The system SHALL persist the selected bundle identity, provider configuration metadata without
secrets, task-derived session state, participant basis text, provider usage metadata, and revisions
so the session can resume without the duplicate-removal demo fallback.

#### Scenario: SVC_CORE_APP_0003.1

- **WHEN** SVC_CORE_APP_0003.1 is run
- **THEN** it passes

### Requirement: CORE_APP_0004

The system SHALL start a live session only from an explicitly selected validated bundle and a fixed
configured provider, and SHALL reject missing provider configuration before creating a session.

#### Scenario: SVC_CORE_APP_0004

- **WHEN** SVC_CORE_APP_0004 is run
- **THEN** it passes

### Requirement: CORE_APP_0004.2

The system SHALL keep the developer card outside the agent projection and SHALL expose only the
existing allowlisted task projection to the provider prompt.

#### Scenario: SVC_CORE_APP_0004.2

- **WHEN** SVC_CORE_APP_0004.2 is run
- **THEN** it passes
