# Changelog

All notable changes are documented here. The format follows
[Keep a Changelog](https://keepachangelog.com/en/1.1.0/) and the project uses
[Semantic Versioning](https://semver.org/).

## [Unreleased]

## [0.1.0]

### Added

- Typed sync (`NodeRings`) and asyncio (`AsyncNodeRings`) clients for the whole public NodeRings
  API: 485 operations in 69 services, generated from the API description, with pydantic models,
  forward-compatible enums, timestamps and 64-bit numbers.
- Retries for rate limits and, where safe, for gateway and availability errors; error classes by
  HTTP status; automatic idempotency keys on creates; `..._all` iterators for every paged list;
  wait helpers for virtual machines; `client.request` for raw calls.

[Unreleased]: https://github.com/noderings/noderings-python/compare/v0.1.0...HEAD
[0.1.0]: https://github.com/noderings/noderings-python/releases/tag/v0.1.0
