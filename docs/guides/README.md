# fast-domain Guides

## Production

- [Production Guide](./production.md)
- [Dependency Audit Guide](./dependency_audit.md)

本番投入前は `EXEC_ENV`、docs/OpenAPI 公開、CORS、auth の安全設定を確認してください。

`docs/guides/` は fast-domain の現行実装を確認するための入口です。
仕様判断や設定判断を行うときは、まずこの配下の guide を確認してください。

このディレクトリは、実装事実・推奨運用・テスト方針を整理する場所です。
古いメモや断片的なコードだけで判断せず、関連 guide を先に読む前提で使います。

## 最初に読む guide

### 全体像を掴む

- [Architecture Vision](./architecture_vision.md)
- [Config Hook Guide](./config_hook.md)
- [Feature Guide](./feature/README.md)

### テストを書く

最初に読む:

- [Testing Guide](./testing/README.md)

必要に応じて読む:

- [Basic Testing](./testing/basic_testing.md)
- [Async Testing](./testing/async_testing.md)
- [Assets Testing](./testing/assets_testing.md)

### 設定や `config_hook` を触る

- [Config Hook Guide](./config_hook.md)
- [Feature Declaration Guide](./feature/feature_declaration_guide.md)
- `submod/repom/docs/guides/features/config_hook_guide.md`（`submod/repom` が存在する場合）

### 新機能を追加する

- [Feature Guide](./feature/README.md)
- [Feature Declaration Guide](./feature/feature_declaration_guide.md)
- [Testing Guide](./testing/README.md)

### CRUD デコレータを使う

- [Decorators Guide](./decorators/README.md)
- [list_endpoint](./decorators/list_endpoint.md)
- [read_endpoint](./decorators/read_endpoint.md)
- [create_endpoint](./decorators/create_endpoint.md)
- [update_endpoint](./decorators/update_endpoint.md)
- [delete_endpoint](./decorators/delete_endpoint.md)

### assets を触る

- [Assets Guide](./assets/README.md)
- [Assets Usage](./assets/usage.md)
- [Assets Configuration](./assets/configuration.md)
- [Assets API And Lifecycle](./assets/api_and_lifecycle.md)
- [Upload Field Resolution](./assets/upload_field_resolution.md)
- [Assets Testing](./testing/assets_testing.md)

### auth を触る

- [Auth Guide](./auth/README.md)
- [Client Guide](./auth/client_guide.md)
- [Default User Creation](./auth/default_user_creation.md)
- [Implementation Check](./auth/implementation_check.md)
- [Testing Guide](./testing/README.md)

### invoke を触る

- [Invoke Guide](./invoke/README.md)
- [Invoke Configuration](./invoke/configuration.md)
- [Invoke Loader](./invoke/loader.md)
- [Invoke API](./invoke/api.md)
- [Tracked Task](./invoke/tracked_task.md)

### Arq / Redis を触る

- [Arq Guide](./arq/README.md)
- [Arq Integration](./arq/arq_integration.md)
- [Redis Docker](./arq/redis_docker.md)
- [PostgreSQL / pgAdmin Docker](./postgres_docker.md)

### runtime info / files を触る

- [Runtime Info Guide](./info/README.md)
- [Files Guide](./files/README.md)

### 横断的な仕組みを確認する

- [Repository Pattern Guide](./repository_pattern_guide.md)
- [Async Support Guide](./async_support_guide.md)
- [Lifecycle Hooks Guide](./lifecycle_hooks_guide.md)
- [Logging Guide](./logging_guide.md)
- [Exception Handler Guide](./exception_handlers.md)

## 主要 feature

- `auth`
- `tasks` / `invoke`
- `arq`
- `assets`
- `info`
- `files`

## あわせて読む repom docs

- `submod/repom/docs/guides/repository/README.md`（`submod/repom` が存在する場合）
- `submod/repom/docs/guides/repository/repository_session_patterns.md`（`submod/repom` が存在する場合）
- `submod/repom/docs/guides/testing/README.md`（`submod/repom` が存在する場合）
- `submod/repom/docs/guides/features/config_hook_guide.md`（`submod/repom` が存在する場合）
- `submod/repom/docs/guides/features/logging_guide.md`（logging を触る場合）

## メモ

- 実装事実を確認するときは、関係する guide を優先してください。
- 設定値は `config.py` の生値だけでなく、`config_hook` や feature declaration の解決結果まで含めて確認してください。
- 文字化けした文書を見つけた場合は、そのまま追記せず UTF-8 の文書として修復してください。

Last updated: 2026-03-28
