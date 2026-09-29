# fast-domain

fast-domain は、`repom` を基盤とした FastAPI 向けのドメイン実装フレームワークです。  
CRUD エンドポイント、認証、Invoke タスク、Arq、assets、runtime info、files などを feature 単位で組み合わせて利用できます。

## まず読む資料

詳細な guide は [docs/guides/README.md](docs/guides/README.md) に集約しています。  
作業内容ごとの入口は次を参照してください。

- 全体の入口: `docs/guides/README.md`
- テストを書く: `docs/guides/testing/README.md`
- 設定や `CONFIG_HOOK` を触る: `docs/guides/config_hook.md`
- 新機能を追加する: `docs/guides/feature/feature_declaration_guide.md`
- デコレータを使う: `docs/guides/decorators/README.md`
- assets を触る: `docs/guides/assets/README.md`
- auth を触る: `docs/guides/auth/README.md`
- invoke を触る: `docs/guides/invoke/README.md`
- runtime info / files を触る: `docs/guides/info/README.md`, `docs/guides/files/README.md`
- AI (MCP) を触る: `docs/guides/ai/README.md`
- 他 project / package への修正提案を書く: `issuekit protocol` の
  cross-project proposal 手順

## セットアップ

開発・テスト用のセットアップ（CI と同じ構成）:

```bash
uv sync --all-extras --dev
```

素の `uv sync` や `uv sync --extra <name>` は、指定しなかった extra
（auth, assets, sqlite など）をすべてアンインストールするため、テストが import
エラーで失敗します。extra ごとのインストール手順は下流プロジェクト向けの
[docs/guides/installation.md](docs/guides/installation.md) にあります。

## 起動

```bash
uv run invoke server
```

または:

```bash
uv run python -m fast_domain.run
```

`CONFIG_HOOK` を使う場合:

```bash
export CONFIG_HOOK="myproject.config_hook:hook_config"
uv run invoke server
```

Windows PowerShell:

```powershell
$env:CONFIG_HOOK = "myproject.config_hook:hook_config"
uv run invoke server
```

## テスト

```bash
# 通常の実行（カバレッジなし・高速）
uv run pytest

# カバレッジ計測（opt in・htmlcov を生成）
uv run pytest --cov=src/fast_domain --cov-report=term-missing --cov-report=html
```

テスト実装の前に、必ず `docs/guides/testing/README.md` を確認してください。

## 現在の構成方針

- 実行時設定の最終形は `config.py` ではなく `CONFIG_HOOK` 適用後に決まる
- router / task / model の自動登録は feature declaration ベースで解決される
- feature ごとの詳細は `docs/guides/` に集約する
- ルート README は高レベルな入口に留める

## 主な機能

- CRUD decorators
- Authentication
- Invoke task integration
- Arq integration
- Assets
- Files
- Runtime info
- AI (MCP)

## 診断コマンド

runtime info の確認:

```bash
uv run fast-domain-info
```

Invoke 経由:

```bash
uv run invoke fast-domain.info
```

## 開発メモ

- config 関連の判断は `docs/guides/config_hook.md` を基準にしてください
- feature の追加や自動登録の判断は `docs/guides/feature/feature_declaration_guide.md` を基準にしてください
- テスト戦略は `docs/guides/testing/README.md` を基準にしてください
- 他 repo や downstream project への提案は、`issuekit protocol` を確認して
  `issuekit propose --to <project>` で対象プロジェクトの API 受信箱へ送ってください
