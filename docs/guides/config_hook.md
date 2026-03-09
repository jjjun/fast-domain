# Config Hook Guide for fast-domain

## 概要

fast-domain の設定は `src/fast_domain/config.py` で `FastDomainConfig` を生成し、その直後に `CONFIG_HOOK` で指定された hook 関数を適用して確定します。

設定確定までの流れは次の通りです。

1. `FastDomainConfig()` を生成する
2. `config.root_path` に fast-domain のルートを設定する
3. `get_config_from_hook(config)` を呼ぶ
4. `CONFIG_HOOK` が設定されていれば `module:function` を import して実行する
5. hook 関数が返した `config` を採用する
6. `config.init()` で data/log/upload ディレクトリを初期化する

関連実装:

- `src/fast_domain/config.py`
- `src/fast_domain/_/config_hook.py`
- `src/fast_domain/config_hook.py`

基盤仕様:

- `submod/repom/docs/guides/features/config_hook_guide.md`

## まず理解すべきこと

`CONFIG_HOOK` は fast-domain 専用機能ではなく、repom 側の共通設定拡張ポイントです。fast-domain はその仕組みを利用して、親プロジェクトごとに設定を差し替えられるようにしています。

つまり、AI エージェントや開発者が設定処理を正しく理解するには、次の 2 層を分けて見る必要があります。

- repom の一般仕様: `CONFIG_HOOK` の読み込み方式、`module:function` 形式、`return config` が必要なこと
- fast-domain の個別仕様: どの項目を hook で上書きする運用なのか

## fast-domain での実際の動作

### 1. hook の解決

`src/fast_domain/_/config_hook.py` では、起動時に `.env` を読み込んだうえで `CONFIG_HOOK` を参照します。

- 未設定なら、生成済みの `FastDomainConfig` をそのまま使う
- 設定済みなら、`module:function` 形式で import して実行する
- 関数名を省略した場合は `hook_config` を使う

例:

```env
CONFIG_HOOK=fast_domain.config_hook:hook_config
```

### 2. fast-domain 側の標準 hook

このリポジトリでは `.env` により、標準で `fast_domain.config_hook:hook_config` が使われます。

この hook は主に次を行います。

- `root_path` を fast-domain ルートに寄せる
- `project_name` を `fast_domain` に設定する
- モデル探索対象に `fast_domain.auth` / `fast_domain.invoke` を追加する
- `allowed_package_prefixes` に `src.` `repom.` `fast_domain.` を追加する
- `model_excluded_dirs` を追加する
- `package_name` ごとに fast-domain / repom の設定を切り替える

### 3. `package_name == "fast_domain"` のとき

fast-domain パッケージ自身の設定として、主に次が有効化されます。

- `config.auth.enable = True`
- `config.tasks.enable = True`
- `config.tasks.task_packages = ["fast_domain.tasks"]`
- `config.arq.enable = True`
- `config.arq.redis_docker_auto_start = True`
- `config.arq.redis_docker_start_timeout = 6`
- `config.arq.redis_port = 6381`

この結果、認証・Invoke・Arq は hook の結果に依存して自動有効化されます。

### 4. `package_name == "repom"` のとき

repom 側の設定も fast-domain 配下に揃えるため、主に次が上書きされます。

- テスト時は `sqlite`、それ以外は `postgres`
- `db_name = "fast_domain"`
- PostgreSQL コンテナ名: `fast_domain_postgres`
- PostgreSQL ポート: `5434`
- pgAdmin コンテナ名: `fast_domain_pgadmin`
- pgAdmin ポート: `5052`
- Redis コンテナ名: `fast_domain_redis`
- Redis ポート: `6381`

これにより、repom 単体のデフォルト設定ではなく、fast-domain ルート基準の統合設定が使われます。

## hook が影響する主要機能

### ルーター探索

`config.router_paths` は `fast_domain.routes.discover_routers()` で使われます。hook で `router_paths` を設定しない場合、ユーザー定義ルーターは自動発見されません。

### ライフサイクル

`config.lifecycle_hooks` は `fast_domain.__init__.py` の `load_lifecycle_hooks()` で読み込まれます。hook で追加したライフサイクル関数は startup / shutdown に組み込まれます。

### データ保存先

`root_path`、`data_path`、`upload_path`、`log_path` は hook の結果に影響されます。`config.init()` は hook 適用後の値を前提にディレクトリを作成します。

### 認証・Arq・Invoke

`config.auth.enable`、`config.arq.enable`、`config.tasks.enable` は各機能の自動有効化条件として使われます。これらは「import すれば有効」ではなく、設定で有効になっている必要があります。

## AI エージェント向けの判断基準

設定処理を扱うときは、次の順で確認してください。

1. `docs/guides/config_hook.md`
2. `submod/repom/docs/guides/features/config_hook_guide.md`
3. `src/fast_domain/config.py`
4. `src/fast_domain/_/config_hook.py`
5. `src/fast_domain/config_hook.py`

以下は推測せず、実装を確認してください。

- どの hook が現在使われているか
- `.env` に `CONFIG_HOOK` が設定されているか
- `package_name` ごとに何が有効化されるか
- `router_paths` / `lifecycle_hooks` / `data_path` がどこで決まるか

## よくある誤解

### `config.py` だけ読めば十分

不十分です。`config.py` はベース定義であり、最終的な値は `CONFIG_HOOK` 適用後に決まります。

### hook を使わなくても fast-domain の全機能が自動で有効

不正確です。このリポジトリでは標準 hook により認証・Invoke・Arq を有効化しています。hook を差し替えると挙動も変わります。

### `CONFIG_HOOK` は fast-domain 独自仕様

違います。仕組みの基盤は repom 側にあります。fast-domain はその上にプロジェクト固有ルールを乗せています。

## 最小例

```python
def hook_config(config):
    config.router_paths = ["src.routes"]
    config.lifecycle_hooks.append("src.db:database_lifespan")
    config.server_port = 9000
    return config
```

```env
CONFIG_HOOK=myproject.config_hook:hook_config
```
