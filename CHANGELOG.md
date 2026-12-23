# Changelog

All notable changes to Iris. Versions follow [semantic versioning](https://semver.org).

## [0.1.0] - 2026-12-23
### Added
- Validated configuration with safe defaults (₹0 spending limit, presence modes, app allow-list).
- SQLite store (WAL) with an append-only audit log.
- Durable memory: remember, correct (supersedes older records), history, forget (soft delete), export.
- Task state machine with idempotency keys and crash recovery.
- Guardian: action risk levels, untrusted sources limited to reads, approvals bound to exact parameters with expiry,
  spend cap that approval cannot override, emergency stop and resume.
