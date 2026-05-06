# Issue: dependency inventory update and cleanup

## ステータス
- **作成日**: 2026-05-06
- **優先度**: 中
- **複雑度**: 中

## 問題説明
2026-05-06 時点の依存関係調査で、更新可能な package、脆弱性監査で検出される tooling package、削除・整理候補、Poetry 定義上の不整合が見つかった。

この issue は調査だけで起票する。依存更新・削除・移行は別作業として、機能別に小さく進める。

## 調査結果

## 実装ログ

### 2026-05-06

- `python-jose` を direct dependency から削除した。現行 JWT 実装は `PyJWT` / `cryptography` を使っており、`jose` import は `src/` / `tests/` に存在しない。
- dev group 側の `httpx` 重複定義を削除した。runtime scripts/services が使うため main dependency は維持した。
- `arq` を optional main dependency に追加し、`fast-domain[arq]` extra の `poetry check --lock` error を解消した。dev/test 用には dev group の `arq` も維持した。
- `pip` を 26.1.1 に更新し、`poetry run pip-audit` は known vulnerability なしになった。
- 更新した主な package:
  - `fastapi 0.136.1`
  - `starlette 1.0.0`
  - `uvicorn 0.46.0`
  - `httpx 0.28.1`
  - `invoke 3.0.3`
  - `arq 0.28.0`
  - `asyncpg 0.31.0`
  - `argon2-cffi 25.1.0`
  - `psutil 7.2.2`
  - `python-multipart 0.0.27`
  - `pytest-cov 7.1.0`
- `bcrypt` は `passlib 1.7.4` 互換リスクのため 4.x 維持とした。`poetry show --outdated --top-level` の残件は `bcrypt 4.3.0 -> 5.0.0` のみ。
- Poetry 2 metadata deprecation warnings は残っている。PEP 621 移行は package metadata の広い変更になるため、今回の dependency refresh からは分離する。
- mine-py 向けの downstream memo を [Proposal #014](../../proposals/014_mine_py_dependency_update_notes.md) に作成した。
- Runtime E2E で YouTube purge の Windows file lock を検出したため、[Issue #124](./124_youtube_e2e_windows_purge_file_lock.md) に分離した。

### 検証

- `poetry check --lock`: error なし。Poetry 2 metadata deprecation warning は残存。
- `poetry run pip-audit`: known vulnerability なし。local path package の `fast-domain` / `repom` は skip。
- Focused unit tests: `182 passed, 1 skipped`
- Focused integration tests: `100 passed`
- Full pytest: `990 passed, 12 skipped`
- Runtime E2E:
  - `poetry run e2e all`: default `8112` が Windows excluded port range のため起動失敗。
  - `FAST_DOMAIN_SERVER_PORT=49152 PYTHONIOENCODING=utf-8 poetry run e2e --base-url http://127.0.0.1:49152 all`: video E2E は完了、YouTube E2E は purge step で Windows file lock により失敗。
  - `FAST_DOMAIN_SERVER_PORT=49153 PYTHONIOENCODING=utf-8 poetry run e2e --base-url http://127.0.0.1:49153 youtube --sample-index 2 --skip-purge`: 完了。

### fast-domain の更新候補

`poetry show --outdated --top-level` で以下を確認した。

| package | current | latest | 備考 |
| --- | ---: | ---: | --- |
| argon2-cffi | 23.1.0 | 25.1.0 | auth hash 周辺の検証が必要 |
| arq | 0.26.3 | 0.28.0 | worker / cron / Redis integration の検証が必要 |
| asyncpg | 0.30.0 | 0.31.0 | DB integration の検証が必要 |
| bcrypt | 4.1.2 | 5.0.0 | passlib 併用時の互換性確認が必要 |
| fakeredis | 2.34.1 | 2.35.1 | dev/test |
| fastapi | 0.135.1 | 0.136.1 | Starlette と API route tests の確認が必要 |
| fastapi-users | 15.0.4 | 15.0.5 | auth integration の確認が必要 |
| httpx | 0.27.2 | 0.28.1 | tests と E2E scripts で利用 |
| invoke | 2.2.1 | 3.0.3 | invoke loader/executor/task tests の確認が必要 |
| playwright | 1.58.0 | 1.59.0 | screenshot runtime の確認が必要 |
| psutil | 6.1.1 | 7.2.2 | invoke process inspection 周辺 |
| psycopg | 3.3.3 | 3.3.4 | PostgreSQL integration |
| pytest-cov | 6.3.0 | 7.1.0 | dev/test |
| python-multipart | 0.0.26 | 0.0.27 | File/Form/OAuth2 login 周辺 |
| starlette | 0.49.3 | 1.0.0 | FastAPI compatibility を先に確認 |
| uvicorn | 0.34.3 | 0.46.0 | server entrypoint / reload 周辺 |

`poetry update --dry-run` では、現行 constraints のままでも `pip 26.0.1 -> 26.1.1`、`fastapi 0.135.1 -> 0.135.4`、`fastapi-users 15.0.4 -> 15.0.5`、`playwright 1.58.0 -> 1.59.0`、`psycopg 3.3.3 -> 3.3.4` など 31 件の更新が解決可能だった。

### submod/repom の更新候補

`submod/repom` でも `poetry show --outdated --top-level` を実行し、以下を確認した。

| package | current | latest | 備考 |
| --- | ---: | ---: | --- |
| aiosqlite | 0.20.0 | 0.22.1 | constraint 更新が必要 |
| asyncpg | 0.30.0 | 0.31.0 | constraint 更新が必要 |
| fastapi | 0.127.1 | 0.136.1 | constraint 更新が必要 |
| psycopg | 3.3.3 | 3.3.4 | optional postgres |
| pydantic | 2.12.5 | 2.13.3 | schema generation tests |
| pytest | 8.4.2 | 9.0.3 | dev/test |
| pytest-asyncio | 0.24.0 | 1.3.0 | constraint 更新が必要 |
| pytest-sqlalchemy | 0.2.1 | 0.3.0 | dev/test |
| python-dotenv | 1.2.1 | 1.2.2 | config hook |
| redis | 5.3.1 | 7.4.0 | optional redis、constraint 更新が必要 |
| requests | 2.32.5 | 2.33.1 | constraint 更新が必要 |
| sqlalchemy | 2.0.46 | 2.0.49 | repository core |

### 脆弱性監査

`poetry run pip-audit` で現在の Poetry venv の `pip 26.0.1` に以下が検出された。

```text
pip 26.0.1 CVE-2026-3219
pip 26.0.1 CVE-2026-6357 Fix Versions: 26.1
```

`fast-domain` と local path dependency の `repom` は PyPI distribution ではないため skip された。これは `docs/guides/dependency_audit.md` の想定どおり、local package は別途 code review / tests の対象にする。

### 削除・整理候補

- `python-jose` は `pyproject.toml` に直接依存としてあるが、`src/` と `tests/` では `jose` import が見つからない。現行 auth JWT 実装は `jwt` / `cryptography` を使っており、`PyJWT` は `fastapi-users` からも入っているため、削除候補。
- `httpx` は main と dev group の両方に直接依存として定義されている。main で runtime scripts/services が使っているため main 側は必要だが、dev 側の重複定義は整理候補。
- `python-multipart`、`bcrypt`、`argon2-cffi` は `fastapi-users` の dependency tree からも入る。ただし `python-multipart` は `File` / `Form` / `OAuth2PasswordRequestForm`、`bcrypt` / `argon2-cffi` は password hash tests と passlib helper で実行時影響があるため、削除するなら direct dependency を残す理由と transitive に任せるリスクを明記してから行う。

### 非推奨・移行候補

- `passlib 1.7.4` は fast-domain の password helper で直接利用しているが、PyPI 上の最新 release は 1.7.4 のまま長期間更新されていない。FastAPI Users の current docs は password hashing 実装として `pwdlib` を説明しており、`fastapi-users` 自体も `pwdlib` を依存に持つ。`passlib` をすぐ削除するのではなく、既存 bcrypt hash 互換と `AuthConfig.password_hash_scheme` を保ったまま `pwdlib` / `fastapi_users.password.PasswordHelper` へ寄せられるか検討する。

### Poetry 定義の不整合

`poetry check --lock` で以下を確認した。

```text
Error: Cannot find dependency "arq" for extra "arq" in main dependencies.
```

`arq` は dev group にあり、`[tool.poetry.extras] arq = ["arq"]` から参照されている。package として `fast-domain[arq]` を提供するなら、`arq` は optional main dependency に移す必要がある。extra を提供しないなら extras 定義を削除する。

同時に Poetry 2 系の警告として `[tool.poetry.name]`、`[tool.poetry.version]`、`[tool.poetry.description]`、`[tool.poetry.readme]`、`[tool.poetry.authors]`、`[tool.poetry.extras]`、`[tool.poetry.scripts]` の deprecation warning が出ている。PEP 621 の `[project]` / `[project.optional-dependencies]` / `[project.scripts]` への移行を検討する。

## 期待される動作
- `poetry check --lock` が error なしで通る。
- `poetry run pip-audit` で non-allowlisted vulnerability が残らない。
- 更新可能な package は、互換性リスクに応じて lock refresh と constraint update に分けて更新される。
- 未使用または重複した direct dependency は、根拠を残して削除または維持判断される。
- password hash / JWT 周辺は、既存 token/hash 互換を壊さずに current dependency stack へ寄せる。

## 実装計画
1. `pip` を更新し、`poetry run pip-audit` を再実行する。`CVE-2026-3219` / `CVE-2026-6357` の扱いを `docs/guides/dependency_audit.md` に合わせて更新する。
2. `poetry check --lock` の `arq` extra error を解消する。`arq` を optional main dependency にするか、extra 定義を削除するかを決める。
3. 現行 constraints 内の安全な lock refresh を先に行い、unit / integration tests を実行する。
4. constraint 変更が必要な更新を、FastAPI/Starlette、auth crypto、invoke/arq、assets/browser、test tooling、repom optional deps に分けて検証する。
5. `python-jose` 削除を試し、JWT/auth tests と `poetry run pip-audit` を再実行する。
6. `passlib` から `pwdlib` / `fastapi_users.password.PasswordHelper` への移行可否を調べ、既存 bcrypt/argon2 hash 互換テストを追加してから変更する。
7. main と `submod/repom` の Poetry metadata を PEP 621 形式へ段階移行できるか確認する。

## 完了基準
- `poetry check --lock` が成功する。
- `poetry run pip-audit` の結果が clean、または allowlist が明文化されている。
- `poetry show --outdated --top-level` の残件が、意図的な pin / constraint として記録されている。
- `python-jose`、`httpx` dev 重複、`python-multipart` / `bcrypt` / `argon2-cffi` の direct dependency について、削除または維持の判断が記録されている。
- auth / invoke / arq / assets / info / files の関連 tests が通っている。
- assets / YouTube / video verification / ffprobe / Playwright 周辺に影響する更新を行った場合は、該当 runtime E2E の実行結果または未実行理由が最終報告に残っている。

## 関連ドキュメント
- [Dependency Audit Guide](../../guides/dependency_audit.md)
- [Testing Guide](../../guides/testing/README.md)
- [Assets Testing](../../guides/testing/assets_testing.md)
- [Auth Guide](../../guides/auth/README.md)
- [Invoke Guide](../../guides/invoke/README.md)
- [Arq Guide](../../guides/arq/README.md)
- [FastAPI Users password hash docs](https://fastapi-users.github.io/fastapi-users/latest/configuration/password-hash/)
- [passlib PyPI](https://pypi.org/pypi/passlib/)
