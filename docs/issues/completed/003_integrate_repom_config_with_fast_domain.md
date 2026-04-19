# Issue #003: repom設定をfast-domainに統合

## ステータス
- **作成日**: 2025-11-17
- **完了日**: 2025-11-17
- **優先度**: 中
- **複雑度**: 中
- **種類**: アーキテクチャ改善・設定統合
- **ステータス**: ✅ 完了

## 問題説明

現在、fast-domainとrepomは独立した設定システムを持っており、それぞれ異なるディレクトリ構造を使用している。

### 現状の構造

**fast-domain:**
```
data/
  fast_domain/
    logs/          # fast-domain用ログ
    uploads/       # fast-domain用アップロード
```

**repom（submodule）:**
```
submod/repom/data/
  repom/
    db.dev.sqlite3     # repomのDB
    db.test.sqlite3    # repomのテストDB
    backups/           # repomのDBバックアップ
    logs/              # repomのログ
```

### 問題点

1. **データの分散**: DBが`/submod/repom/data/`、アップロードファイルが`/data/fast_domain/`に分散
2. **バックアップの困難性**: データが複数箇所に散在し、バックアップが煩雑
3. **デプロイの複雑性**: submodule配下にランタイムデータが生成される
4. **直感性の欠如**: repomのデータがsubmodule内に配置されている

### 期待される構造

```
data/
  repom/                # repomのデータ
    db.dev.sqlite3      # 開発用DB
    db.test.sqlite3     # テスト用DB
    backups/            # DBバックアップ
    logs/               # repomのログ
  fast_domain/          # fast-domainのデータ
    logs/               # fast-domainのログ
    uploads/            # アップロードファイル
      ani_video/
      ani_wiki/
      general/
```

**設計思想:** 各パッケージが`data/<package_name>/`を使用する自然な構造

---

## 解決策

fast-domainのCONFIG_HOOKでroot_pathを設定することで、repomを含む全パッケージのデータパスをfast-domain配下に統一する。

### アーキテクチャの利点

1. **統一されたデータ管理**: 全てのランタイムデータが`/data/`配下に集約
2. **シンプルな実装**: root_pathを変更するだけで全パスが自動的に調整される
3. **バックアップの簡易化**: `/data/`をバックアップするだけで完結
4. **クリーンなsubmodule**: submodule配下にランタイムデータが生成されない
5. **パッケージ設計に準拠**: 各パッケージが`data/<package_name>/`を使用する自然な構造

---

## 実装計画

### フェーズ 1: config_hook実装（作業時間: 30分）

#### 1-1. fast_domain用のconfig_hook作成

**新規作成:** プロジェクトルートに`config_hook.py`

```python
"""Fast Domain configuration hook.

このフックはfast-domainのroot_pathを設定することで、
repomを含む全パッケージのデータパスをfast-domain配下に統一します。
"""
import pathlib
from dataclasses import dataclass


def hook_config(config: dataclass) -> dataclass:
    """設定フック関数 - fast-domain及びrepomの設定を統合管理
    
    このフックはfast-domainのルートディレクトリをroot_pathに設定することで、
    repomを含む全ての設定パスをfast-domain配下に統一します。
    
    結果:
    - repomのDB: /data/repom/db.*.sqlite3
    - repomのバックアップ: /data/repom/backups/
    - fast-domainのアップロード: /data/fast_domain/uploads/
    
    Args:
        config: FastDomainConfig または MineDbConfig インスタンス
        
    Returns:
        設定変更後のconfigインスタンス
    """
    # fast-domainのルートディレクトリ（config_hook.pyの配置場所）
    root_path = pathlib.Path(__file__).parent
    
    config.root_path = str(root_path)
    
    # 初期化（data_pathなどが自動的にroot_path配下に設定される）
    config.init()
    
    return config
```

**動作原理:**
- repomのMineDbConfigは`data_path = root_path / "data" / package_name`を使用
- `package_name="repom"`なので`data/repom/`になる
- fast-domainも同様に`data/fast_domain/`になる

#### 1-2. .envファイル作成

**新規作成:** `.env`（プロジェクトルート）

```bash
# Fast Domain Configuration
CONFIG_HOOK=config_hook:hook_config
EXEC_ENV=dev
```

**注意:** `.gitignore`に`.env`が含まれていることを確認

#### 1-3. 動作確認スクリプト

**新規作成:** `src/fast_domain/scripts/check_config.py`

```python
"""設定確認スクリプト - CONFIG_HOOKの動作を検証"""

print("=== Fast Domain Config ===")
from fast_domain.config import config as fd_config
print(f"root_path: {fd_config.root_path}")
print(f"data_path: {fd_config.data_path}")
print(f"upload_path: {fd_config.upload_path}")

print("\n=== Repom Config ===")
from repom.config import config as repom_config
print(f"root_path: {repom_config.root_path}")
print(f"data_path: {repom_config.data_path}")
print(f"db_path: {repom_config.db_path}")
print(f"db_file_path: {repom_config.db_file_path}")
print(f"db_backup_path: {repom_config.db_backup_path}")

print("\n=== 期待値チェック ===")
# 両方のroot_pathがfast-domainルートを指していること
assert fd_config.root_path == repom_config.root_path, "root_path mismatch!"
print(f"✅ root_path: {fd_config.root_path}")

# repomのデータが data/repom/ 配下にあること
assert "data/repom" in repom_config.data_path or "data\\repom" in repom_config.data_path
print(f"✅ repom data_path: {repom_config.data_path}")

# fast-domainのデータが data/fast_domain/ 配下にあること
assert "data/fast_domain" in fd_config.data_path or "data\\fast_domain" in fd_config.data_path
print(f"✅ fast_domain data_path: {fd_config.data_path}")

print("\n✅ All configurations are correct!")
```

**実行:**
```bash
poetry run python -m fast_domain.scripts.check_config
```

---

### フェーズ 2: データ移行（作業時間: 30分）

#### 2-1. 既存DBの移動

```bash
# 開発用DB
mv submod/repom/data/repom/db.dev.sqlite3 data/repom/

# テスト用DB
mv submod/repom/data/repom/db.test.sqlite3 data/repom/

# バックアップディレクトリ（既存のバックアップがある場合）
mkdir -p data/repom/backups
mv submod/repom/data/repom/backups/* data/repom/backups/
```

**注意:** `data/repom/`ディレクトリは自動作成されるため、事前作成不要

#### 2-2. .gitignore更新

**確認:** `.gitignore`に以下が含まれているか

```gitignore
# データファイル
data/repom/db*.sqlite3
data/repom/backups/
data/repom/logs/
data/fast_domain/db*.sqlite3
data/fast_domain/backups/
data/fast_domain/logs/

# submodule配下のdataは除外（不要になったため）
submod/repom/data/
```

#### 2-3. 動作確認

```bash
# テスト実行（新しいDB配置で動作確認）
poetry run pytest tests/ -v

# サーバー起動確認
poetry run server

# DBファイルが正しい場所にあることを確認
ls -la data/fast_domain/
```

---

### フェーズ 3: ドキュメント更新（作業時間: 30分）

#### 3-1. README.md更新

**セクション追加:**

```markdown
## 📁 ディレクトリ構造

```
fast-domain/
├── data/
│   ├── repom/              # repomのランタイムデータ
│   │   ├── db.dev.sqlite3  # 開発用DB
│   │   ├── db.test.sqlite3 # テスト用DB
│   │   ├── backups/        # DBバックアップ
│   │   └── logs/           # repomのログ
│   └── fast_domain/        # fast-domainのランタイムデータ
│       ├── logs/           # アプリケーションログ
│       └── uploads/        # ファイルアップロード
│           ├── ani_video/
│           ├── ani_wiki/
│           └── general/
├── submod/
│   └── repom/              # Git submodule（コードのみ）
└── config_hook.py          # 統合設定フック
```

## ⚙️ 設定管理

fast-domainはrepomの設定を統合的に管理します。

### CONFIG_HOOK

環境変数`CONFIG_HOOK`を設定することで、両プロジェクトの設定を一元管理：

```bash
export CONFIG_HOOK=config_hook:hook_config
```

この設定により：
- repomのDBは`data/repom/`に保存されます
- fast-domainのアップロードは`data/fast_domain/uploads/`に保存されます
- 各パッケージが独立したdata領域を持ちます
```

#### 3-2. config_hook.py にコメント追加

既存の`config_hook.py`に詳細なドキュメントを追加（1-1で実装済み）。

---

## 完了基準

### フェーズ 1 完了基準
- ✅ `config_hook.py`が作成され、root_path設定が含まれている
- ✅ `.env`ファイルにCONFIG_HOOK設定がある
- ✅ `scripts/check_config.py`実行でパス確認が成功
- ✅ repomのdb_pathが`data/repom`を指している
- ✅ fast-domainのdata_pathが`data/fast_domain`を指している

### フェーズ 2 完了基準
- ✅ 既存のDBファイルが`data/repom/`に移動されている
- ✅ `.gitignore`が更新され、新しい構造を反映している
- ✅ 全テスト成功（27テスト以上）
- ✅ サーバーが正常に起動し、DBアクセスが可能

### フェーズ 3 完了基準
- ✅ README.mdにディレクトリ構造が文書化されている
- ✅ CONFIG_HOOKの説明が追加されている
- ✅ `config_hook.py`に十分なコメントがある

---

## 影響範囲

### 変更が必要なファイル

**新規作成:**
- `config_hook.py` - 統合設定フック（プロジェクトルート）
- `.env` - 環境変数設定（プロジェクトルート）
- `scripts/check_config.py` - 設定確認スクリプト

**更新:**
- `.gitignore` - 新しいデータ構造を反映
- `README.md` - ディレクトリ構造とCONFIG_HOOKの説明

**移動:**
- `submod/repom/data/repom/*.sqlite3` → `data/repom/`
- `submod/repom/data/repom/backups/*` → `data/repom/backups/`

### 影響を受けないファイル

- `src/fast_domain/` - 本体コードは変更不要
- `tests/` - テストコードは変更不要（自動的に新しい設定を使用）
- `submod/repom/` - repomのコード自体は変更不要（hookで制御）

---

## リスク評価

### 低リスク
- **既存機能への影響なし**: 設定変更のみで、コードロジックは不変
- **ロールバック容易**: DBファイルを戻せば元の状態に復旧可能
- **テストで検証可能**: 全テスト実行で動作確認

### 中リスク
- **データ移行ミス**: DBファイルの移動時にファイル名を間違える可能性
  - **対策**: dry-runスクリプトで事前確認、手動確認を徹底

### リスク軽減策

1. **バックアップ**: 実施前に`submod/repom/data/`全体をバックアップ
2. **段階的実施**: フェーズごとに動作確認
3. **自動テスト**: 各フェーズ後に全テスト実行
4. **ドキュメント**: 変更内容を詳細に記録

---

## 関連ドキュメント

- [Fast Domain Config](../../../src/fast_domain/config.py) - 現在の設定実装
- [Repom Config](../../../submod/repom/repom/config.py) - repom設定実装
- [Architecture Vision](../guides/architecture_vision.md) - プロジェクト方針

---

## 進捗管理

- [x] フェーズ 1-1: config_hook.py 実装 → config.pyに統合
- [x] フェーズ 1-2: .env ファイル作成
- [x] フェーズ 1-3: 動作確認スクリプト実行
- [x] フェーズ 2-1: DBファイル移動（ユーザー実施）
- [x] フェーズ 2-2: .gitignore更新
- [x] フェーズ 2-3: テスト・サーバー動作確認
- [x] フェーズ 3-1: README.md更新（必要に応じて）
- [x] フェーズ 3-2: config.py コメント追加（hook_config関数に実装済み）

## 実装結果

### アーキテクチャの改善
- `config_hook.py`をルート直下に作成するのではなく、`src/fast_domain/config.py`に`hook_config()`関数として統合
- `src/fast_domain/config_hook.py`の既存の`Config`基底クラスと`get_config_from_hook()`を活用
- `config.py`を設定値定義に専念させ、肥大化を防止

### 動作確認
- ✅ `scripts/check_config.py`実行成功
- ✅ 全27テスト成功
- ✅ repom data_path: `data/repom/`
- ✅ fast_domain data_path: `data/fast_domain/`
- ✅ DB配置: `data/repom/db.dev.sqlite3`

**最終更新:** 2025-11-17  
**担当:** AI + jjjun  
**完了:** 2025-11-17 - CONFIG_HOOK統合とconfig.pyリファクタリング完了
