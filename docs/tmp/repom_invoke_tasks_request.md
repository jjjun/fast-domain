# fast-domain invoke(task) 整理: タスク名前空間の整理

**作成日**: 2026-03-08  
**ステータス**: ⚠️ タスク名前空間の整理が必要

## 調査目的

`list_models` タスクが fast-domain で実装されているが、repom の機能のみで完結しているため、repom に移動すべきか検討する。

## 調査結果: タスク名前空間の整理が必要

### 結論

**`dev.*` に配置されている repom 関連タスクを `repom.*` に移動すべき**

### 現状の問題点

現在のタスク構成を確認すると、名前空間が混在している：

```bash
# 現在の構成（❌ 不統一）
dev.list-models          # ← repom.scripts.list_models を呼び出すだけ
dev.debug-repository     # ← repom.scripts.debug_repository_queries を呼び出すだけ
dev.fast-domain-info     # ✓ fast-domain 固有の機能（正しい位置）

repom.info               # ✓ repom.scripts.repom_info を呼び出し（正しい位置）
repom.backup             # ✓ repom.scripts.db_backup を呼び出し（正しい位置）
repom.migrate            # ✓ alembic コマンドを呼び出し（正しい位置）
# ... 他の repom タスク
```

**問題**：
- repom の script を呼び出すタスクが `dev.*` と `repom.*` に分散している
- ユーザーが repom 関連のタスクを探す際に、両方の名前空間を確認する必要がある
- 名前空間の意味が不明確（dev = 開発支援？ repom = repom 関連？）

### あるべき姿

repom の script を呼び出すタスクは `repom.*` に統一すべき：

```bash
# あるべき構成（✓ 統一）
dev.fast-domain-info     # fast-domain 固有の機能のみ

repom.list-models        # repom.scripts.list_models を呼び出し
repom.debug-repository   # repom.scripts.debug_repository_queries を呼び出し
repom.info               # repom.scripts.repom_info を呼び出し（既存）
repom.backup             # repom.scripts.db_backup を呼び出し（既存）
repom.migrate            # alembic コマンドを呼び出し（既存）
# ... 他の repom タスク
```

**メリット**：
- 名前空間が明確：`dev.*` = fast-domain 固有、`repom.*` = repom 関連
- タスクの発見性向上：repom 関連は全て `repom.*` で検索可能
- 保守性の向上：責務が明確になる

## 具体的なアクションプラン

### 1. repom/ に移動すべきタスク

以下のタスクを `dev.py` から `repom/__init__.py` に移動：

#### ① `list_models` タスク

```python
# 移動前: src/fast_domain/tasks/dev.py
@task
def list_models(c):
    """読み込まれるモデル一覧の確認（DB接続不要）"""
    _list_models_impl()
```

```python
# 移動後: src/fast_domain/tasks/repom/__init__.py
from repom.scripts.list_models import list_models as _list_models_impl

def _exec_list_models():
    """読み込まれるモデル一覧の確認（実装部分）"""
    _list_models_impl()

@task
def list_models(c):
    """読み込まれるモデル一覧の確認（DB接続不要）
    
    repom.utility.load_models() で読み込まれるモデルの一覧を表示します。
    """
    _exec_list_models()
```

#### ② `debug_repository` タスク

```python
# 移動前: src/fast_domain/tasks/dev.py
@task
def debug_repository(c, repo=None):
    """リポジトリのパフォーマンスを調査（find/to_dict のクエリログ表示）"""
    # ... 実装 ...
```

```python
# 移動後: src/fast_domain/tasks/repom/__init__.py
from repom.scripts.debug_repository_queries import debug_repository_queries
from typing import Type, Optional
from repom import BaseRepository
import importlib

def _import_repository_class(fqcn: str) -> Type[BaseRepository]:
    """完全修飾クラス名からリポジトリクラスをインポート"""
    # ... 実装はそのまま ...

def _exec_debug_repository(repo_class: Optional[Type[BaseRepository]]):
    """リポジトリのパフォーマンスを調査（実装部分）"""
    if repo_class is None:
        # ヘルプメッセージを表示
        # ...
        return
    debug_repository_queries(repo_class)

@task
def debug_repository(c, repo=None):
    """リポジトリのパフォーマンスを調査（find/to_dict のクエリログ表示）
    
    Args:
        repo: 完全修飾クラス名 (例: "fast_domain.invoke.repository.TaskLogRepository")
    """
    if repo:
        try:
            repo_class = _import_repository_class(repo)
            print(f"✅ Repository loaded: {repo}")
        except ValueError as e:
            print(f"❌ Error: {e}")
            return
    else:
        repo_class = None
    _exec_debug_repository(repo_class)
```

### 2. dev.py に残すべきタスク

fast-domain 固有の機能のみ残す：

```python
# src/fast_domain/tasks/dev.py
"""fast-domain 固有の開発支援タスク"""
from fast_domain.invoke import task
from fast_domain.scripts.fast_domain_info import display_config as _display_fast_domain_info


def _exec_fast_domain_info():
    """fast-domain 設定情報の表示（実装部分）"""
    _display_fast_domain_info()


@task
def fast_domain_info(c):
    """fast-domain 設定情報を表示（DB接続不要）"""
    _exec_fast_domain_info()
```

### 3. 実装手順

1. **repom/__init__.py に追加**
   - `list_models` タスクを追加
   - `debug_repository` タスクを追加（関連ヘルパー関数も含む）

2. **dev.py から削除**
   - `list_models` とその関連関数を削除
   - `debug_repository` とその関連関数を削除
   - repom 関連の import を削除

3. **動作確認**
   ```bash
   poetry run invoke -l  # タスク一覧を確認
   poetry run invoke repom.list-models  # 動作確認
   poetry run invoke repom.debug-repository --repo="..."  # 動作確認
   ```

4. **ドキュメント更新**
   - invoke ガイドで repom.* タスクの説明を更新
   - タスク一覧を整理

### 4. タスク実行コマンドの変更

#### 変更前

```bash
poetry run invoke dev.list-models  # ← repom 関連だが dev 名前空間
poetry run invoke dev.debug-repository --repo="..."  # ← repom 関連だが dev 名前空間
poetry run invoke dev.fast-domain-info
```

#### 変更後

```bash
poetry run invoke repom.list-models  # ✓ repom 名前空間に統一
poetry run invoke repom.debug-repository --repo="..."  # ✓ repom 名前空間に統一
poetry run invoke dev.fast-domain-info  # ✓ fast-domain 固有は dev のまま
```

## 方針の確認（整理後）

タスク名前空間の明確化により、以下の責務分離を実現：

### 名前空間の役割

1. **`dev.*` 名前空間**: fast-domain 固有の機能のみ
   - 例: `dev.fast-domain-info` - fast-domain の設定情報表示

2. **`repom.*` 名前空間**: repom の scripts を呼び出すタスク
   - 例: `repom.list-models` - モデル一覧表示（repom.scripts.list_models を呼び出し）
   - 例: `repom.info` - repom 設定情報表示（repom.scripts.repom_info を呼び出し）
   - 例: `repom.backup` - DB バックアップ（repom.scripts.db_backup を呼び出し）

3. **`clean.*` 名前空間**: クリーンアップタスク
   - 例: `clean.pycache` - __pycache__ の削除

### repom の script と fast-domain の task の関係

```
repom (scripts)              fast-domain (tasks)
─────────────────            ───────────────────
scripts/list_models.py   →   repom.list-models  (invoke タスク)
scripts/repom_info.py    →   repom.info         (invoke タスク)
scripts/db_backup.py     →   repom.backup       (invoke タスク)
- (存在しない) -         →   dev.fast-domain-info (fast-domain 固有)
```

## この構造の利点

### 1. 責務の分離

- **repom**: 汎用的なスクリプトを提供（フレームワーク非依存）
- **fast-domain**: invoke 統合を提供（タスクランナー統合）
- 名前空間により、どちらの機能かが明確

### 2. 発見性の向上

- repom 関連の機能を探す場合は `repom.*` を確認すれば良い
- fast-domain 固有の機能は `dev.*` を確認すれば良い
- 混在しないため、迷わない

### 3. 保守性の向上

- repom: スクリプトのロジックに集中
- fast-domain: タスク統合と名前空間管理に集中
- それぞれの領分が明確

## 次のアクション

### 1. 実装（タスクの移動）

- [ ] `repom/__init__.py` に `list_models` タスクを追加
- [ ] `repom/__init__.py` に `debug_repository` タスクを追加
- [ ] `dev.py` から repom 関連タスクを削除
- [ ] `dev.py` を fast-domain 固有の機能のみに整理

### 2. 動作確認

- [ ] `poetry run invoke -l` でタスク一覧を確認
- [ ] `poetry run invoke repom.list-models` の動作確認
- [ ] `poetry run invoke repom.debug-repository` の動作確認

### 3. ドキュメント更新

- [ ] invoke ガイドで repom.* タスクの説明を更新
- [ ] タスク命名規則のドキュメント作成
- [ ] タスク一覧の整理

## repom で提供されているスクリプト

repom の `scripts/` 配下に存在するスクリプトと、fast-domain での統合状況：

| repom スクリプト | 用途 | fast-domain task | ステータス |
|-----------------|------|------------------|-----------|
| `list_models.py` | モデル一覧表示 | ⚠️ `dev.list-models` → `repom.list-models` に変更予定 | 要移動 |
| `repom_info.py` | repom 設定情報 | ✅ `repom.info` | 完了 |
| `debug_repository_queries.py` | デバッグツール | ⚠️ `dev.debug-repository` → `repom.debug-repository` に変更予定 | 要移動 |
| `db_backup.py` | DBバックアップ | ✅ `repom.backup` | 完了 |
| `db_restore.py` | DBリストア | ✅ `repom.restore` | 完了 |
| `db_sync_master.py` | マスターデータ同期 | ✅ `repom.master-data-sync` | 完了 |
| `alembic_init.py` | Alembic初期化 | ✅ `repom.alembic-setup` | 完了 |
| `alembic_reset.py` | Alembicリセット | ✅ `repom.reset-migration` | 完了 |

## 参考資料

- [fast-domain invoke ガイド](../guides/invoke/README.md)
- [repom scripts](../../../submod/repom/repom/scripts/)
- fast-domain の実装例: [src/fast_domain/tasks/dev.py](../../../src/fast_domain/tasks/dev.py)
- repom タスク実装: [src/fast_domain/tasks/repom/__init__.py](../../../src/fast_domain/tasks/repom/__init__.py)

