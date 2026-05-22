# Issue: Dependabot idna alert remains open for deleted poetry.lock

## ステータス
- **作成日**: 2026-05-22
- **優先度**: 中
- **複雑度**: 低

## 問題説明

`main` への push 時に GitHub から次の Dependabot 警告が表示された。

```text
GitHub found 1 vulnerability on jjjun/fast-domain's default branch (1 moderate).
https://github.com/jjjun/fast-domain/security/dependabot/26
```

GitHub API で alert #26 を確認したところ、内容は以下だった。

- state: `open`
- package: `idna`
- ecosystem: `pip`
- manifest: `poetry.lock`
- scope: `runtime`
- severity: `medium`
- GHSA: `GHSA-65pc-fj4g-8rjx`
- CVE: `CVE-2026-45409`
- summary: `Internationalized Domain Names in Applications (IDNA): Specially crafted inputs to idna.encode() can bypass CVE-2024-3651 fix`
- vulnerable range: `< 3.15`
- patched version: `3.15`
- created_at: `2026-05-20T04:51:03Z`
- fixed_at: `null`

一方、現在の `main` には `poetry.lock` が存在しない。
`poetry.lock` は `1b613affc395f9876c078bbfa6fc6daedbeeae95`
（`Migrate package management to uv`）で削除済み。
削除前の `poetry.lock` には `idna 3.13` が含まれていた。

現在の lock 状態では、`uv.lock` と `submod/repom/uv.lock` のどちらも
`idna 3.15` を解決している。

## 期待される動作

GitHub Dependabot alert #26 が、現行 default branch の dependency graph と一致して
解消済みになる。

少なくとも、現行 `main` の有効な manifest に `idna < 3.15` が残っていないことを確認し、
GitHub 側の stale alert であれば dismiss する。

## 調査メモ

確認済み:

```powershell
Invoke-RestMethod https://api.github.com/repos/jjjun/fast-domain/dependabot/alerts/26
```

認証付き GitHub API では alert #26 の詳細取得に成功した。
認証なしでは `Requires authentication` で取得できない。

```powershell
uv run pip-audit --progress-spinner off
```

fast-domain の現在の Python 環境では、`basekit` / `fast-domain` / `repom` が PyPI
未公開のため audit skip されたが、既知脆弱性は検出されなかった。

```powershell
Select-String -Path uv.lock -Pattern 'name = "idna"' -Context 0,2
Select-String -Path submod\repom\uv.lock -Pattern 'name = "idna"' -Context 0,2
```

どちらも `idna 3.15` を確認した。

2026-05-22 追加確認:

- `poetry.lock` は現行 workspace に存在しない。
- `uv.lock` の `idna` は `3.15`。
- `submod/repom/uv.lock` の `idna` は `3.15`。
- `uv run pip-audit --progress-spinner off` は local path package
  (`basekit` / `fast-domain` / `repom`) を skip し、既知脆弱性なし。
- `uv lock --check` は root / `submod/repom` の両方で成功。
- unauthenticated GitHub REST API は Dependabot alert #26 に `Requires authentication`
  を返す。
- Codex in-app browser は GitHub 未ログイン状態のため、alert UI は 404/sign-in
  となり、alert の dismiss 操作は未実施。
- GitHub Docs 上、`dependabot.yml` は optional だが、uv は
  `package-ecosystem: "uv"` で Dependabot version update 対象にできる。
  root と `submod/repom` の uv manifest を明示するため
  `.github/dependabot.yml` を追加した。

## 実装計画

1. GitHub の dependency graph が `poetry.lock` 削除後の `main` を再スキャンしているか確認する。
2. alert #26 がまだ open の場合、GitHub UI/API で stale alert として dismiss できるか確認する。
3. 必要であれば Dependabot 設定を追加し、uv 移行後の監査対象を明確化する。
4. `pip-audit` と lockfile 確認結果を再確認し、現行 manifest に `idna < 3.15` がないことを記録する。

## 完了基準

- Dependabot alert #26 が `fixed` または stale と判断して `dismissed` になっている。
- `uv.lock` と `submod/repom/uv.lock` の `idna` が `3.15` 以上であることを確認済み。
- push 時に同じ `idna < 3.15` 警告が再表示されない、または GitHub 側の stale alert として扱う判断が記録されている。

## 関連ドキュメント

- [Dependency Audit Guide](../../guides/dependency_audit.md)
- [Issue #078: Dependabot 脆弱性対応（7パッケージ・9件）](../completed/078_dependabot_vulnerability_remediation.md)
- [Issue #092: dependency_audit_before_production](../completed/092_dependency_audit_before_production.md)
- [GitHub Dependabot alert #26](https://github.com/jjjun/fast-domain/security/dependabot/26)
