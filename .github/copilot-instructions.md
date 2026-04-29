# GitHub Copilot Instructions for fast-domain

## 基本方針

このリポジトリの実装事実は `docs/guides/` を基準に判断してください。  
設定名、feature 構成、読み順、推奨運用は、まず [../docs/guides/README.md](../docs/guides/README.md) を参照します。

このファイルは Copilot 向けの補助指示です。  
長い仕様説明はここに重複記載せず、guide への入口と Copilot 向けの振る舞いだけを持たせます。

## 最初に参照する資料

### 全体の入口

- [Guides Index](../docs/guides/README.md)

### テストを書くとき

- [Testing Guide](../docs/guides/testing/README.md)
- 必要に応じて [Basic Testing](../docs/guides/testing/basic_testing.md)
- 必要に応じて [Async Testing](../docs/guides/testing/async_testing.md)
- assets 変更時は [Assets Testing](../docs/guides/testing/assets_testing.md)

### 設定や `config_hook` を触るとき

- [Config Hook Guide](../docs/guides/config_hook.md)
- （`submod/repom` が存在する環境では）[repom Config Hook Guide](../submod/repom/docs/guides/features/config_hook_guide.md)

### 新機能を追加するとき

- [Feature Declaration Guide](../docs/guides/feature/feature_declaration_guide.md)

### CRUD デコレータを使うとき

- [Decorators Guide](../docs/guides/decorators/README.md)

### feature ごとの入口

- [Assets Guide](../docs/guides/assets/README.md)
- [Auth Guide](../docs/guides/auth/README.md)
- [Invoke Guide](../docs/guides/invoke/README.md)
- [Runtime Info Guide](../docs/guides/info/README.md)
- [Files Guide](../docs/guides/files/README.md)

### 他 package / project への修正提案を書くとき

- [Proposals README](../docs/proposals/README.md)
- [Proposal Template](../docs/proposals/_template.md)

## Copilot 向けの補助ルール

### 1. 実装事実を推測しない

- `config.py` だけで最終設定を断定しない
- 過去の設定名や古いサンプルをそのまま提案しない
- guide とコードが食い違う場合は、現行コードを優先して提案する

### 2. 小さく安全な提案を優先する

- 既存パターンに沿った差分を優先する
- 大きなリファクタ提案より、現行設計に沿った具体的変更を優先する
- feature 追加時は declaration, config, tests, docs の抜け漏れを確認する

### 3. テスト観点を含める

- Mock と実 DB の使い分けは `Testing Guide` 基準で考える
- async / sync のセッション混在を避ける
- assets では serializer / service / API の責務分離を前提に提案する

### 4. 文字化け対応

- 文字化けを含む文章をそのまま再利用しない
- 必要なら UTF-8 前提で日本語の文章として書き直す

### 5. proposal の切り分け

- `fast-domain` だけで完結しない論点は `docs/proposals/` での文書化を検討する
- downstream project / 関連 package に共有する文書は `docs/proposals/README.md` の命名規則に従う
- proposal が fast-domain 内部の具体タスクになったら `docs/issues/active/` へ整理する

## 注意事項

- Codex 向けの作業ルールは `AGENTS.md`
- Copilot 向けの役割は、guide を参照しながら小さく正確な提案を行うこと

---

**最終更新:** 2026-04-29
