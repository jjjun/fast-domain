---
id: 130
title: Poetry から uv へのパッケージマネージャ移行
status: completed
priority: medium
complexity: 高
created: 2026-05-17
completed: 2026-05-17
---

# Issue #130: Poetry から uv へのパッケージマネージャ移行

## ステータス
- **作成日**: 2026-05-17
- **優先度**: 中
- **複雑度**: 高

## 問題説明

現在 `fast-domain` は Poetry をパッケージマネージャ・依存解決ツールとして利用している。
これを `uv` に置き換えたい。

uv は Poetry に比べて以下の利点がある:
- インストール / lock 解決が大幅に高速
- PEP 621 / PEP 735 など標準仕様への準拠が強い (`[project]` / `[dependency-groups]`)
- 仮想環境の作成・Python 実行系の管理まで一貫してカバー
- CI / dependabot との親和性が向上する余地がある

一方で、現状は以下のように Poetry 依存が広範に残っている:

### 1. `pyproject.toml` の構造
- `[project]` で `dynamic = ["dependencies"]` を宣言しつつ、実体は `[tool.poetry.dependencies]` に書かれている
- `[tool.poetry.group.dev.dependencies]` で dev 依存を管理している
- `[tool.poetry]` で `packages` / `include` を宣言している
- `build-system` は `poetry-core` を利用している
- caret 記法 (`^x.y.z`) など Poetry 固有のバージョン指定が多い
- path develop 依存: `repom = { path = "./submod/repom", develop = true }`
- optional dependency: `arq = { version = "^0.28.0", optional = true }` + `[project.optional-dependencies]`

### 2. lock ファイル
- ルートに `poetry.lock` が存在する

### 3. コード内の `poetry run ...` ハードコード
- `src/fast_domain/auth/ops.py:358` — エラーメッセージ内の案内文
- `src/fast_domain/alembic/manager.py:180-181` — 初期化後の案内出力
- `src/fast_domain/arq/tasks/tasks.py:39` — `c.run(f"poetry run arq {module_path}", ...)`
- `src/fast_domain/invoke/decorators.py:106,111` — docstring / サンプル
- `src/fast_domain/tasks/repom/__init__.py:19,36,67,71,89,93,198,223` — Alembic / repository debug を `c.run("poetry run ...")` で起動
- `src/fast_domain/scripts/powershell/fast-domain-profile.ps1:46,66` — `poetry run invoke ...` を直接呼び出し

### 4. ドキュメント / AI agent 指示
- `CLAUDE.md` / `AGENTS.md` / `.github/copilot-instructions.md` の Runtime E2E セクションが `poetry run e2e ...` を提示
- `docs/guides/**` の多数 (testing, assets, arq, invoke, info, dependency_audit, postgres_docker, production, architecture_vision, config_hook, auth など) が `poetry run ...` を例示
- `README.md` のセットアップ / 起動 / テスト節も `poetry install` / `poetry run ...` を案内

### 5. その他
- `.vscode/tasks.json` の `🚀api_server` / `🧪Pytest/all` が `poetry run ...` を呼ぶ
- `_.python-version` (Python 3.12.8) は uv `.python-version` に流用可能だがファイル名が独自

### 6. 依存 submodule との関係
- `submod/repom` も Poetry を利用しているが、本 issue では fast-domain のみを対象とする
- repom 側は path develop 依存として参照するだけなので、repom 自身が Poetry のままでも uv 側から editable インストールできる (`[tool.uv.sources]` の `editable = true`)
- repom への提案が必要になった場合は `docs/proposals/` に別文書として整理する

## 期待される動作

- `uv sync` で全依存 (dev + optional `arq` 含む) と repom の editable インストールが完結する
- `uv run server` / `uv run pytest` / `uv run invoke ...` / `uv run e2e ...` で従来と同等の操作が可能
- `poetry.lock` を削除し、`uv.lock` を新たに commit する
- `pyproject.toml` から `[tool.poetry.*]` セクションを全て撤去し、build-backend を非 Poetry (例: `hatchling`) に置き換える
- ドキュメント・コード内のサンプル / 案内文 / VSCode tasks の `poetry run` 呼び出しを `uv run` に統一する
- AI agent 向け instructions (CLAUDE / AGENTS / Copilot) でも `uv` ベースの案内に揃える
- CI や local 開発ワークフローで Poetry が不要になる

## 実装計画

### Phase 1: 事前調査と意思決定
1. `uv` バージョン要件と `requires-python = ">=3.12,<4.0"` の整合性確認
2. build-backend 選定 (`hatchling` を第一候補、`flit-core` / `setuptools` も検討)
   - `[tool.poetry] packages = [{ include = "fast_domain", from = "src" }]` 相当を hatchling 表記に変換
   - `[tool.poetry] include = ["src/fast_domain/scripts/powershell/*.ps1"]` 相当も移行
3. `[project.scripts]` (`server` / `e2e` / `fast-domain-info` / `asset-runtime-check`) は PEP 621 標準なのでそのまま流用可能なことを確認
4. dev 依存の置き場所を決定: `[dependency-groups] dev = [...]` (PEP 735) を採用予定
5. path 依存 (`repom`) の表記方法を決定: `[tool.uv.sources] repom = { path = "./submod/repom", editable = true }` + `[project] dependencies` に `"repom"` を追加

### Phase 2: pyproject.toml 書き換え
1. `[project]` の `dynamic = ["dependencies"]` を削除し、`dependencies = [...]` を実値で記述
   - caret 記法を PEP 440 形式 (`>=x.y.z,<X+1.0.0` 等) へ変換
2. `arq` の optional は `[project.optional-dependencies] arq = ["arq>=0.28,<0.29"]` で表現
3. `[dependency-groups] dev = [...]` を新設し、Poetry の dev group を移植
4. `[tool.poetry.*]` セクションを全削除
5. `[build-system]` を `requires = ["hatchling"]` / `build-backend = "hatchling.build"` に変更
6. `[tool.hatch.build.targets.wheel]` で `packages = ["src/fast_domain"]` と PowerShell スクリプトの artifact 包含設定

### Phase 3: lock / 仮想環境
1. `uv lock` で `uv.lock` を生成
2. `uv sync --all-extras --all-groups` (または同等) で開発環境を構築し、全依存が解決できることを確認
3. `poetry.lock` を削除
4. `_.python-version` → `.python-version` への整理を検討 (uv が自動認識する)

### Phase 4: コード / スクリプト内の `poetry run` 置換
1. `src/fast_domain/tasks/repom/__init__.py` の Alembic 呼び出しを `uv run alembic ...` または `c.run("alembic ...")` (現在の virtualenv 前提) へ置換
2. `src/fast_domain/arq/tasks/tasks.py` の `poetry run arq` を同様に置換
3. `src/fast_domain/invoke/decorators.py` の docstring / サンプル更新
4. `src/fast_domain/auth/ops.py` の案内文を `uv run invoke auth.generate-rs256-keypair` に更新
5. `src/fast_domain/alembic/manager.py` の出力案内を `uv run alembic ...` に更新
6. `src/fast_domain/scripts/powershell/fast-domain-profile.ps1` を `uv run invoke ...` 呼び出しに変更
7. `.vscode/tasks.json` の `poetry run ...` を `uv run ...` に変更
8. `tasks.py` / `invoke.yaml` への影響なしを確認 (現状 Poetry 呼び出しなし)

### Phase 5: ドキュメント / AI agent 指示の更新
1. `README.md` のセットアップ / 起動 / テスト節を `uv sync` / `uv run server` / `uv run pytest` に書き換え
2. `CLAUDE.md` / `AGENTS.md` / `.github/copilot-instructions.md` の Runtime E2E 例を `uv run e2e ...` に更新
3. `docs/guides/**` の `poetry run ...` を一括置換 (testing, assets, arq, invoke, info, auth, postgres_docker, production, architecture_vision, config_hook, dependency_audit など)
4. `docs/guides/dependency_audit.md` は Poetry virtualenv を前提とした文面なので uv 環境向けに改訂
5. `docs/guides/testing/async_testing.md` の `poetry add --group dev pytest-xdist` を `uv add --group dev pytest-xdist` に置換

### Phase 6: 検証
1. クリーンな環境で `uv sync --all-extras --all-groups` → `uv run pytest` が green
2. `uv run server` / `uv run fast-domain-info` / `uv run invoke --list` が動作
3. assets / YouTube 系を変更しないので runtime E2E は必須ではないが、可能なら `uv run e2e all` を試行
4. `uv build` で wheel / sdist がビルドできること
5. PowerShell プロファイル (`fast-domain-profile.ps1`) のタブ補完を Windows で確認
6. consumer project (例: `mine-py`) への移行が必要な場合は `docs/proposals/` に提案文書を起票

### Phase 7: クリーンアップ
1. `poetry.lock` 削除
2. Poetry 関連の dependabot / CI 設定が他リポジトリにあれば洗い出し (本 repo の `.github/` には workflows なし)
3. CHANGELOG 的な情報を `docs/issues/completed/` 移動時に補足

## 完了基準

- `pyproject.toml` から `[tool.poetry.*]` と `poetry-core` 参照が消えている
- `poetry.lock` が削除され、`uv.lock` が commit されている
- `uv sync` → `uv run pytest` がクリーンな checkout から完走する
- `uv run server` / `uv run invoke --list` / `uv run fast-domain-info` / `uv run e2e ...` が起動する
- リポジトリ内の `poetry` 文字列は次の例外を除き残っていない:
  - 過去 issue (`docs/issues/completed/**`) — 履歴として温存
  - `submod/repom/**` — 別 repository
  - 過去 proposal — 履歴として温存
- README / CLAUDE.md / AGENTS.md / Copilot instructions / 主要 guide が uv ベースに改訂されている
- VSCode tasks / PowerShell プロファイルが uv 呼び出しになっている

## リスク / 注意点

- **caret → PEP 440 変換の取りこぼし**: `^0.28.0` のような 0.x caret の解釈に注意 (Poetry の `^0.28.0` は `>=0.28.0,<0.29.0`)
- **path develop 依存**: `[tool.uv.sources]` を使わないと PyPI から `repom` を取りに行ってしまうため、必ず source 表記を併記する
- **build artifact**: hatchling 移行時に PowerShell スクリプト (`src/fast_domain/scripts/powershell/*.ps1`) が wheel に含まれるか要確認
- **consumer project の追随**: `mine-py` などが fast-domain を path / git 依存で参照している場合、向こうも uv 化が必要かもしれない (proposal 検討)
- **dev フロー周知**: Poetry を継続使用している開発者がいる場合の移行手順 / FAQ を README で補足する
- **`invoke` 配下のコマンド**: 既に virtualenv が active な前提で動くため、`c.run("alembic ...")` のように `uv run` 前置を省略するか、`c.run("uv run alembic ...")` にするかを統一基準で決める (推奨: 現 venv 前提の素の呼び出し)

## 関連ドキュメント

- `pyproject.toml`
- `README.md`
- `CLAUDE.md` / `AGENTS.md` / `.github/copilot-instructions.md`
- `docs/guides/dependency_audit.md`
- `docs/guides/testing/README.md`
- `docs/guides/testing/async_testing.md`
- `docs/guides/testing/assets_testing.md`
- `docs/guides/arq/README.md`
- `docs/guides/invoke/README.md`
- `docs/guides/info/README.md`
- `docs/guides/auth/README.md`
- `docs/guides/postgres_docker.md`
- `docs/guides/production.md`
- `docs/guides/architecture_vision.md`
- `docs/guides/config_hook.md`
- `.vscode/tasks.json`
- `src/fast_domain/tasks/repom/__init__.py`
- `src/fast_domain/arq/tasks/tasks.py`
- `src/fast_domain/invoke/decorators.py`
- `src/fast_domain/auth/ops.py`
- `src/fast_domain/alembic/manager.py`
- `src/fast_domain/scripts/powershell/fast-domain-profile.ps1`
