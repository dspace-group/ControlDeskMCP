# Changelog

All notable changes to ControlDesk MCP Server are documented in this file.

The format is based on [Keep a Changelog](https://keepachangelog.com/en/1.1.0/),
and this project adheres to [Semantic Versioning](https://semver.org/spec/v2.0.0.html).

## [Unreleased]

### Added

- Governance and contribution guidance for external collaboration.

### Changed

- `SERVER_VERSION` overrides must be valid semantic versions; invalid values
  stop server startup.

### Fixed

- MCP initialization and modern discovery now advertise the configured server
  version consistently with the server-info resource.
- Unknown tool names now return a JSON-RPC invalid-parameters error instead of
  an execution error.
- Unknown outer tool arguments are rejected before execution and disallowed in
  the published input schemas, preventing misplaced preview flags from being
  silently ignored.
- Invalid tool arguments now return a machine-readable `INVALID_ARGUMENT`
  envelope without including rejected values.
- Domain failures now return directly parseable JSON error envelopes without
  an SDK text prefix.
- Unexpected tool failures now report a non-retryable
  `TOOL_OUTCOME_UNKNOWN` error instead of an unstructured SDK message.
- Layout failure and project-COM/STA diagnostic logs no longer include
  caller-supplied names, paths, or exception messages.

## [0.1.0] - 2026-07-27

### Added

- Initial ControlDesk MCP Server release.
- MCP tools for ControlDesk application, project, platform, measurement,
  calibration, variable, instrument, layout, recorder, and bus operations.
