# Security policy

## Reporting a vulnerability

Please do not open a public issue for security problems. Report them privately, either:

- on GitHub: **Security → Report a vulnerability** in
  [noderings/noderings-python](https://github.com/noderings/noderings-python/security/advisories/new), or
- by email to **partners@noderings.com**,

with a description, steps to reproduce and the SDK version.

What happens next:

1. We acknowledge your report within **3 working days**.
2. We confirm the problem and tell you our assessment and planned fix within **10 working days**.
3. We fix it and release a new version, normally within **90 days** of your report, sooner for
   serious issues. We keep you updated along the way.
4. We publish a GitHub security advisory with the release and credit you, unless you ask us not
   to. Please keep the details private until then (coordinated disclosure).

## Supported versions

Security fixes are made for the latest minor release.

## Handling credentials

The SDK sends your token only to the base URL you configure (`https://api.noderings.com` by
default), in the `Authorization` header. It never logs tokens or request and response bodies.
Use a service account with only the permissions your program needs.
