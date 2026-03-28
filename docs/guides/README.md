# fast-domain Guides

`docs/guides/` は、fast-domain の一次情報をまとめる入口です。  
設定・機能・テスト方針・運用ルールのうち、実装事実に近い説明はここを基準に管理します。

## 作業別の入口

### 最初に全体像を掴む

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

### 設定や `CONFIG_HOOK` を触る

- [Config Hook Guide](./config_hook.md)
- [Feature Declaration Guide](./feature/feature_declaration_guide.md)
- [repom Config Hook Guide](../../submod/repom/docs/guides/features/config_hook_guide.md)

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

### runtime info / files を触る

- [Runtime Info Guide](./info/README.md)
- [Files Guide](./files/README.md)

### repository / async / lifecycle / logging を確認する

- [Repository Pattern Guide](./repository_pattern_guide.md)
- [Async Support Guide](./async_support_guide.md)
- [Lifecycle Hooks Guide](./lifecycle_hooks_guide.md)
- [Logging Guide](./logging_guide.md)

## feature 一覧

- `auth`
- `tasks` / `invoke`
- `arq`
- `assets`
- `info`
- `files`

## 関連する repom docs

- [repom Repository Guide](../../submod/repom/docs/guides/repository/README.md)
- [repom Session Patterns](../../submod/repom/docs/guides/repository/repository_session_patterns.md)
- [repom Testing Guide](../../submod/repom/docs/guides/testing/README.md)
- [repom Config Hook Guide](../../submod/repom/docs/guides/features/config_hook_guide.md)

## 運用メモ

- エージェント向け指示ファイルには、実装事実を長文で重複記載しない
- 実装に依存する説明は、まず `docs/guides/` を更新する
- 文字化けがあるファイルは、部分修正より UTF-8 での再作成を優先してよい

Last updated: 2026-03-28
