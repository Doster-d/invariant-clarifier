# Experiment task format

## ADDED Requirements

### Requirement: Offline experiment bundle contract

The preparation tool SHALL validate task bundles against contract version 1.0 before producing
role-specific projections.

#### Scenario: Explicit agent projection

- **WHEN** a curator projects a valid bundle for the agent
- **THEN** only explicitly permitted files appear in a new output directory

#### Scenario: Rejected inconsistent bundle

- **WHEN** a bundle omits a required item, breaks a reference, or violates the integrity or path rules
- **THEN** the command fails without releasing a projection

#### Scenario: Separate role projections

- **WHEN** a curator projects a valid bundle for a developer or an evaluator
- **THEN** the developer receives only the shared C/D card and the evaluator receives the verified bundle

#### Scenario: SWE-Clar method check outside the experimental sample

- **WHEN** a curator supplies a `method-check` bundle from SWE-Clar
- **THEN** the tool requires a matching `source/swe-clar.json` provenance record and does not
  admit it as a SWT-Bench task in the pilot or main series
