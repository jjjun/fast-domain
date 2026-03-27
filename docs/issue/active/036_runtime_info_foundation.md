# Issue #036: runtime info foundation の追加

## ステータス
- **作成日**: 2026-03-27
- **優先度**: 中
- **複雑度**: 中
- **状態**: Active（配置方針合意・実装前）

## 背景

fast-domain で、運用時にまず確認したい基礎情報を API と CLI の両方から取得できるようにしたい。

今回の最小ターゲットは、少なくとも次を安定して取得できる基盤を作ること。

- DB のサイズ
- アセット群のサイズ
- そのほか fast-domain の基本パスや feature 有効状態などの基礎情報

現状確認した内容:

- `poetry run invoke fast-domain.info` は既に存在する
- ただし現在の `fast-domain.info` は主に設定表示と Redis 接続確認で、DB サイズや asset サイズの集計責務は持っていない
- API 側には `src/fast_domain/invoke/routes.py` があるが、これは task 実行/TaskLog 用であり、基礎情報 API の責務とは少しずれる
- `AssetItemModel` には `size_bytes` があり、asset 論理サイズ集計の土台はある
- 現在のローカル設定では `fast_domain.config.assets.enable = False`、`fast_domain.config.tasks.enable = True`
- 現在の `repom` 側 DB 設定は PostgreSQL (`postgresql+psycopg://repom:***@localhost:5434/fast_domain_dev`)
- 現行の `poetry run invoke fast-domain.info` 実行では Redis 接続失敗メッセージに含まれる記号が原因で `UnicodeEncodeError` が発生した

## 目的

- fast-domain の基礎情報を取得する共通サービス層を作る
- 同じ情報取得ロジックを CLI (`poetry run invoke fast-domain.info`) と HTTP API の両方から再利用できるようにする
- DB とアセットサイズの「どこを見て何を返すか」を定義する
- 将来の追加項目を載せやすい情報取得基盤にする

## 合意済み方針

### API

- `GET /info` を独立 router として追加する
- `tasks` 配下には載せない
- 初回スコープは `GET /info` 1 本にまとめる

### asset サイズ

- `logical_total`
- `active_total`
- `deleted_total`

を分けて返す。

### 配置

runtime/info 系の処理は `src/fast_domain/info/` に集約する。

意図:

- 「fast-domain 自体を調べる処理群」を 1 か所にまとめる
- `assets` / `invoke` / `auth` のような feature 単位とは別の cross-cutting な責務として扱う
- API, CLI, invoke task が同じ場所を参照できるようにする

### 互換性

未公開段階であることを前提に、旧配置との互換性は維持しない。

## 推奨配置

### 新規パッケージ

- `src/fast_domain/info/__init__.py`
- `src/fast_domain/info/service.py`
- `src/fast_domain/info/schemas.py`
- `src/fast_domain/info/routes.py`
- `src/fast_domain/info/cli.py`
- `src/fast_domain/info/tasks/__init__.py`
- `src/fast_domain/info/tasks/info.py`

### 廃止対象

- `src/fast_domain/scripts/fast_domain_info.py`
- `src/fast_domain/tasks/fast_domain.py`

### 役割分担

- `src/fast_domain/info/service.py`
  - 実測・集計の中心
  - DB サイズ、asset 論理サイズ、asset 物理サイズ、パス情報を収集する
- `src/fast_domain/info/schemas.py`
  - API 応答用 schema
- `src/fast_domain/info/routes.py`
  - `GET /info`
- `src/fast_domain/info/cli.py`
  - CLI 表示と `main()`
- `src/fast_domain/info/tasks/info.py`
  - `@task` 付きの `fast-domain.info` invoke task

この構成を推奨する理由:

- `invoke` は task 実行基盤であり、「基礎情報取得 API」の責務を載せすぎないほうが整理しやすい
- `assets` 配下に置くと DB 情報や fast-domain 全体情報まで asset feature に閉じてしまう
- 「fast-domain 自体を調べる処理」を 1 か所に集約できる

## config_hook 変更方針

`src/fast_domain/config_hook.py` の task package 設定に `fast_domain.info.tasks` を追加する。

現状:

```python
config.tasks.task_packages = [
    "fast_domain.tasks",
    "fast_domain.assets.tasks",
]
```

変更案:

```python
config.tasks.task_packages = [
    "fast_domain.tasks",
    "fast_domain.assets.tasks",
    "fast_domain.info.tasks",
]
```

補足:

- 今回のスコープでは `fast-domain.info` の移設に必要な追加を行う
- `fast_domain.tasks` に残る他 task の再配置は別 issue に切ってよい

## API レスポンス案

### endpoint

- `GET /info`

### 初期レスポンス案

- `app`
  - root_path
  - data_path
  - feature flags (`tasks.enable`, `assets.enable`, `auth.enable`, `arq.enable`)
- `database`
  - backend (`sqlite` / `postgres`)
  - target
  - size_bytes
  - size_text
  - status (`ok` / `unavailable` / `unsupported`)
  - error
- `assets`
  - enabled
  - upload_root
  - filesystem_size_bytes
  - filesystem_file_count
  - logical_total_size_bytes
  - active_total_size_bytes
  - deleted_total_size_bytes
  - by_type
  - status
  - error

## サイズ定義

### DB サイズ

DB サイズは DB backend ごとに定義を分ける。

1. SQLite
- `repom.config.db_url` から DB ファイルを解決
- ファイルサイズを返す

2. PostgreSQL
- DB 接続上で `pg_database_size(current_database())` 相当を取得する
- 接続失敗時は API/CLI ともに `status=unavailable` と error を返す

3. 未対応 backend
- `status=unsupported`

### asset サイズ

asset は「論理サイズ」と「物理サイズ」を分けて返す。

1. 論理サイズ
- `asset_items.size_bytes` の合計
- `logical_total`, `active_total`, `deleted_total`, `by_type` を返す

2. 物理サイズ
- `data_path/uploads/assets` 配下を再帰走査したファイルサイズ合計
- `filesystem_size_bytes`, `filesystem_file_count` を返す

この 2 つを分ける理由:

- purge 未実施や孤児ファイルで DB 合計と実ファイルサイズがズレうる
- 運用確認では両方に意味がある

## 実装計画

### Phase 1: 情報取得基盤
- [ ] `src/fast_domain/info/service.py` を追加
- [ ] DB サイズ取得関数を追加
- [ ] asset 物理サイズ取得関数を追加
- [ ] asset 論理サイズ取得関数を追加
- [ ] 取得失敗時の `status/error` ルールを統一

### Phase 2: API 追加
- [ ] `src/fast_domain/info/schemas.py` を追加
- [ ] `src/fast_domain/info/routes.py` を追加
- [ ] `GET /info` を追加
- [ ] router discovery に載るよう config 側を調整
- [ ] `assets.enable=False` でも応答できるようにする

### Phase 3: CLI / invoke 整理
- [ ] `src/fast_domain/info/cli.py` を追加し、共通 service を使う CLI entry point を実装
- [ ] `src/fast_domain/info/tasks/info.py` に invoke task を追加
- [ ] `src/fast_domain/scripts/fast_domain_info.py` を削除する
- [ ] `src/fast_domain/tasks/fast_domain.py` を削除する
- [ ] Poetry script の参照先を `fast_domain.info.cli:main` に更新する
- [ ] `src/fast_domain/config_hook.py` の `config.tasks.task_packages` に `fast_domain.info.tasks` を追加する
- [ ] CLI 出力を ASCII 中心へ調整し、Windows コンソールでの `UnicodeEncodeError` を回避する

### Phase 4: テスト
- [ ] Unit Tests: 情報取得 service の正常系/異常系
- [ ] Unit Tests: CLI 表示の最小スモークテスト
- [ ] Integration Tests: `GET /info` 契約確認
- [ ] Integration Tests: asset レコードと実ファイルを作って集計確認

## テスト戦略

`docs/guides/testing/README.md` の方針に合わせる。

Unit Test 対象:

- DB backend ごとの分岐
- PostgreSQL 接続失敗時の graceful degradation
- asset サイズ集計関数
- CLI 表示フォーマット

Integration Test 対象:

- `GET /info` の response contract
- 実 DB を使った asset 論理サイズ集計
- 実ファイルを置いた asset 物理サイズ集計

補足:

- asset API 契約確認は `assets_api_client` 系 fixture が使える
- ただし本機能の API は独立 router 想定なので、必要に応じて `api_client` / `auth_client_factory` ベースの fixture 追加も検討する

## 完了基準

- [ ] 共通 service から DB サイズと asset サイズを取得できる
- [ ] `GET /info` で JSON 取得できる
- [ ] `poetry run invoke fast-domain.info` で同じ基礎情報を表示できる
- [ ] PostgreSQL/SQLite のどちらでも graceful に扱える
- [ ] assets 無効時でも API/CLI が落ちずに意味のある応答を返せる
- [ ] Windows コンソールで `fast-domain.info` 実行時に文字化け/`UnicodeEncodeError` を起こさない

## 未決事項

1. PostgreSQL サイズ取得をどこまで一般化するか
- 初期は DB 単位 (`pg_database_size`) に限定し、テーブル別サイズは後続 issue に切るのが妥当

2. Redis 接続確認を `GET /info` に含めるか
- CLI には残してよい
- API に含めるかはスコープを絞るため後で判断してもよい

## 調査メモ

- 現行の `fast-domain.info` 実装:
  - `src/fast_domain/tasks/fast_domain.py`
  - `src/fast_domain/scripts/fast_domain_info.py`
- 既存 task API:
  - `src/fast_domain/invoke/routes.py`
- 既存 asset API:
  - `src/fast_domain/assets/api/asset_routes.py`
- asset 論理サイズの元データ:
  - `src/fast_domain/assets/models/asset_item.py`
  - `size_bytes`
- DB 情報取得の参考実装:
  - `submod/repom/repom/scripts/repom_info.py`
- config_hook 参照:
  - `src/fast_domain/config_hook.py`
  - `docs/guides/config_hook.md`
  - `submod/repom/docs/guides/features/config_hook_guide.md`

## 関連ドキュメント

- `C:/Users/jj/Desktop/workspace_main/projects/fast-domain/docs/guides/testing/README.md`
- `C:/Users/jj/Desktop/workspace_main/projects/fast-domain/docs/guides/assets/README.md`
- `C:/Users/jj/Desktop/workspace_main/projects/fast-domain/docs/guides/config_hook.md`
- `C:/Users/jj/Desktop/workspace_main/projects/fast-domain/src/fast_domain/config_hook.py`
- `C:/Users/jj/Desktop/workspace_main/projects/fast-domain/src/fast_domain/scripts/fast_domain_info.py`
- `C:/Users/jj/Desktop/workspace_main/projects/fast-domain/src/fast_domain/tasks/fast_domain.py`
- `C:/Users/jj/Desktop/workspace_main/projects/fast-domain/src/fast_domain/invoke/routes.py`
- `C:/Users/jj/Desktop/workspace_main/projects/fast-domain/src/fast_domain/assets/models/asset_item.py`
- `C:/Users/jj/Desktop/workspace_main/projects/fast-domain/submod/repom/repom/scripts/repom_info.py`
- `C:/Users/jj/Desktop/workspace_main/projects/fast-domain/submod/repom/docs/guides/features/config_hook_guide.md`
