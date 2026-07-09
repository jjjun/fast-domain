# Dependency Audit Guide

Run dependency audits before production releases and before building deployment
images. The project lock is `uv.lock`; keep audits tied to the uv-managed
environment and the exported uv resolution.

## Standard Audit

Use the uv environment that will be used for release validation:

```powershell
uv run pip-audit
```

This audits installed distributions in the current uv-managed environment. Local
path packages such as `fast-domain`, `basekit`, and `repom` may be skipped
because they are not published PyPI distributions. Treat those skips as expected
audit boundaries, not as proof that the local code was reviewed.

## Full Lock Audit

Also audit the full uv resolution so optional dependencies and development
dependencies are covered by the same gate:

```powershell
uv export --all-extras --dev --format requirements-txt --no-hashes `
  --output-file requirements-audit.txt
uv run pip-audit -r requirements-audit.txt
```

Do not commit `requirements-audit.txt`; it is a temporary audit artifact.

This is a local cross-check only. `pip-audit -r` builds an isolated venv and
runs `ensurepip`, which fails on uv's standalone CPython in CI (exit 127). CI
therefore audits the installed environment instead: after
`uv sync --all-extras --dev --locked` every extra, dev, and transitive
dependency is installed, so `uv run pip-audit` covers the same resolution
without the isolated-venv build.

## Current Allowlist

There is no standing vulnerability allowlist. If an allowlist is needed, record
the vulnerability ID, reason, review date, and removal condition in this guide,
then remove the entry as soon as a fixed version is available in `uv.lock`.

## Deployment Image Check

Also audit the deployment image or final runtime virtualenv. A clean development
venv does not prove the production image is clean.

Minimum checks:

```powershell
python -m pip --version
python -m pip install --upgrade pip
python -m pip install pip-audit
python -m pip_audit
```

If the image reports a vulnerability that is not present in the development
environment audit, resolve the image-specific dependency drift or record a
temporary allowlist entry with the image-specific evidence.

## CI Policy

`.github/workflows/dependency-audit.yml` runs the installed-environment audit
(`uv sync --all-extras --dev --locked` then `uv run pip-audit`) on relevant
dependency file changes, weekly, and on manual dispatch. The full-lock export
audit above is a local-only cross-check (see the note in Full Lock Audit).

Required policy:

- fail CI for all non-allowlisted vulnerabilities
- require a short reason and review date for every allowlisted vulnerability
- keep local path packages under normal code review and test coverage
- run the audit again in the consumer project lock/image, not only in fast-domain

Dependabot is configured in `.github/dependabot.yml` for the `uv` package
ecosystem so alerts and version update pull requests are based on the active uv
manifest and lock.
