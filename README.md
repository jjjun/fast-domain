# fast-domain

fast-domain は、`repom` を基盤とした FastAPI 向けのドメイン実装フレームワークです。  
CRUD エンドポイント、認証、Invoke タスク、Arq、assets、runtime info、files などを feature 単位で組み合わせて利用できます。

## まず読む資料

guide の入口は [docs/guides/README.md](docs/guides/README.md) です。
作業の内容ごとに読む guide は、この入口から探してください。

AI エージェントは、作業を始める前に [AGENTS.md](AGENTS.md) を読んでください。
作業ルールと、作業の内容ごとに最初に確認する資料は、`AGENTS.md` にあります。

## セットアップ

clone や worktree を作った直後に、次のコマンドを上から順に実行します。

```bash
git submodule update --init --recursive
[ -f .env ] || cp .env.example .env
uv sync --all-extras --dev
pre-commit install
```

それぞれのコマンドが必要な理由と注意は、[AGENTS.md](AGENTS.md#clone-や-worktree-を作った直後に実行するコマンド) の
「clone や worktree を作った直後に実行するコマンド」にあります。
下流プロジェクトが extra を選んでインストールする手順は、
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
- Error log

## 診断コマンド

runtime info の確認:

```bash
uv run fast-domain-info
```

Invoke 経由:

```bash
uv run invoke fast-domain.info
```
