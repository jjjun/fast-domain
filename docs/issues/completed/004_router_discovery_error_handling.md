# Issue #004: ルーター読み込みのエラーハンドリング改善

## ステータス
- **作成日**: 2025-11-18
- **完了日**: 2025-11-18
- **状態**: ✅ 完了
- **優先度**: 中
- **複雑度**: 低
- **種類**: 品質改善・エラーハンドリング

## 問題説明

現在の `discover_routers()` では、エラーが発生しても適切なログ出力がなく、本番環境で問題に気づきにくい。

### 具体的な問題

#### 1. print() による出力の問題
```python
# src/fast_domain/routes.py
try:
    package = importlib.import_module(path)
except ImportError as e:
    print(f"Warning: Could not import module '{path}': {e}")  # ← 問題
    continue
```

**問題点:**
- 本番環境（systemd/Docker）ではログファイルを確認しないと見えない
- ログレベルによる制御ができない
- FastAPIのログと統合されていない
- スタックトレースが記録されない

#### 2. エラーの握りつぶし
```python
for item_name in dir(package):
    try:
        item = getattr(package, item_name)
        # ...
    except Exception:
        continue  # ← 何のエラーか分からない
```

**問題点:**
- どのルーターファイルでエラーが起きたか不明
- エラーの種類（ImportError, AttributeError, SyntaxError）が分からない
- デバッグが困難

#### 3. 複数パスからの読み込み失敗の検出不足
- 一部のパスで失敗しても気づかない
- どのパスが成功/失敗したか分からない
- 全てのパスで失敗しても処理が続行される

## 期待される動作

### 1. logging モジュールの使用
```python
import logging

logger = logging.getLogger(__name__)

def discover_routers(config: FastDomainConfig) -> list[APIRouter]:
    logger.info(f"Discovering routers from paths: {paths}")
    
    for path in paths:
        try:
            routers.extend(_discover_routers_from_path(path))
        except Exception as e:
            logger.error(f"Failed to discover routers from '{path}': {e}", exc_info=True)
            # エラーを記録して続行
    
    logger.info(f"Discovered {len(routers)} routers total")
```

### 2. 詳細なエラーログ
- どのパスで失敗したか
- どのファイルで失敗したか
- 何のエラーか（種類）
- スタックトレース

### 3. 統計情報のログ出力
```python
logger.info(f"Discovered {len(routers)} routers from {len(paths)} paths")
logger.info(f"Success: {success_count}, Failed: {failed_count}")
```

## 実装計画

### Phase 1: logging モジュール導入
1. `src/fast_domain/routes.py` に logger 追加
2. print() を logger.error/warning/info に置き換え
3. exc_info=True でスタックトレース記録

### Phase 2: エラーハンドリング改善
1. `_discover_routers_from_path()` 内部関数を作成
2. 各エラーを個別にハンドリング
3. 成功/失敗のカウント

### Phase 3: テストの追加
1. ログ出力のテスト
2. エラー時の挙動テスト
3. 複数パスでの失敗検出テスト

## 完了基準

- [x] logging モジュールを使用
- [x] エラーメッセージが詳細で分かりやすい
- [x] スタックトレースが記録される
- [x] 本番環境でもログファイルに記録される
- [x] テストでログ出力を検証
- [x] ドキュメント更新

## 完了結果

### 実装内容

1. **logging_config.py 作成**
   - 中央集約的なログ設定モジュール
   - config.log_file_path を使用したファイル出力
   - コンソール出力とファイル出力の両対応
   - 環境変数（LOG_LEVEL）でログレベル制御

2. **routes.py 改善**
   - logger インスタンス追加
   - 詳細なログ出力（INFO, DEBUG, ERROR）
   - エラー時のスタックトレース記録（exc_info=True）
   - パッケージ/モジュールごとの成功/失敗カウント

3. **run.py でログ初期化**
   - アプリケーション起動時に setup_logging() を呼び出し
   - config.log_file_path を使用

4. **テストの追加**
   - tests/unit_tests/test_logging.py (5テスト)
   - ログファイル出力、ディレクトリ自動作成、ログレベル制御を検証

### テスト結果

```
================================== 72 passed in 0.83s ==================================
```

- **テスト総数**: 72テスト（67 → 72、+5テスト）
- **成功率**: 100%
- **実行時間**: 0.83秒

## 参考資料

- Python logging: https://docs.python.org/3/library/logging.html
- FastAPI logging: https://fastapi.tiangolo.com/tutorial/middleware/#logging

## 関連Issue

- ユーザー報告: 「読み込まれていないルーティングがある」
- 原因: エラーが出ているのに気づいていない可能性

## メモ

- print() は出力されるが、本番環境では見えにくい
- systemd/Docker ではログファイルやjournalctl確認が必要
- logging を使うことで統一的なログ管理が可能

---

**最終更新:** 2025-11-18
**担当:** AI + jjjun
