# Dependency Audit Guide

Run dependency audits before production releases and before building deployment
images. The project lock is `uv.lock`; keep audits tied to the uv-managed
environment and the exported uv resolution.

## Standard Audit

Use the uv environment that will be used for release validation:

```powershell
uv run pip-audit
```

This audits installed distributions in the current uv-managed environment.
Packages that are not published on PyPI, including `fast-domain`, `basekit`
(installed from a Git source pinned to a commit in `uv.lock`), and `repom`, may
be skipped. Treat those skips as expected audit boundaries, not as proof that
the local code was reviewed.

## Full Lock Audit

Also audit the full uv resolution so optional dependencies and development
dependencies are covered by the same gate:

```powershell
uv export --all-extras --dev --format requirements-txt --no-hashes `
  --output-file requirements-audit.txt
(Get-Content requirements-audit.txt) -replace ' *;.*', '' `
  | Set-Content requirements-audit.txt -Encoding utf8
uv run pip-audit -r requirements-audit.txt --no-deps --disable-pip
```

Do not commit `requirements-audit.txt`; it is a temporary audit artifact. CI
does the same three steps with `sed -i 's/ *;.*//'` in place of the PowerShell
replace.

All three parts matter, and two of them exist because of failures that a local
run cannot reveal.

`--disable-pip` is what avoids the throwaway virtualenv that `pip-audit -r`
builds to resolve requirements. A uv-provided CPython has no `ensurepip`, so
without it the command dies with exit status 127 before auditing anything.
`--no-deps` alone does not avoid this; it only satisfies the precondition that
`--disable-pip` enforces. The export is already the full `uv.lock` resolution,
so skipping resolution costs no coverage.

Stripping environment markers is what keeps platform-gated packages in scope.
pip-audit evaluates each requirement's marker against the running environment
and silently drops non-matching entries; they are not even listed as skipped.
Auditing this export unstripped on Linux discards every `sys_platform == 'win32'`
package, which is precisely the coverage the full-lock audit adds over the
installed-environment audit. If `uv.lock` ever pins one package to different
versions per platform, stripping makes pip-audit fail with a
duplicate-requirements error rather than audit the wrong version.

Neither failure reproduces on a Windows developer machine: `ensurepip` is
present, and `win32` markers evaluate true. fast-domain#295 landed a wrong fix
for each in turn, both of which passed local verification. Confirm this command
against a CI run, not only locally, and check the audited count in the workflow
log rather than assuming it.

CI runs both this full-lock audit and the installed-environment audit after
`uv sync --all-extras --dev --locked`.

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

`.github/workflows/dependency-audit.yml` runs both the installed-environment
audit and the full-lock export audit on relevant dependency file changes,
weekly, and on manual dispatch.

Required policy:

- fail CI for all non-allowlisted vulnerabilities
- require a short reason and review date for every allowlisted vulnerability
- keep local path packages under normal code review and test coverage
- run the audit again in the consumer project lock/image, not only in fast-domain

Dependabot is configured in `.github/dependabot.yml` for the `uv` package
ecosystem so alerts and version update pull requests are based on the active uv
manifest and lock.

GitHub Actions are also configured for weekly Dependabot updates so pinned
action commit SHAs stay current. The shared `.claude/settings.json` does not
allow unattended Dependabot alert dismissal. Operators who want to dismiss
stale alerts without a prompt can add this repository-scoped rule to their own
untracked `.claude/settings.local.json`:

```json
{
  "permissions": {
    "allow": [
      "Bash(gh api -X PATCH repos/jjjun/fast-domain/dependabot/alerts/*)"
    ]
  }
}
```
