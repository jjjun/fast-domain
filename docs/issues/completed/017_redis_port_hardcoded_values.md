# Issue #017: Redis ポート設定のハードコード問題

## ステータス
- **作成日**: 2026-02-24
- **完了日**: 2026-02-24
- **優先度**: 中
- **複雑度**: 中
- **状態**: 完了 ✅

## 問題説明

### 現状の問題

Redis のポート設定が複数のファイルにハードコードされており、**Single Source of Truth (SSOT) 原則に違反**している。

#### 具体例

```python
# config_hook.py（唯一の設定箇所）
config.arq.redis_port = 6381
config.redis.port = 6381

# tests/unit_tests/test_arq_config_integration.py（ハードコード）
assert expected_port == 6381  # ❌ 設定変更時に修正漏れのリスク

# docs/guides/arq/arq_integration.md（ハードコード）
config.arq.redis_port = 6381  # ❌ ドキュメントと実装の乖離リスク
```

### 問題点

1. **保守性の低下**: ポート番号を変更する際、すべてのテスト・ドキュメントを修正する必要がある
2. **DRY 違反**: 同じ情報が複数箇所に散在
3. **乖離リスク**: 設定とテスト/ドキュメントの不整合が発生しやすい
4. **テストの脆弱性**: 具体的な値に依存したテストは、設定変更に弱い

## 期待される動作

### 理想的な設計

```python
# テスト: 具体的な値ではなく、設定の整合性を検証
assert config.arq.redis_port == repom_config.redis.port  # 統合性テスト
assert isinstance(config.arq.redis_port, int)  # 型テスト
assert 1 <= config.arq.redis_port <= 65535  # 範囲テスト

# ドキュメント: 具体的な値を避け、参照方法を説明
「config_hook.py で設定された値が使用されます」
```

## 実装計画

### Phase 1: テストコードの修正

#### 1-1. 単体テスト（値の検証が不要なもの）

**対象ファイル:**
- `tests/unit_tests/test_arq_config_integration.py`
- `tests/integration_tests/test_arq_pool_creation.py`

**修正方針:**
```python
# ❌ Before
def test_redis_port_from_repom_config(self):
    expected_port = repom_config.redis.port
    assert expected_port == 6381

# ✅ After（案A: シンプルな型チェック）
def test_redis_port_from_repom_config(self):
    """Redis port が repom_config から参照可能で、有効なポート番号か"""
    port = repom_config.redis.port
    assert isinstance(port, int)
    assert 1 <= port <= 65535

# ✅ After（案B: 統合性チェック）
def test_arq_uses_same_redis_port_as_repom(self):
    """arq と repom が同じ Redis ポートを使用しているか"""
    assert config.arq.redis_port == repom_config.redis.port
```

**判断基準:**
- 統合テスト → **案B**（arq と repom の統合性を検証）
- 単体テスト → **案A**（個別の設定値の妥当性を検証）

#### 1-2. Mock を使用するテスト

**対象ファイル:**
- `tests/unit_tests/arq/test_dependencies.py`
- `tests/unit_tests/test_fast_domain_info.py`

**修正方針:**
```python
# ❌ Before
mock_config.arq.redis_port = 6381

# ✅ After（案A: 任意の有効な値）
mock_config.arq.redis_port = 6379  # Mockなので任意の値でOK

# ✅ After（案B: 実際の設定値を使用）
from fast_domain.config import config
mock_config.arq.redis_port = config.arq.redis_port
```

**判断基準:**
- Mock テストは具体的な値に依存すべきではない → **案A推奨**
- ただし、実環境との整合性を重視する場合 → **案B**

#### 1-3. 統合テスト（実 Redis 接続）

**対象ファイル:**
- `tests/integration_tests/test_arq_integration.py`

**修正方針:**
```python
# ❌ Before
port=int(os.getenv("REDIS_PORT", "6381"))

# ✅ After（案A: 環境変数のみ）
port=int(os.getenv("REDIS_PORT", "6379"))  # デフォルトは標準ポート

# ✅ After（案B: config から取得）
from repom.config import config as repom_config
port=int(os.getenv("REDIS_PORT", str(repom_config.redis.port)))
```

**判断基準:**
- 環境変数での上書きを優先 → **案A**（CI/CD での柔軟性）
- config との整合性を優先 → **案B**

### Phase 2: ドキュメントの修正

#### 2-1. ガイドドキュメント

**対象ファイル:**
- `docs/guides/arq/arq_integration.md`
- `src/fast_domain/arq/__init__.py`（docstring）
- `src/fast_domain/config.py`（docstring）

**修正方針:**
```markdown
# ❌ Before
config.arq.redis_port = 6381

# ✅ After（案A: コメントで説明）
config.arq.redis_port = <PORT>  # 環境に応じて設定（例: 6379, 6381）

# ✅ After（案B: 実例は削除）
# config_hook.py で任意のポート番号を設定してください
# 例: config.arq.redis_port = 6379
```

**判断基準:**
- ドキュメントは**説明に徹するべき** → **案B推奨**
- 具体的な数値は「例」として明記

#### 2-2. Issue ドキュメント

**対象ファイル:**
- `docs/issues/active/028_invoke_arq_integration.md`

**修正方針:**
- 同上（案B推奨）

### Phase 3: コードコメントの改善

**対象ファイル:**
- `config_hook.py`

**修正方針:**
```python
# ✅ 現在（明示的で良い）
config.arq.redis_port = 6381  # repomと同じポート（Docker: 6381:6379）
config.redis.port = 6381

# 補足説明を追加（案）
# Note: arq と repom は同じ Redis コンテナを共有します。
# ポート番号を変更する場合は、両方を同じ値に設定してください。
config.arq.redis_port = 6381
config.redis.port = 6381
```

## 完了基準

### 必須条件

- [ ] テストがハードコードされたポート番号に依存していない
- [ ] すべてのテストが成功する（202テスト）
- [ ] カバレッジが維持される（74%以上）
- [ ] ドキュメントに具体的なポート番号がハードコードされていない（例示は除く）

### 検証方法

1. **config_hook.py のポート番号を変更してテストを実行**
   ```python
   # config_hook.py
   config.arq.redis_port = 6380  # 変更
   config.redis.port = 6380
   ```
   
2. **テストがすべて成功すること**
   ```bash
   poetry run pytest -v
   ```
   
3. **変更したファイル数が最小限であること**
   - 理想: config_hook.py のみ
   - 現実: テスト内の assertion も変更が必要（統合性テストの場合）

## 議論ポイント（実装前のすり合わせ）

### 1. テスト戦略

**質問:** 統合テストは具体的な値をテストすべきか、統合性をテストすべきか？

- **案A（統合性重視）**: `assert config.arq.redis_port == repom_config.redis.port`
  - ✅ SSOT 原則に従う
  - ❌ トートロジーに近い（当たり前のことをテスト）
  
- **案B（型・範囲重視）**: `assert isinstance(port, int) and 1 <= port <= 65535`
  - ✅ 意味のある検証
  - ❌ 統合性は検証しない

**推奨:** 
- 統合テスト → **案A**（arq と repom の統合を検証）
- 単体テスト → **案B**（個別の妥当性を検証）

### 2. Mock テストの値

**質問:** Mock テストで使用するポート番号は？

- **案A（任意の値）**: `mock_config.arq.redis_port = 9999`
  - ✅ Mock であることが明確
  - ❌ 非現実的な値はテストの意図を損なう可能性
  
- **案B（標準値）**: `mock_config.arq.redis_port = 6379`
  - ✅ 現実的
  - ❌ 標準値に依存（config_hook との乖離）
  
- **案C（実設定値）**: `mock_config.arq.redis_port = config.arq.redis_port`
  - ✅ 整合性が高い
  - ❌ Mock の独立性を損なう

**推奨:** **案B**（Mock は独立性とリアリティのバランス）

### 3. ドキュメントの方針

**質問:** ドキュメント内のサンプルコードに具体的な値を書くべきか？

- **案A（プレースホルダ）**: `config.arq.redis_port = <PORT>`
  - ✅ 汎用的
  - ❌ 読者が分かりにくい
  
- **案B（標準値 + 注記）**: `config.arq.redis_port = 6379  # 例: 6379, 6381`
  - ✅ 具体的で分かりやすい
  - ❌ 例示でもハードコード
  
- **案C（config_hook 参照を明記）**: 「config_hook.py で設定してください」
  - ✅ 実装に誘導
  - ❌ サンプルコードがない

**推奨:** **案B**（ドキュメントは分かりやすさ優先、「例」と明記）

### 4. 段階的実装 vs 一括実装

**質問:** Phase 1→2→3 と段階的に実装するか、一括で実装するか？

- **段階的実装:**
  - ✅ 影響範囲を限定できる
  - ✅ レビューしやすい
  - ❌ 時間がかかる
  
- **一括実装:**
  - ✅ 一度に完結
  - ❌ 影響範囲が大きい
  - ❌ レビューが大変

**推奨:** **段階的実装**（Phase 1 → 確認 → Phase 2 → 確認 → Phase 3）

## 関連ドキュメント

- [Testing Guide](../../guides/testing/README.md)
- [Arq Integration Guide](../../guides/arq/arq_integration.md)
- [Issue #014: Arq Redis Docker Automation](../completed/016_arq_redis_docker_automation.md)

## 参考: Single Source of Truth (SSOT)

> **SSOT 原則**: 情報は1箇所にのみ定義し、他の箇所はそれを参照する。
> 
> - ✅ `config.arq.redis_port = 6381`（唯一の定義）
> - ✅ `assert config.arq.redis_port == repom_config.redis.port`（参照）
> - ❌ `assert port == 6381`（重複定義）

## 次のステップ

1. **このIssueのレビュー**
   - 修正方針（案A/B/C）の選択
   - 完了基準の確認
   - 段階的実装 vs 一括実装の選択

2. **実装開始**
   - Phase 1（テストコード）から着手
   - 各 Phase 完了後にテスト実行・確認

3. **完了後**
   - `docs/issues/completed/017_redis_port_hardcoded_values.md` に移動
   - Issue README を更新


