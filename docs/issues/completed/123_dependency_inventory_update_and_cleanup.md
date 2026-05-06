# Issue: dependency inventory update and cleanup

## ステータス

- **作成日**: 2026-05-06
- **完了日**: 2026-05-06
- **優先度**: 中
- **複雑度**: 中

## 問題説明

fast-domain の依存パッケージに更新可能なもの、不要な direct
dependency、Poetry 2 系で警告になる metadata 定義、非推奨または移行候補の
password hashing stack が残っていた。

## 対応内容

- `python-jose` を direct dependency から削除した。現行 JWT 実装は
  `PyJWT` / `cryptography` を使っており、`src/` / `tests/` に `jose`
  import は存在しない。
- dev group 側の重複 `httpx` 定義を削除し、runtime で使う main
  dependency のみを残した。
- `arq` を optional main dependency として宣言し、`fast-domain[arq]`
  extra が `poetry check --lock` で通るようにした。
- 更新可能な runtime / dev packages を更新した。
- Poetry metadata を PEP 621 形式へ移し、`[project]`,
  `[project.optional-dependencies]`, `[project.scripts]` を使う形にした。
- password hashing を `passlib` / `CryptContext` から FastAPI Users の現行
  `pwdlib` ベースへ移行した。
- 既存の passlib 生成 bcrypt / argon2 hash を検証できることを固定ハッシュの
  regression test で確認した。
- `passlib` と direct `bcrypt` を dependency から削除した。`bcrypt 5.0.0`
  は `pwdlib` 経由で解決される。
- mine-py 向けの downstream memo を
  [Proposal #014](../../proposals/014_mine_py_dependency_update_notes.md) に
  残した。
- `submod/repom` 側の残件は fast-domain 内部変更ではなく、別 package の
  dependency refresh として
  [Proposal #015](../../proposals/015_repom_dependency_update_notes.md) に分離した。

## 更新後の主な package

- `fastapi 0.136.1`
- `starlette 1.0.0`
- `uvicorn 0.46.0`
- `httpx 0.28.1`
- `invoke 3.0.3`
- `arq 0.28.0`
- `asyncpg 0.31.0`
- `argon2-cffi 25.1.0`
- `bcrypt 5.0.0`
- `psutil 7.2.2`
- `python-multipart 0.0.27`
- `pytest-cov 7.1.0`

## 検証

- `poetry check --lock`: pass
- `poetry show --outdated --top-level`: no output
- `poetry run pip-audit`: no known vulnerabilities found
- `poetry run pytest --no-cov`: `997 passed, 11 skipped`
- `FAST_DOMAIN_SERVER_PORT=49156 PYTHONIOENCODING=utf-8 poetry run e2e --base-url http://127.0.0.1:49156 youtube --sample-index 2`: pass
- `FAST_DOMAIN_SERVER_PORT=49157 PYTHONIOENCODING=utf-8 poetry run e2e --base-url http://127.0.0.1:49157 video --cases all`: pass

## 完了基準

- `poetry check --lock` が warning/error なしで通る。
- `poetry run pip-audit` に known vulnerability が残らない。
- `poetry show --outdated --top-level` に更新可能な top-level package が残らない。
- 不要な direct dependency が削除されている。
- password hash 互換性を保ったまま `passlib` 依存が外れている。
- Unit / integration / runtime E2E が通っている。

## 関連ドキュメント

- [Dependency Audit Guide](../../guides/dependency_audit.md)
- [Testing Guide](../../guides/testing/README.md)
- [Assets Testing](../../guides/testing/assets_testing.md)
- [Auth Guide](../../guides/auth/README.md)
- [Invoke Guide](../../guides/invoke/README.md)
- [Arq Guide](../../guides/arq/README.md)
- [FastAPI Users password hash docs](https://fastapi-users.github.io/fastapi-users/latest/configuration/password-hash/)
- [passlib PyPI](https://pypi.org/project/passlib/)
