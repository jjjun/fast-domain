# Issue: `fast_domain.shared` モジュールの削除

## ステータス
- **作成日**: 2026-04-18
- **完了日**: 2026-04-18
- **優先度**: 低
- **複雑度**: 低

## 問題説明

`src/fast_domain/shared/__init__.py` は `include_shared_routes()` と `DEFAULT_SHARED_ROUTERS` を提供するラッパーモジュールだが、実体は `file_router` を `app.include_router()` に渡すだけの 3 行程度の処理しか持たない。

- `fast_domain.shared` を import しているのは `fast_domain/__init__.py` の `create_app()` 内の 1 箇所のみ
- テスト・docs・外部プロジェクト（mine-py）からの直接参照はなし
- `shared/` という名前が将来の拡張を示唆しているが、現在は空の器でしかない

## 期待される動作

`create_app()` 内で `file_router` を直接 `include_router()` し、`shared/` モジュールを削除する。  
動作は完全に同等で、不要な間接層がなくなる。

## 方針決定

**選択肢 A（両方削除）** を採用する。

- `include_shared: bool` / `shared_routers` パラメータは両方削除
- `file_router` は fast-domain の必須機能（ファイル配信）なので常時登録
- テスト・mine-py で両パラメータを使っている箇所はゼロのため破壊的変更なし

## 実装計画

1. `src/fast_domain/__init__.py` の `create_app()` を修正
   - `include_shared: bool` / `shared_routers` パラメータを削除
   - `from fast_domain.shared import include_shared_routes` を削除
   - `from fast_domain.files.api.routes import router as file_router` を追加（関数内）
   - `if include_shared: include_shared_routes(...)` を `app.include_router(file_router)` に置き換え
2. `src/fast_domain/shared/` ディレクトリを削除
3. テスト実行で動作確認

## 完了基準

- `src/fast_domain/shared/` が存在しない
- `create_app()` が既存のテストをすべてパスする
- mine-py 含む外部プロジェクトへの影響なし

## 調査結果メモ

- `src/fast_domain/shared/__init__.py` のみ（`__pycache__` 除く）
- 参照箇所: `src/fast_domain/__init__.py` L64, L91-92 のみ
- mine-py プロジェクト内に `fast_domain.shared` の参照なし

## 関連ドキュメント

- [src/fast_domain/shared/__init__.py](../../../src/fast_domain/shared/__init__.py)
- [src/fast_domain/__init__.py](../../../src/fast_domain/__init__.py)
