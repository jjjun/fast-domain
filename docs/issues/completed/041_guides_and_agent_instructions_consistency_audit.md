# Issue: guides / エージェント向け指示の整合性監査と再編

## ステータス
- **作成日**: 2026-03-28
- **完了日**: 2026-03-28
- **状態**: ✅ 完了
- **優先度**: 中
- **複雑度**: 中

## 問題説明

`docs/guides/`、`AGENTS.md`、`.github/copilot-instructions.md` を現行実装と照合したところ、次の問題が見つかった。

### 1. 実装とズレたサンプルコード・設定名が残っている

- `docs/guides/testing/basic_testing.md`
  - `@create_endpoint()` のように repository class なしで使う古いサンプルが残っている
  - `repository=None` を直接受ける例、`result.value` / `result.error` を前提にした例が残っている
  - 現行実装の [`src/fast_domain/endpoints/create.py`](../../../src/fast_domain/endpoints/create.py) は `create_endpoint(repository_class, ...)` 前提で、戻り値も標準 dict レスポンス
- `docs/guides/auth/README.md`
  - `config.enable_auth`, `config.auth_secret_key`, `config.auth_user_model_location`, `config.auth_create_default_user` など、現行の `AuthConfig` に存在しない旧設定名が残っている
  - 初期管理者作成まわりの説明が、現行の [`docs/guides/auth/default_user_creation.md`](../../guides/auth/default_user_creation.md) と食い違っている
  - 現行実装の [`src/fast_domain/auth/config.py`](../../../src/fast_domain/auth/config.py) は `config.auth.*` 配下で管理

### 2. テストガイドとエージェント指示の導線が食い違っている

- `AGENTS.md` / `.github/copilot-instructions.md` では「テスト時は `docs/guides/testing/README.md` を最初に読む」と明示
- 一方で [`docs/guides/testing/README.md`](../../guides/testing/README.md) 自体は「`basic_testing.md` を先に読む」としている
- どちらを入口にすべきかが二重化しており、エージェントごとに解釈が分かれる

### 3. 参照ガイドの不足がある

- `fast_domain.info` は feature registry に登録され、[`src/fast_domain/info/routes.py`](../../../src/fast_domain/info/routes.py) に `/info` 実装があるが、`docs/guides/info/` は存在しない
- `fast_domain.files` には [`src/fast_domain/files/routers.py`](../../../src/fast_domain/files/routers.py) と [`src/fast_domain/files/config.py`](../../../src/fast_domain/files/config.py) があるが、`docs/guides/files/` は存在しない
- `AGENTS.md` と `.github/copilot-instructions.md` も、auth / invoke 以外の有効機能については参照先の粒度が揃っておらず、feature ごとの入口が不足している

### 4. 指示ファイルの重複が大きく、すでにドリフトが始まっている

- `AGENTS.md` と `.github/copilot-instructions.md` は内容の大半が重複している
- 片方だけ更新された痕跡があり、将来的にさらに不整合が増えるリスクが高い
- 例:
  - 最終更新日が異なる
  - guide の列挙粒度が異なる
  - `docs/guides/README.md` 側で増えている guide 群が、指示ファイルでは十分に整理されていない

### 5. 旧ドキュメント名への参照が残っている

- [`src/fast_domain/testing.py`](../../../src/fast_domain/testing.py)
- [`tests/conftest.py`](../../../tests/conftest.py)

上記に `docs/guides/testing_guide.md` という旧パス参照が残っている。実ファイルは `docs/guides/testing/README.md` 配下構成へ移行済み。

### 6. ルート README も現行構成とズレている

- [`README.md`](../../../README.md) に、現行 config 構成と合わない説明が残っている
- 例:
  - `config.upload_path` のような旧来の説明
  - 既定ルーターやデフォルト挙動の説明が、feature registry / config hook 前提の現行構成と揃っていない
  - `docs/guides/README.md` と役割分担が曖昧で、入口情報が分散している
- ルート README は利用者・開発者双方の最初の入口になりやすいため、guide 再編と合わせて整理する必要がある

## 期待される動作

- ガイドのサンプルコードが現行 API / Config と一致している
- エージェント向け指示が、実際に読むべき guide の入口を一意に示している
- デフォルト有効または主要 feature には最低限の guide 入口が存在する
- 重複するエージェント指示は、共通の事実とツール固有ルールに分離され、更新漏れが起きにくい
- 旧パス・旧設定名・互換説明のうち、現行判断を曇らせるものは整理されている

## 整理方針

本件では、`AGENTS.md` を正本にして `.github/copilot-instructions.md` を従属させる、という単純な一本化は行わない。

理由:

- `AGENTS.md` は Codex 向けの運用指示を持つ
- `.github/copilot-instructions.md` は Copilot 向けの運用指示を持つ
- 出力スタイル、自律性、提案粒度などはツールごとに最適化したい

一方で、次のような「実装事実」は両者で一致している必要がある。

- 最初に読むべき guide の入口
- feature 構成
- 現在の設定名
- 現在の推奨運用
- 廃止済みの旧パス・旧API・旧設定名

そのため、整理方針は次の通りとする。

### 方針 1. 共通の事実は guides 側に寄せる

- 読み順
- feature ごとの入口
- 現在の設定名
- 実装依存の注意事項

これらは `docs/guides/README.md` および feature guide 群を基準に管理する。

### 方針 1.5. ルート README は「外向けの入口」に寄せる

`README.md` は次の役割に絞る。

- プロジェクト概要
- セットアップ / 起動 / 基本的なテスト方法
- 詳細 guide への入口
- 主要 feature への短い案内

詳細な実装ルールや agent 向けの長い説明は `docs/guides/` / `AGENTS.md` / `.github/copilot-instructions.md` に委譲する。

### 方針 2. ツール固有ルールだけを各指示ファイルに残す

`AGENTS.md` / `.github/copilot-instructions.md` には次を残す。

- 出力スタイル
- 作業姿勢
- 変更の進め方
- レビュー観点
- そのツール特有の注意事項

逆に、実装事実の長い再記述は極力避け、guide への参照に寄せる。

### 方針 3. 共通化は「削除」ではなく「責務分離」で行う

- Codex と Copilot で期待動作が違う箇所は分けてよい
- ただし、同じ内容を両方に長文で持つ状態は避ける
- 差分が意図的かどうかを説明できる構成にする

### 方針 4. guide 未整備の feature は入口を先に作る

`info` や `files` のように実装はあるが guide 入口がない feature は、agent 指示整理より前に、少なくとも参照可能な入口を用意する。

### 方針 5. 文字化けが強いファイルは再作成を許容する

- 文字化けやエンコーディング不整合が強いファイルは、部分修正より全面再作成を優先してよい
- ただし内容は現行実装に合わせて整理し直し、日本語で書き直す
- 「壊れた文字列を温存したまま追記する」より、「日本語で読み直せる状態に戻す」ことを優先する

## 想定する構成

### `docs/guides/README.md`

- guides 全体の index
- feature ごとの入口
- 「どの作業でどの guide を最初に読むか」のルール

### `README.md`

- リポジトリ入口としての最小説明
- セットアップ / 起動 / テストの導線
- `docs/guides/README.md` への明確な誘導
- 現行 config / feature 構成と矛盾しない高レベル説明

### feature guide

- `testing`, `config_hook`, `feature`, `assets`, `decorators`, `auth`, `invoke`, `info`, `files` など
- 実装事実と現行 API の説明を保持

### `AGENTS.md`

- Codex 固有の作業ルール
- 参照すべき guides の短い入口
- 長い feature 説明は持たない

### `.github/copilot-instructions.md`

- Copilot 固有の作業ルール
- 参照すべき guides の短い入口
- 実装事実の長い再記述は持たない

## 設計判断メモ

この issue では、エージェント向け指示ファイルの整理を次の観点で評価する。

1. 実装事実の正しさ
2. エージェントが迷わず辿れる入口の明確さ
3. ツール固有の最適化を損なわないこと
4. 将来の更新コストの低さ
5. 差分が意図的か説明可能であること
6. 文字化けや読みにくさを残さないこと

## 実装計画

1. `docs/guides/testing/basic_testing.md` と `docs/guides/auth/README.md` の古いサンプルと設定名を現行実装に合わせて更新する
2. `docs/guides/README.md` を、作業種別ごとの入口を示す index として整理する
3. `README.md` を外向け入口として整理し、guide への導線を明確にする
4. `docs/guides/testing/README.md` と `AGENTS.md` / `.github/copilot-instructions.md` の読み順・入口方針を統一する
5. `info` / `files` の guide を新設するか、少なくとも `docs/guides/README.md` と agent 指示から到達可能な入口を用意する
6. `AGENTS.md` と `.github/copilot-instructions.md` の責務分担を決め、共通事実の再記述を減らす
7. `testing_guide.md` などの旧参照を `docs/guides/testing/README.md` 系に置換する
8. 文字化けが強いファイルは UTF-8 前提で日本語に再作成する

## 完了基準

- `README.md` が外向け入口として整理され、`docs/guides/README.md` へ適切に誘導している
- `docs/guides/` の主要 guide が現行実装と一致する
- AI エージェントが feature ごとに入口 guide を辿れる
- `AGENTS.md` と `.github/copilot-instructions.md` の差分が意図的なものだけになり、差分理由を説明できる
- 共通の実装事実が guides 側にまとまり、agent 指示側での長文重複が減る
- 旧設定名・旧パス・旧サンプルの残存箇所が解消される
- 文字化けした説明を温存せず、日本語で読める状態に戻っている
- 必要なら `docs/guides/README.md` の index も更新される

## 対応結果

- `README.md` を外向けの入口として再整理し、guide への導線を集約した
- `docs/guides/README.md` を guides 全体の index として再構成した
- `docs/guides/testing/README.md` と `docs/guides/testing/basic_testing.md` を現行実装ベースで整理した
- `docs/guides/auth/README.md` と `docs/guides/auth/default_user_creation.md` の旧設定名・旧説明を現行 `config.auth.*` に合わせて更新した
- `docs/guides/info/README.md` と `docs/guides/files/README.md` を追加し、feature ごとの入口不足を解消した
- `AGENTS.md` と `.github/copilot-instructions.md` を再整理し、共通の実装事実は guides 参照へ寄せ、ツール固有ルールのみを残した
- `src/fast_domain/testing.py`、`tests/conftest.py`、関連テスト内の旧 `testing_guide.md` 参照を更新した
- `src/fast_domain/auth/decorators.py` の認証有効判定を `config.auth.enable` に修正した
- `src/fast_domain/auth/config.py` の初期管理者 default を実装・ドキュメント間で統一した
- `docs/issues/completed/` は履歴として残しつつ、誤参照を防ぐ最小修正だけを反映した

## 残件確認

- 本 issue の完了基準に対する未対応項目はなし
- `completed` issue 群の本文には当時の判断や旧名称が履歴として残るが、現行仕様と誤認しやすい箇所には注記を追加済み

## 関連ドキュメント

- [AGENTS.md](../../../AGENTS.md)
- [.github/copilot-instructions.md](../../../.github/copilot-instructions.md)
- [docs/guides/README.md](../../guides/README.md)
- [README.md](../../../README.md)
- [docs/guides/testing/README.md](../../guides/testing/README.md)
- [docs/guides/testing/basic_testing.md](../../guides/testing/basic_testing.md)
- [docs/guides/auth/README.md](../../guides/auth/README.md)
- [docs/guides/auth/default_user_creation.md](../../guides/auth/default_user_creation.md)
- [src/fast_domain/auth/config.py](../../../src/fast_domain/auth/config.py)
- [src/fast_domain/endpoints/create.py](../../../src/fast_domain/endpoints/create.py)
- [src/fast_domain/info/routes.py](../../../src/fast_domain/info/routes.py)
- [src/fast_domain/files/routers.py](../../../src/fast_domain/files/routers.py)
