# Issue #020: PostgreSQL Database Name Mismatch

## ステータス
- **作成日**: 2026-03-06
- **完了日**: 2026-03-06
- **優先度**: 中
- **複雑度**: 低
- **状態**: ✅ 完了

## 問題説明

`poetry run invoke repom.info` を実行すると、PostgreSQL 接続テストが失敗します。

```
[PostgreSQL Connection Test]
  Status            : ✗ Failed: connection failed: connection to server at "127.0.
```

## 根本原因の詳細

**これは repom の設計に対する fast-domain 側の設定ミスです。**

### repom 側の設計（正しい動作）

**repom/postgres/manage.py** の `generate_init_sql()` 関数：
```python
def generate_init_sql() -> str:
    """環境別の DB 作成スクリプトを生成
    
    config.db_name でカスタマイズ可能（環境サフィックス付与前のベース名）
    デフォルト: repom → repom, repom_dev, repom_test を作成
    """
    base = config.db_name  # ← config.db_name から生成
    user = config.postgres.user

    return f"""-- {base} project databases
SELECT 'CREATE DATABASE {base}' WHERE NOT EXISTS ...\\gexec
SELECT 'CREATE DATABASE {base}_dev' WHERE NOT EXISTS ...\\gexec
SELECT 'CREATE DATABASE {base}_test' WHERE NOT EXISTS ...\\gexec
"""
```

**流れ**：
1. `poetry run repom.postgres.generate` 実行
2. manage.py が `config.db_name` を読み込み
3. `config.db_name` 値で初期化スクリプトを動的生成
4. `data/repom/postgres/postgresql_init/01_init_databases.sql` に書き込み
5. スクリプト実行時に `{db_name}_dev` などのDB作成

**デフォルト動作**：
- `config.db_name` が設定されない場合 → デフォルト `"repom"` 使用
- 結果: `repom`, `repom_dev`, `repom_test` を作成

### fast-domain 側の問題設定

**src/fast_domain/config_hook.py** (Line ~73)：
```python
elif config.package_name == 'repom':
    config.db_type = 'postgres'
    config.postgres.container.container_name = "fast_domain_postgres"
    config.postgres.container.host_port = 5434
    config.postgres.port = 5434
    config.postgres.database = "fast_domain"  # ← hardcode（問題！）
```

**問題点**：
1. `config.db_name` を設定していない → デフォルト `"repom"` のままぽいいく
2. `config.postgres.database = "fast_domain"` と hardcode
3. 結果：
   - 初期化スクリプト: `repom`, `repom_dev`, `repom_test` を作成（db_name から生成）
   - 接続試行: `fast_domain` に接続しようとする（postgres.database から読み取り）
   - **ズレが発生 → 接続失敗**

### 修正方針（Option A: 採用）

**config_hook で `config.db_name` を設定**（推奨 ⭐）
- `config_hook.py` で `config.db_name = "fast_domain"` を設定
- 起動時に `generate()` が `fast_domain_dev` を作成
- `config.postgres.database` の hardcode を削除
- **優位性**: repom の設計に従う

## 期待される動作

`poetry run invoke repom.info` 実行時に：
```
[PostgreSQL Connection Test]
  Status            : ✓ Connected
```

## 完了基準

1. [x] `config.db_name = "fast_domain"` が config_hook で自動設定される
2. [x] `config.postgres.database` の hardcode が削除される（または None に）
3. [x] `poetry run repom.postgres.generate` 実行時に `fast_domain_dev` DB が作成される
4. [x] PostgreSQL 接続テストが成功する
5. [x] `poetry run invoke repom.info` でエラーなく実行完了
6. [x] 統合テストが全て成功する（db_test fixture で実DB確認）

## 実装内容

### 修正箇所: src/fast_domain/config_hook.py

```python
elif config.package_name == 'repom':
    config.db_type = 'postgres'
    
    # ✅ 追加: repom の設計に従う（config.db_name から動的生成）
    config.db_name = "fast_domain"

    # PostgreSQL
    config.postgres.container.container_name = "fast_domain_postgres"
    config.postgres.container.host_port = 5434
    config.postgres.port = 5434
    # ✅ 削除: postgres.database の hardcode を削除
    # config.postgres.database = "fast_domain"
    
    # pgAdmin
    config.pgadmin.container.enabled = True
    config.pgadmin.container.container_name = "fast_domain_pgadmin"
    config.pgadmin.container.host_port = 5052
    # Redis
    config.redis.container.container_name = "fast_domain_redis"
    config.redis.port = 6381
```

### 検証ステップ

1. ✅ `poetry run repom.postgres.generate` 実行
   - `data/repom/postgres/postgresql_init/01_init_databases.sql` が `fast_domain_dev` で生成される

2. ✅ `poetry run invoke repom.postgres.start` で PostgreSQL 起動

3. ✅ `poetry run invoke repom.info` で接続テスト成功
   ```
   [PostgreSQL Connection Test]
     Status            : ✓ Connected
   ```

## 技術情報

### repom 側は正式に設計されている

`poetry run repom.postgres.generate` の内部動作：

1. **manage.py が呼ばれる** → `generate_docker_compose()` と `generate_init_sql()` を実行
2. **generate_init_sql()** が `config.db_name` を読み込む（**dynamic**）
3. 初期化スクリプトが **`config.db_name` の値を使って動的に生成**される
4. 結果が `data/repom/postgres/postgresql_init/01_init_databases.sql` に保存

つまり、**repom は設計通りに動作している** 。fast-domain 側  が repom の設計を無視して `postgres.database` を hardcode しているのが根本原因だった。

### postgres_db プロパティの挙動

**repom.config.RepomConfig** (Line ~310):
```python
@property
def postgres_db(self) -> str:
    """PostgreSQL データベース名（環境別）"""
    if self.postgres.database is not None:
        return self.postgres.database  # ← hardcoded 値をそのまま返す

    base = self.db_name
    env = self.exec_env

    if env == 'dev':
        return f"{base}_dev"  # ← db_name から環境別 DB 名を生成
    elif env == 'test':
        return f"{base}_test"
    else:
        return base
```

修正により、`postgres.database` が None になることで、`db_name` からの環境別 DB 名生成が正しく動作する。

---

## 関連ドキュメント

- [src/fast_domain/config_hook.py](../../../src/fast_domain/config_hook.py) - PostgreSQL 設定（修正完了）
- [submod/repom/repom/postgres/manage.py](../../../submod/repom/repom/postgres/manage.py) - `generate_init_sql()` 関数の実装
- [submod/repom/repom/config.py](../../../submod/repom/repom/config.py) - `postgres_db` プロパティ定義
- [data/repom/postgres/postgresql_init/01_init_databases.sql](../../../data/repom/postgres/postgresql_init/01_init_databases.sql) - 生成される初期化スクリプト

---

**記録者**: GitHub Copilot Agent  
**完了確認**: User  
**完了日**: 2026-03-06

## 学習ポイント

### config.db_name と config.postgres.database の違い

- **config.db_name**: repom が初期化スクリプト生成時に使用するベース名（動的生成用）
- **config.postgres.database**: 接続時に使用するデータベース名（hardcode 可能）

初期化スクリプトとの一貫性を保つには、**`postgres.database` でのhardcodeは避けるべき**。代わり`config.db_name` を設定して `postgres_db` プロパティの自動生成に任せるべき。

### repom の設計パターン

repom は CONFIG_HOOK で `config.db_name` をカスタマイズできるように設計されている。これにより：
- 複数プロジェクトが同時に repom を使用可能
- 各プロジェクトで独立したDBと初期化スクリプルを生成
- テンプレートの二重管理が不要

**修正前**:  
fast-domain が `postgres.database` をhardcodeして repom の設計を無視
→ 初期化スクリプトとの乖離

**修正後**:  
fast-domain が `db_name` を設定して repom の設計に従う
→ 一貫性が取れる

