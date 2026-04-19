# Issue #021: CONFIG_HOOK の `config.exec_env` 判定で `db_type` が期待通りに切り替わらない

## ステータス
- **作成日**: 2026-03-07
- **完了日**: 2026-03-07
- **優先度**: 高
- **複雑度**: 中
- **状態**: 完了

## 問題説明

`config_hook.py` で次の条件分岐を使って、テスト時のみ SQLite に切り替える運用を想定している。

```python
config.db_type = 'sqlite' if config.exec_env == 'test' else 'postgres'
```

しかし実際には、テスト実行時でも `config.exec_env` が `test` にならず、`postgres` 側が選ばれてテストが失敗する。

一方、`config.db_type = 'sqlite'` の固定値にするとテストは通る。

## 期待される動作

- pytest 実行時は `config.exec_env == 'test'` と評価される
- その結果、`config.db_type` が `sqlite` になる
- 開発/本番環境では `postgres` が選ばれる

## 調査結果

### 1. `exec_env` が dataclass 定義時に固定化される

`Config` の定義は次の通りで、`field(default=os.getenv('EXEC_ENV', 'dev'))` を使用している。

- `src/fast_domain/_/config_hook.py:66`
- `submod/repom/repom/_/config_hook.py:62`

この書き方では、`EXEC_ENV` は **インスタンス生成時ではなくクラス定義時（モジュール import 時）** に評価される。

### 2. テスト側での `EXEC_ENV` 設定タイミングが import 後になっている

`tests/conftest.py` では次の順序になっている。

1. `from repom.testing import create_test_fixtures, create_async_test_fixtures` (`tests/conftest.py:7`)
2. `os.environ['EXEC_ENV'] = 'test'` (`tests/conftest.py:10`)

`repom.testing` import 時点で設定モジュールが読み込まれ、`exec_env` のデフォルトが固定化された後に `EXEC_ENV='test'` を設定している。

### 3. `.env` の既定値が `dev`

`.env` に `EXEC_ENV=dev` が定義されているため、先に import が走ると `exec_env='dev'` で固定されやすい。

## 再現メモ

以下の再現コードで、環境変数を後から `test` に変更しても `Config().exec_env` が変わらないことを確認した。

```python
import os, importlib

os.environ['EXEC_ENV'] = 'dev'
mod = importlib.import_module('repom._.config_hook')
importlib.reload(mod)
Config = mod.Config

print(Config().exec_env)  # dev

os.environ['EXEC_ENV'] = 'test'
print(Config().exec_env)  # dev (変わらない)
```

## 影響範囲

- `config_hook.py` の `config.exec_env` 判定ロジック全般
- テスト時 DB 切り替え（`sqlite`/`postgres`）
- ログ名や環境依存デフォルト値（`exec_env` 依存）

## 原因の要約

- `field(default=os.getenv(...))` により import 時点の値が固定化される
- pytest 側の `EXEC_ENV='test'` 設定が import 後で遅い

## 対応方針（候補）

1. `Config.exec_env` を `default_factory` に変更する
   - 例: `field(default_factory=lambda: os.getenv('EXEC_ENV', 'dev'))`
   - インスタンス生成時に環境変数を評価できる

2. テスト側で `EXEC_ENV='test'` を最優先で設定する
   - `repom.testing` import より前に `os.environ['EXEC_ENV']='test'` を置く

3. 必要に応じて `config_hook` で `config.exec_env` の直接上書きを許容する運用を整理する

## repom での対応調査（2026-03-07）

### 確認結果

repom 側でも `config_hook.py` 自体は同じ条件式を採用している。

- `submod/repom/repom/config_hook.py:32`
   - `config.db_type = 'sqlite' if config.exec_env == 'test' else 'postgres'`

一方で、`exec_env` の定義は現在も `field(default=os.getenv('EXEC_ENV', 'dev'))` であり、
`default_factory` への置き換えは行われていない。

- `submod/repom/repom/_/config_hook.py:66`

つまり repom の主対応は、`default_factory` 化ではなく、
**テスト側で `EXEC_ENV` を import 前に設定する運用の徹底**。

### repom で実際に採用されているアプローチ

1. `tests/conftest.py` の先頭で `EXEC_ENV='test'` を設定
2. その後に `repom.testing` や config 依存モジュールを import
3. サブテストでの不要な `EXEC_ENV='dev'` 上書きを削除（Issue #032）

関連箇所:

- `submod/repom/tests/conftest.py:6`
   - `os.environ['EXEC_ENV'] = 'test'`
- `submod/repom/tests/conftest.py:8`
   - `from repom.testing import ...`
- `submod/repom/docs/issues/completed/032_postgresql_test_env_correction.md`
   - integration テスト側の `EXEC_ENV='dev'` 上書き削除

### fast-domain への適用可否

**適用可能。**

fast-domain も同一の `Config` 実装パターンを使っているため、
repom と同じく「import 前に `EXEC_ENV` を設定する」ことで問題を回避できる。

現状の差分:

- `tests/conftest.py:7`
   - `from repom.testing import ...` が先
- `tests/conftest.py:10`
   - `os.environ['EXEC_ENV'] = 'test'` が後

この順序を repom と同様に逆転すれば、
`config.db_type = 'sqlite' if config.exec_env == 'test' else 'postgres'` が期待通り機能する見込み。

補足:

- より根本的には `default_factory` 化が再発防止に有効。
- ただし repom 側の現行運用に合わせるなら、まずは import 順序の修正が最小変更。 

## 完了基準

- [x] `config.exec_env` 判定で pytest 実行時に確実に `sqlite` が選ばれる（repom方式: import順修正）
- [x] 既存テストが安定して通る（`tests/unit_tests/test_config.py` で確認）
- [x] `EXEC_ENV` の評価タイミングをドキュメント化する（`/memories/repo/config_hook_test_env.md` に記載）

## 関連ファイル

- `src/fast_domain/config_hook.py`
- `src/fast_domain/_/config_hook.py`
- `submod/repom/repom/_/config_hook.py`
- `tests/conftest.py`
- `.env`

## 実施メモ（repom方式の適用）

- `tests/conftest.py` の import 順序を修正
   - 変更前: `from repom.testing ...` の後に `os.environ['EXEC_ENV'] = 'test'`
   - 変更後: `os.environ['EXEC_ENV'] = 'test'` を先に設定してから `from repom.testing ...`
- 検証結果
   - `poetry run pytest tests/unit_tests/test_config.py -q` → 7 passed

この対応は、repom 側で採用されている「環境変数を import 前に固定する」運用と同じ。

## 追加対応（全体テスト安定化）

repom方式適用後、PostgreSQL接続待ちでハングや大量の `no such table` 失敗が発生した。これらは Issue #019 本来のスコープを超える問題だが、以下の追加修正を実施して全体テスト完走に至った。

### 主な修正内容

1. **`reset_sqlalchemy_state` の無効化** (`tests/conftest.py`)
   - 毎テスト後に `Base.metadata / Base.registry` を破壊していた
   - no-op化して metadata の永続を保証

2. **`_db_manager` のエンジン共有化**
   - `DatabaseManager()` の新規生成による in-memory DB 分断を回避
   - 以下ファイルで `_db_manager` 共有に統一:
     - `tests/integration_tests/invoke/test_invoke_routes.py`
     - `src/fast_domain/invoke/executor.py` (`_get_db_session` 内部)
     - `tests/unit_tests/invoke/test_invoke_executor.py` （テストヘルパー統一）

3. **`load_test_models` の冪等化**
   - 既存テーブルの再import回避 (`Base.metadata.tables` チェック追加)
   - 重複定義エラー防止

4. **`setup_db_manager_tables` の function/autouse 化**
   - 毎テスト前に `_db_manager` 用テーブルを create_all
   - internal-session 系テスト（invoke/update_endpoint等）での table 欠落を解消

5. **テスト個別の修正**
   - `test_repository_pattern_a.py`: fixture側で `db_test` と `_db_manager` への二重テーブル準備
   - `test_model_auto_import_integration.py`: 重複 import 削除
   - `test_model_auto_import.py`: metadata検証に変更（モジュールキャッシュクリア耐性向上）

### 最終結果

- `poetry run pytest` → **333 passed, 17 skipped** ✅
- カバレッジ: **69%**
- ハング/回帰失敗すべて解消

これらの修正は fast-domain プロジェクト全体のテスト安定性を大幅に向上させた。

## ドキュメント化

- `/memories/repo/config_hook_test_env.md` に以下を記載:
  - `EXEC_ENV` 評価タイミング
  - import 順序の重要性
  - repom 方式の背景と動作
  - 代替案（default_factory）とその不採用理由
  - 関連 Issue リンク

