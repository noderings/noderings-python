# Changelog

All notable changes are documented here. The format follows
[Keep a Changelog](https://keepachangelog.com/en/1.1.0/) and the project uses
[Semantic Versioning](https://semver.org/).

## [Unreleased]

### Added

- Domain registration: the `domain_search`, `domain_order`, `registered_domain` and
  `domain_contact` services (`/v1/registrar/...`), regenerated from the API description. Domain
  orders are paid by card only; checkout needs `accept_terms_version` and `mit_consent`.
- `wait_for_domain_order` (sync and async) waits until a domain order is final.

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
