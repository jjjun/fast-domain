# Issue #037: info ルーター自動登録と機能別ルーティング登録基盤の整理

## ステータス
- **作成日**: 2026-03-27
- **完了日**: 2026-03-27
- **優先度**: 中
- **複雑度**: 中
- **状態**: ✅ 完了

## 背景

現在、サーバー起動時のルーター登録は `fast_domain.config.FastDomainConfig.get_router_paths()` と
`fast_domain.routes.discover_routers()` の組み合わせで実現されている。

調査結果:

1. ルーター収集の入口
- `get_router_paths()` が最終的なルーター探索対象パッケージ一覧を返す
- `discover_routers()` はその一覧を `repom._.discovery.import_from_packages()` に渡し、
  収集した `router` / `ROUTERS` を FastAPI に include する

2. 自動登録される機能（現状）
- auth: `config.auth.enable` が true のとき `fast_domain.auth` を追加
- tasks(invoke): `config.tasks.enable` が true のとき `fast_domain.invoke` を追加
- assets: `config.assets.enable` が true のとき `config.assets.router_path` を追加

3. 手動登録になっている機能（現状）
- info: `src/fast_domain/config_hook.py` で
  `config.add_router_path("fast_domain.info")` を直接追加している

このため、auth/assets のような「機能有効化に連動した自動登録」と info の設計が揃っていない。

## 問題

- `info` だけ `config_hook.py` 側の個別記述が必要で、設定責務が分散する
- 新しい機能を追加する際、`config_hook.py` へ都度 `add_router_path()` を書く運用になりやすい
- ルーティング登録の判断基準（enable フラグ / router_path / 優先順）が機能ごとに揃っていない

## 期待される動作

- info も auth/assets と同様に、機能設定だけで自動的にルーター探索対象へ入る
- 機能追加時に `config_hook.py` の手動 `add_router_path()` 依存を最小化できる
- サーバー起動時のルーター登録ポリシーが共通基盤として明文化される

## 最終ゴール

- model / router / task の 3 つを同じ思想の「共通宣言」から解決できる
- `config_hook.py` での個別手書き（`add_router_path()` / `task_packages` 列挙 / model location 追加）を段階的に不要化する
- ただし実装順序は router を最優先とし、task・model は後続フェーズで導入する

## Issue 運用方針（分割）

- 本 Issue #037 は **Umbrella Issue（方針と整合管理）** として維持する
- 実装は領域ごとに子 Issue へ分割する
- 推奨順序: Router -> Task -> Model -> Config Hook 最終整理

分割推奨理由:

- 起動コンテキストが異なるため（API 起動 / invoke 実行 / 共通モデルロード）、一括実装は回帰リスクが高い
- 先に router を安定化すると、以降の task/model の仕様比較がしやすい
- レビュー単位とテスト範囲を小さくできる

## 意思決定ログ（2026-03-27）

- info の有効化フラグ初期値は `True`（現行挙動維持）
- Router 自動登録の優先順位は「手動 `router_paths` を先、feature 自動追加を後（重複排除）」
- `config_hook.py` の後方互換期間は設けず、不要な手書きは段階的に削除する
- Task packages も Router と同じマージ規則を適用する（手動先行 + feature 自動後置 + 重複排除）
- model location の enable 判定は feature 単位で行う

## 共通宣言の推奨最小構成

推奨スキーマ名（最小）:

- `FeatureDeclaration`

推奨フィールド（最小）:

- `name: str`
- `enabled_attr: str`  # 例: "auth.enable", "assets.enable", "info.enable"
- `router_path: str | None`
- `task_packages: list[str]`
- `model_locations: list[str]`

推奨配置:

- `src/fast_domain/feature_registry.py`
  - `FeatureDeclaration` 定義
  - `DEFAULT_FEATURE_DECLARATIONS`（auth/assets/info/invoke など）
- `src/fast_domain/config.py`
  - 既存の `get_router_paths()` を registry 解決ロジックへ移行
  - 後続で `get_task_packages()` / `get_model_locations()` へ同じ解決ロジックを展開

設計意図:

- 宣言（What）を `feature_registry.py` に集約
- 解決（How）は `config.py` 側で担当
- API 起動 / invoke 実行 / model load の実行コンテキスト分離を維持しつつ、宣言形式だけ共通化

## 提案方針

### Phase 1: info の自動登録化

- `FastDomainConfig` に info 用設定を追加する（例: `info.enable`, `info.router_path`）
- `get_router_paths()` で info も enable 判定により追加する
- `config_hook.py` の `config.add_router_path("fast_domain.info")` は不要化または互換目的に限定する

### Phase 2: 機能別ルーティング登録基盤の共通化

- 「機能が有効なら router_path を登録する」共通ルールを抽象化する
- auth/assets/tasks/info を同一パターンで扱える構造に寄せる
- 可能なら registry 形式（feature -> enable 判定 -> router_path）を導入し、
  `get_router_paths()` の分岐増殖を抑える

### Phase 3: Task 登録基盤の共通化

- `config.tasks.task_packages` の手書き列挙を、feature 宣言ベースの集約へ移行する
- 既存の assets task package 自動追加ロジックと整合させる
- invoke 実行コンテキストでのみ必要な登録を分離し、API ルーター登録ロジックとは結合しない

### Phase 4: Model 設定基盤の共通化

- model location の追加方針を feature 宣言ベースで整理する
- API 起動・invoke 実行で共通して必要な model load 前提を明文化する

### Phase 5: config_hook 手書きの最終整理

- 互換維持に必要な最小項目を除き、`config_hook.py` での個別追加ロジックを削減する
- 共通宣言と merge 規則を最終仕様として固定する

## 実装計画

1. 現行の互換性確認
- 既存プロジェクトで `router_paths` を手動指定しているケースとの優先順位を確認
- `config_hook` 上書きとの競合を整理

2. 設計決定
- info 用 Config を追加するか、汎用機能設定に寄せるか決定
- `router_paths` 手動指定と自動追加のマージ規則（重複排除、順序）を確定
- 子 Issue の責務境界を定義（Router / Task / Model / Hook 整理）

3. 実装（Router から開始）
- `FastDomainConfig.get_router_paths()` の構造を共通化
- `config_hook.py` の手動 `add_router_path("fast_domain.info")` 依存を解消
- 必要に応じて docs/guides/config_hook.md と routes 周辺ドキュメントを更新

4. 実装（Task / Model）
- task packages の feature 宣言ベース集約
- model locations の feature 宣言ベース集約
- `config_hook.py` の task/model 手書きを段階的に縮小

5. テスト
- Unit: `get_router_paths()` の feature 有効/無効組み合わせ
- Integration: app 起動時に `/info` が自動登録されること
- Regression: auth/assets/tasks の既存自動登録が壊れていないこと
- Invoke 回帰: task 収集が従来通り動くこと
- Model 回帰: API / invoke の双方でモデルロードに問題がないこと

## 完了基準

- [x] info が config_hook の手動 add なしで自動登録される
- [x] auth/assets/tasks/info が同一方針でルーティング登録される
- [x] task packages が feature 宣言ベースで解決され、手書き列挙依存が減る
- [x] model locations が feature 宣言ベースで解決される
- [x] `config_hook.py` の手書き追加が最小化される
- [x] 手動 `router_paths` 指定との優先順位/マージ仕様が文書化される
- [x] 関連 Unit/Integration テストが追加され、既存テストが通る
- [x] 設定・設計ドキュメントに反映される

## 実装進捗ログ

### 2026-03-27 Router Phase 実装（第1弾）

- `InfoConfig` を導入し、`info.enable=True` / `info.router_path` を標準化
- `config_hook.py` から `config.add_router_path("fast_domain.info")` を削除
- `FeatureDeclaration` と `DEFAULT_FEATURE_DECLARATIONS` を追加
  - 追加ファイル: `src/fast_domain/feature_registry.py`
- `FastDomainConfig.get_router_paths()` を registry ベース解決へ移行
  - 手動 `router_paths` 先行
  - feature 自動追加は後置
  - 重複排除を維持
- router 解決の回帰防止として Unit Test を拡張

検証結果: 16 tests passed。

### 2026-03-27 Task Package Phase 実装（子 Issue B）

- `FeatureDeclaration` に `task_packages_attr: str | None` フィールドを追加
- `DEFAULT_FEATURE_DECLARATIONS` 更新:
  - `arq`: `task_packages=("fast_domain.arq.tasks",)` （静的、Arq task を独立 feature 化）
  - `assets`: `task_packages_attr="assets.task_packages"` （動的解決、ユーザー設定反映）
  - `info`: `task_packages=("fast_domain.info.tasks",)` （静的）
- `FastDomainConfig.get_task_packages()` を新規追加
  - 手動 `config.tasks.task_packages` 先行
  - feature 自動後置 / 重複排除
- `loader.py` の手動 assets チェックを削除 → `config.get_task_packages()` に一本化
- `config_hook.py` から `fast_domain.assets.tasks`, `fast_domain.info.tasks` を削除
  - `fast_domain.tasks` のみ手動維持（プロジェクト固有）
- `fast_domain.tasks.__init__` から `arq` import を削除
- `fast_domain.tasks.arq` ブリッジを削除し、Arq task の正規配置を `fast_domain.arq.tasks` に統一

検証結果: 553 tests passed。

### 2026-03-27 Model Location Phase 実装（子 Issue C）

- `FeatureDeclaration` に `model_locations_attr: str | None` フィールドを追加
- `DEFAULT_FEATURE_DECLARATIONS` 更新:
  - `auth`: `model_locations=("fast_domain.auth",)`
  - `tasks`: `model_locations=("fast_domain.invoke",)`
  - `assets`: `model_locations_attr="assets.model_location"`（動的解決）
- `FastDomainConfig.get_model_locations()` を新規追加
  - 手動 `config.model_locations` 先行
  - feature 自動後置 / 重複排除
- `config_hook.py` の `apply_model_settings()` から model location 手書き列挙を削除
  - FastDomainConfig では `config.get_model_locations()` に委譲
  - hook の適用順を整理し、feature enable 決定後に model 設定を適用
- `get_model_locations()` の Unit Test を追加

検証結果: 557 tests passed。

### 2026-03-27 Config Hook Cleanup Phase 実装（子 Issue D）

- `config_hook.py` から `config.tasks.task_packages=["fast_domain.tasks"]` を削除
- `FeatureDeclaration(name="tasks")` に `task_packages=("fast_domain.tasks",)` を追加
  - base task package も feature 宣言経由で解決
- `tests/unit_tests/invoke/test_loader.py` の前提コメントと無効化条件を更新

検証結果: 557 tests passed（再確認）。

### 2026-03-27 ドキュメント反映

- `docs/guides/config_hook.md` に router/task/model の優先順位・マージ仕様を追記
- `docs/guides/invoke/loader.md` を `config.get_task_packages()` ベースに更新
- `docs/guides/invoke/configuration.md` を `config.get_task_packages()` ベースに更新
- `docs/guides/assets/configuration.md` の model/task 解決説明を feature 解決仕様へ更新

## 子 Issue 作成ガイド（推奨）

- [x] 子 Issue A: Router 自動登録基盤 → `docs/issues/completed/037A_router_auto_registration_completed.md`
- [x] 子 Issue B: Task package 自動登録基盤 → `docs/issues/completed/037B_task_package_auto_registration.md`
- [x] 子 Issue C: Model location 自動登録基盤 → `docs/issues/completed/037C_model_location_auto_registration.md`
- [x] 子 Issue D: config_hook 手書き削減と互換整理 → `docs/issues/completed/037D_config_hook_manual_cleanup_and_compat.md`

本 Issue #037 は、上記子 Issue の設計一貫性と完了条件を管理する親チケットとして扱う。

## 調査メモ（2026-03-27）

- ルーター探索対象の決定: `src/fast_domain/config.py`
- ルーター探索/収集: `src/fast_domain/routes.py`
- 起動時 include: `src/fast_domain/__init__.py`
- info 手動追加の現行箇所: `src/fast_domain/config_hook.py`
- package 再帰インポートの基盤: `submod/repom/repom/_/discovery.py`

## 関連ドキュメント

- `docs/guides/config_hook.md`
- `docs/guides/decorators/README.md`（関連機能の公開 API 整理時に参照）
- `submod/repom/docs/guides/features/config_hook_guide.md`
