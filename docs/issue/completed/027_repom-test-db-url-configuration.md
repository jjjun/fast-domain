# repom への機能改善要望: テスト環境でのDB URL設定の改善

## 📋 要望概要

repom の `create_test_fixtures()` および `create_async_test_fixtures()` において、テスト環境でのデータベースURL設定をより柔軟かつ明示的にできるようにする機能改善を要望します。

## 🎯 対象バージョン

- repom: 現在のバージョン（2025-12-21 時点）
- 関連モジュール: `repom/testing.py`, `repom/config.py`

## 📝 背景

### 現状の動作

```python
# repom/testing.py
def create_test_fixtures(
    db_url: Optional[str] = None,
    model_loader: Optional[Callable[[], None]] = None
):
    # デフォルト値の設定
    _db_url = db_url or config.db_url  # ← config.db_url がデフォルト
```

**config.db_url のデフォルト:**
```python
# repom/config.py
@property
def db_url(self) -> Optional[str]:
    if self._db_url is not None:
        return self._db_url
    if self.db_file:
        return f'sqlite:///{self.db_path}/{self.db_file}'  # ← ファイルベース
    return None
```

### 問題点

fast-domain のような外部プロジェクトでテストを実行する際、以下の問題があります：

1. **デフォルトがファイルベース SQLite**
   - `sqlite:///./data/repom/db.test.sqlite3`
   - テストが遅い（ファイルI/O）
   - sync/async混在で "database is locked" エラーの可能性

2. **テスト用の設定が不明瞭**
   - テスト時に in-memory を使いたいが、設定方法が不明確
   - `db_url` パラメータを毎回指定するのは冗長
   - 外部プロジェクト側で独自の環境変数を定義する必要がある

3. **設定の重複**
   - 外部プロジェクトが独自に `TEST_DB_URL` などを管理
   - repom の config と設定が分散
   - Single Source of Truth の原則に反する

### fast-domain での現状の回避策

```python
# fast-domain/tests/conftest.py
import os
from repom.testing import create_test_fixtures

# 独自の環境変数を定義
TEST_DB_URL = os.environ.get('TEST_DB_URL', 'sqlite:///:memory:')

db_engine, db_test = create_test_fixtures(
    model_loader=load_test_models,
    db_url=TEST_DB_URL  # ← 毎回指定が必要
)
```

**問題:**
- repom config と設定が分散
- 外部プロジェクトごとに独自の管理が必要

## 💡 改善要望の内容

### Option A: exec_env による自動切り替え（推奨）⭐

**要望:**

`exec_env == 'test'` の場合、自動的に in-memory SQLite を使用する。

```python
# repom/config.py
@property
def db_url(self) -> Optional[str]:
    if self._db_url is not None:
        return self._db_url
    
    # テスト環境では in-memory をデフォルトに
    if self.exec_env == 'test':
        return 'sqlite:///:memory:'
    
    # 通常環境ではファイルベース
    if self.db_file:
        return f'sqlite:///{self.db_path}/{self.db_file}'
    return None
```

**メリット:**
- ✅ テスト時は自動的に高速な in-memory を使用
- ✅ 外部プロジェクトでの設定不要
- ✅ "database is locked" 問題を自動回避
- ✅ 明示的な意図（テストは in-memory）

**デメリット:**
- ファイルベース SQLite でテストしたい場合は明示的に設定が必要
- ただし、これはレアケースで、明示的設定が適切


**要望:**

現状の機能で十分だが、以下をドキュメント化：

1. **テスト時の推奨設定**
   ```python
   # tests/conftest.py
   from repom.config import config
   
   # テスト時は in-memory を推奨
   if config.exec_env == 'test':
       config.db_url = 'sqlite:///:memory:'
   
   db_engine, db_test = create_test_fixtures(model_loader=load_models)
   ```

2. **config_hook での設定**
   ```python
   # config_hook.py
   def hook_repom_config(config):
       if config.exec_env == 'test':
           config.db_url = 'sqlite:///:memory:'
       return config
   ```

3. **SQLite制約の説明**
   - ファイルベース SQLite の制約
   - In-memory SQLite の利点
   - sync/async混在時の注意点

**メリット:**
- コード変更不要
- 既存の機能で対応可能

**デメリット:**
- 外部プロジェクトでの設定が必要
- ベストプラクティスの周知が必要



## 📝 技術的詳細

### SQLite の制約（背景情報）

**ファイルベース SQLite:**
- 同時に1つの書き込みトランザクションのみ許可
- sync/async混在環境で "database is locked" が発生
- ファイルI/Oによるオーバーヘッド

**In-memory SQLite:**
- ファイルI/Oゼロ → 35倍速い
- ロック競合なし
- sync/async混在でも問題なし
- テストに最適

### 関連Issue

- fast-domain: SQLite sync/async混在問題の再現テスト実装済み
- mine-py: "database is locked" 問題を報告

## 📞 連絡先

**要望者:** fast-domain プロジェクトチーム  
**日付:** 2025-12-21  
**関連ドキュメント:**
- [fast-domain: SQLite制約の再現テスト](../../tests/integration_tests/test_sqlite_file_lock_issue.py)
- [fast-domain: conftest.pyでの回避策](../../tests/conftest.py)

## 🙏 まとめ

repom は素晴らしいテスティングフレームワークを提供していますが、デフォルトの設定（ファイルベース SQLite）により、以下の問題が発生しています：

1. テストが遅い
2. sync/async混在で "database is locked" の可能性
3. 外部プロジェクトで独自の回避策が必要

**最も効果的な解決策は Option A（exec_env による自動切り替え）** です。

これにより：
- ✅ テストは自動的に高速（in-memory）
- ✅ "database is locked" を自動回避
- ✅ 外部プロジェクトでの設定不要
- ✅ Single Source of Truth（repom config）

コード変更は最小限（config.pyの1つのプロパティのみ）で、大きな効果が得られます。

ご検討のほど、よろしくお願いいたします。

---

**ステータス:** 要望提出準備  
**優先度:** 高（テストパフォーマンスとユーザー体験に直結）  
**次のアクション:** repom チームでの検討
