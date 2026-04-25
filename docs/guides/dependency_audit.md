# Dependency Audit Guide

Run dependency audits before production releases and before building deployment
images.

## Standard Audit

Use the Poetry environment that will be used for release validation:

```powershell
poetry run pip-audit
```

This audits installed distributions in the current Poetry virtualenv. Local path
packages such as `fast-domain` and `repom` may be skipped because they are not
published PyPI distributions. Treat those skips as expected audit boundaries,
not as proof that the local code was reviewed.

## Current Temporary Allowlist

As of 2026-04-25, the current virtualenv reports:

```text
pip 26.0.1 CVE-2026-3219
```

`pip-audit --desc` reports no fixed version for this CVE. The issue concerns
ambiguous archives that identify as both tar and ZIP files. Until a fixed `pip`
version is available, the release gate may use this temporary allowlist:

```powershell
poetry run pip-audit --ignore-vuln CVE-2026-3219
```

This allowlist is only acceptable when:

- the deployment image does not install untrusted archives at runtime
- build inputs are pinned or fetched from trusted package indexes
- the non-allowlisted `poetry run pip-audit` result is reviewed before release
- the allowlist is removed as soon as `pip-audit` reports a fixed `pip` version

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

If the image still reports `CVE-2026-3219` and no fixed version is available,
apply the same temporary allowlist decision with the image-specific evidence.

## CI Policy

Recommended policy:

- fail CI for all non-allowlisted vulnerabilities
- require a short reason and review date for every allowlisted vulnerability
- keep local path packages under normal code review and test coverage
- run the audit again in the consumer project lock/image, not only in fast-domain
