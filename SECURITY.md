# Security policy

## Reporting a vulnerability

Report it privately: open the repository's **Security** tab and choose
**Report a vulnerability**
([direct link](https://github.com/thejesh23/sigdrift/security/advisories/new)).
Please don't open a public issue for it.

Fixes are released as a new patch version and announced in a GitHub
security advisory.

## Supported versions

Only the latest release gets security fixes. Upgrading within 1.x is meant to
be safe: see [Compatibility](docs/reference.md#compatibility).

## What sigdrift runs

sigdrift imports every module the docs name, to read the real signatures.
Importing runs that module's import-time code, exactly as the project's tests
do, so run sigdrift where you would run the tests. Nothing it documents is
called. Modules with side effects can be listed in `skip-modules`.

That import is expected behaviour, not a vulnerability. Reports are welcome
for anything that runs code the docs did not name, reads or writes files
outside the paths and settings given, or lets action inputs run commands.
