# fast-domain Guides

`docs/guides/` は fast-domain の実装事実と推奨運用を確認するための入口です。
設定名、読み順、feature 構成、テスト方針を判断するときは、まず該当 guide を確認してください。

## Production

- [Production Guide](./production.md)
- [Security Check Guide](./security_check.md)
- [Dependency Audit Guide](./dependency_audit.md)
- [Security Policy](../../SECURITY.md)
- [Security Review Checklist](./security/security_review_checklist.md)
- [Installation Extras](./installation.md)
- [Migrations Guide](./migrations.md)

## 最初に読む guide

### 全体像

- [Architecture Vision](./architecture_vision.md)
- [Config Hook Guide](./config_hook.md)
- [Egress Guide](./egress.md)
- [Feature Guide](./feature/README.md)

### テストを書くとき

必ず最初に:

- [Testing Guide](./testing/README.md)

必要に応じて:

- [Basic Testing](./testing/basic_testing.md)
- [Async Testing](./testing/async_testing.md)
- [Assets Testing](./testing/assets_testing.md)

### 設定処理・`config_hook`・共通基盤を触るとき

- [Config Hook Guide](./config_hook.md)
- [Feature Declaration Guide](./feature/feature_declaration_guide.md)
- [Logging Guide](./logging_guide.md)

fast-domain が利用する共通処理は basekit 側を基準にします。

- `basekit.config_hook`
- `basekit.discovery`
- `basekit.logging`

`submod/repom` の guide は repom 固有の repository / ORM / testing の補助資料として扱い、config hook、discovery、logging の一次情報にはしません。

### 新機能を追加するとき

- [Feature Guide](./feature/README.md)
- [Feature Declaration Guide](./feature/feature_declaration_guide.md)
- [Testing Guide](./testing/README.md)

### CRUD デコレータを使うとき

- [Decorators Guide](./decorators/README.md)
- [list_endpoint](./decorators/list_endpoint.md)
- [read_endpoint](./decorators/read_endpoint.md)
- [create_endpoint](./decorators/create_endpoint.md)
- [update_endpoint](./decorators/update_endpoint.md)
- [delete_endpoint](./decorators/delete_endpoint.md)

### assets を触るとき

- [Assets Guide](./assets/README.md)
- [Asset Runtime Dependencies](./assets/README.md#runtime-dependencies)
- [Assets Usage](./assets/usage.md)
- [Assets Configuration](./assets/configuration.md)
- [Assets API And Lifecycle](./assets/api_and_lifecycle.md)
- [Upload Field Resolution](./assets/upload_field_resolution.md)
- [Balanced Fetch Guide](./assets/balanced_fetch_guide.md)
- [YouTube Thumbnail Client Guide](./assets/youtube_thumbnail_client_guide.md)
- [yt-dlp Execution Layer](./ytdlp/README.md)
- [Assets Testing](./testing/assets_testing.md)

### auth を触るとき

- [Auth Guide](./auth/README.md)
- [Tenants](./auth/tenants.md)
- [Client Guide](./auth/client_guide.md)
- [Default User Creation](./auth/default_user_creation.md)
- [Implementation Check](./auth/implementation_check.md)
- [Auth Migration](./auth/migration.md)
- [Testing Guide](./testing/README.md)

### invoke を触るとき

- [Invoke Guide](./invoke/README.md)
- [Invoke Configuration](./invoke/configuration.md)
- [Invoke Loader](./invoke/loader.md)
- [Invoke API](./invoke/api.md)
- [Tracked Task](./invoke/tracked_task.md)
- [Invoke CLI Parameter Helpers](./invoke/cli_helpers.md)

### Arq / Redis を触るとき

- [Arq Guide](./arq/README.md)
- [Arq Integration](./arq/arq_integration.md)
- [Arq Registry / `arq_defs`](./arq/arq_registry_and_defs.md)
- [Redis Docker](./arq/redis_docker.md)

### PostgreSQL / pgAdmin / Redis の Docker を触るとき

- [PostgreSQL / pgAdmin Docker](./postgres_docker.md)
- [Redis Docker](./arq/redis_docker.md)

### runtime info / files を触るとき

- [Runtime Info Guide](./info/README.md)
- [Files Guide](./files/README.md)

### AI (MCP) を触るとき

- [AI (MCP) Guide](./ai/README.md)
- [ChatGPT web with Auth0](./ai/chatgpt_auth0.md)

### 横断的な仕組みを確認するとき

- [Work Claims](./work_claims.md)
- [Repository Pattern Guide](./repository_pattern_guide.md)
- [Async Support Guide](./async_support_guide.md)
- [Lifecycle Hooks Guide](./lifecycle_hooks_guide.md)
- [Logging Guide](./logging_guide.md)
- [Error Log Guide](./errorlog.md)
- [Exception Handler Guide](./exception_handlers.md)
- [SSE Guide](./sse.md)

### repom から移管された Web 層ヘルパー (BaseModelAuto / FilterParams / order_by) を触るとき

- [repom bridge layer Guide](./repom/README.md)
- [BaseModelAuto Guide](./repom/base_model_auto_guide.md)
- [order_by / FilterParams FastAPI 統合 Guide](./repom/order_by_and_filter_params_guide.md)

## 主な feature

feature declaration（`src/fast_domain/feature_registry.py` の `DEFAULT_FEATURE_DECLARATIONS`）を
持つ feature は、次の 7 つです。それぞれ `config.<名前>.enable` が真のときに、その feature が宣言する
router package、task package、Arq definition package、model の場所が解決結果に加わります。
宣言の内容は [Feature Declaration Guide](./feature/feature_declaration_guide.md) にあります。

- `auth`（[Auth Guide](./auth/README.md)）
- `tasks`（invoke の API と task、TaskLog の model。[Invoke Guide](./invoke/README.md)）
- `arq`（[Arq Guide](./arq/README.md)）
- `assets`（[Assets Guide](./assets/README.md)）
- `info`（[Runtime Info Guide](./info/README.md)）
- `ai`（[AI (MCP) Guide](./ai/README.md)）
- `errorlog`（[Error Log Guide](./errorlog.md)）

`files` は feature declaration を持たず、有効と無効を切り替える設定もありません。
`config.auth.enable` が真のとき、`create_app()` が files の router を直接登録します
（[Files Guide](./files/README.md)）。

## あわせて読む repom docs

`submod/repom` が存在する環境では、repom 固有の repository / ORM / testing の詳細を確認できます。
FastAPI 向けの Web 層ヘルパー（BaseModelAuto / FilterParams.as_query_depends /
build_order_by_query_depends）は repom にはなく、[repom bridge layer Guide](./repom/README.md)
が一次情報です。

- `submod/repom/docs/guides/repository/README.md`
- `submod/repom/docs/guides/repository/repository_session_patterns.md`
- `submod/repom/docs/guides/testing/README.md`

## メモ

- 実装事実を確認するときは、関連 guide を優先してください。
- 設定値は `config.py` の生値だけでなく、`config_hook` と feature declaration の解決結果まで含めて確認してください。
- 文字化けした文書を見つけた場合は、壊れた文字列を残したまま追記せず、元の言語で、UTF-8 の文書として作り直してください。
