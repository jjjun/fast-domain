# Issue 092: 本番前 dependency audit の運用と pip 脆弱性対応

## ステータス

- **作成日**: 2026-04-25
- **完了日**: 2026-04-25
- **優先度**: 中
- **複雑度**: 低

## 実装結果

- `poetry run pip-audit` を再実行し、現在の検出結果を確認した。
- `poetry run python -m pip install --upgrade pip` を実行したが、現在の Poetry venv では `pip 26.0.1` が最新として扱われ、更新では解消できなかった。
- `poetry run pip-audit --desc` で `CVE-2026-3219` の説明と fix version が空であることを確認した。
- `poetry run pip-audit --ignore-vuln CVE-2026-3219` で、暫定 allowlist 適用時は non-local dependency vulnerability が残らないことを確認した。
- `docs/guides/dependency_audit.md` を追加し、standard audit、local path dependency skip の扱い、`CVE-2026-3219` の暫定 allowlist 条件、deployment image での再監査手順を明文化した。
- `docs/guides/production.md` と `docs/guides/README.md` から dependency audit guide へ導線を追加した。

## 検証

- `poetry run pip-audit`
- `poetry run pip-audit --desc`
- `poetry run pip-audit --ignore-vuln CVE-2026-3219`
- `git diff --check`

## 現在の監査結果

通常監査では、現在の実行環境の `pip` に既知脆弱性が検出される。

```text
Name Version ID            Fix Versions
---- ------- ------------- ------------
pip  26.0.1  CVE-2026-3219

fast-domain Dependency not found on PyPI and could not be audited: fast-domain (0.1.0)
repom       Dependency not found on PyPI and could not be audited: repom (0.1.0)
Found 1 known vulnerability in 1 package
```

`CVE-2026-3219` は、tar と ZIP の両方として識別される曖昧な archive を `pip` が扱う挙動に関するもの。2026-04-25 時点の `pip-audit --desc` では fix version が提示されていない。

## 判定

現時点では依存更新による完全解消はできないため、以下の条件付きで一時 allowlist とする。

- deployment image が runtime に untrusted archive を `pip install` しない。
- build input は pinned dependency または trusted package index から取得する。
- release 前に non-allowlisted の `poetry run pip-audit` 結果を確認する。
- `pip-audit` が fixed `pip` version を提示したら、allowlist を削除して `pip` を更新する。
- `fast-domain` と local path dependency の `repom` は pip-audit skip として扱い、別途コードレビューとテストの対象にする。

## 問題説明

2026-04-25 時点で `poetry run pip-audit` を実行したところ、アプリ依存本体ではなく現在の実行環境の `pip` に既知脆弱性が検出された。

`pyproject.toml` 上の主要依存は Issue #078 で更新済みだが、deployment image / virtualenv に含まれる tooling dependency も本番前チェック対象に含める必要がある。

## 影響

- build image や runtime image に vulnerable `pip` が残る。
- `fast-domain` と local path dependency の `repom` は PyPI audit では検査されないため、コード監査・依存監査の境界が曖昧になる。
- consumer package 側で同じ lock / image を使う場合、本番 security gate が不安定になる。

## 完了基準

- `poetry run pip-audit` で既知脆弱性が検出されない、または明示 allowlist に理由が記録されている。
- deployment image の `pip` が vulnerable version ではない、または固定版が存在しないことと暫定 allowlist 条件が記録されている。
- local path dependency の audit 境界が docs に記載されている。

## 関連ドキュメント

- [Dependency Audit Guide](../../guides/dependency_audit.md)
- [Production Guide](../../guides/production.md)
- [Issue #078: Dependabot 脆弱性対応](../completed/078_dependabot_vulnerability_remediation.md)
