# Issue #013: Asset Verification の運用設計

## ステータス
- **作成日**: 2026-03-17
- **優先度**: 中
- **状態**: 設計完了（実装 TODO は Issue #012 へ移管）
- **担当**: 未定
- **フェーズ**: 設計完了
- **完了日**: 2026-03-17

## 背景

Asset の verification フローについて、以下の前提で実装は進んでいます。

- asset create は軽量なまま維持する
- audio / video は作成直後に `verification_status = "pending"` で保存する
- Arq が有効なら create 後に `verify_asset_job` を enqueue する
- サーバー側の検証はデフォルトで `ffprobe` を使う
- 定期的な再検証は `verify_assets` タスクで行う

一方で、まだ詰め切れていないのが運用設計です。

特に本番運用で未確定なのは次の 2 点です。

1. `ffprobe` をどう配備し、どうバージョン管理するか
2. Arq の verification job を消費する常駐プロセスをどう構成するか

これらを決めないと、verification 機能を本番前提で安定運用できる状態とは言えません。

## 問題

現状コード上は verification を実行できますが、運用要件がまだ明文化されていません。

`ffprobe` が存在しない、または環境ごとに差異がある場合:

- verification が `verification_failed` になる
- metadata の正規化結果が不安定になる
- 開発環境と本番環境で挙動差が出る

Arq worker が起動していない場合:

- `verify_asset_job` が queue に積まれたまま実行されない
- asset が `pending` のまま残る
- create 時の enqueue 自体は成功して見えるが、実際の verification は進まない

## 対象範囲

この issue で扱う内容:

- `ffprobe` の運用方針
- Arq worker の運用方針
- verification 失敗時の再試行・監視・運用ルール
- local / CI / production それぞれの前提整理
- 運用手順・ドキュメントの整理

この issue で扱わない内容:

- verification データモデルの全面見直し
- verification status の意味そのものの変更
- Arq 以外のジョブキューへの置き換え

## 決めるべき事項

### 1. `ffprobe` の配備方針

どの方式を正式サポートとするかを決める。

- Docker image に同梱する
- ホスト OS に直接インストールする
- 絶対パスで指定する
- project 側 callback で verifier を差し替える

決めること:

- production で `ffprobe` を必須とするか
- local 開発環境でも必須とするか
- バージョン固定を行うか
- web と worker の両方に必要か、worker のみでよいか

### 2. Arq worker の常駐構成

verification job をどのプロセスが消費するかを決める。

- 専用 worker container を立てる
- 同一ホスト上で別プロセスとして常駐させる
- web と同じ image を使い、起動コマンドだけ分ける
- すべての job を 1 worker で処理するか、asset verification 専用 worker を切るか

決めること:

- `verify_asset_job` をどのプロセスで実行するか
- どう起動するか
- どう再起動・監視するか
- 並列数や worker 数をどう制御するか
- 他の Arq job と同じ worker pool に載せるか

### 3. failure 時の運用方針

verification 失敗時に何を期待するかを定義する。

- `verification_failed` をどの頻度で再試行するか
- `verification_failed` の asset を公開・配信・下流処理に使ってよいか
- 連続失敗時に alert を上げるか
- `ffprobe` 不在を deploy error とみなすか、warning とみなすか

### 4. 環境ごとの前提

次の環境で、何を正式サポートするかを整理する。

- Windows ローカル開発
- Docker ベースのローカル開発
- CI
- 本番 Linux / container runtime

## 選択肢

### 案 A: Docker-first で標準化する

- worker image に `ffprobe` を同梱する
- Arq worker は専用 container で常駐させる
- web と worker は別プロセスにする

利点:

- 再現性が高い
- ドキュメント化しやすい
- ホスト依存の差異が少ない

欠点:

- container 前提の運用になる

### 案 B: ホストインストール前提にする

- アプリケーションホストに `ffprobe` を直接入れる
- Arq worker は `systemd` などで常駐させる

利点:

- 非 container 環境では導入しやすい

欠点:

- バージョン差異を吸収しづらい
- セットアップが環境依存になりやすい

### 案 C: callback 差し替えを主軸にする

- built-in の `ffprobe` は fallback 扱いに留める
- consumer project 側で `audio_metadata_verifier` / `video_metadata_verifier` の実装を前提にする

利点:

- project ごとの自由度が高い

欠点:

- 運用負荷を各 project 側に押し出す
- `fast-domain` 標準機能としての完成度が下がる

## 決定事項（2026-03-17）

本 issue では、次の運用方針を採用する。

- production は Docker-first で標準化する
- Arq worker は web と分離した常駐コンテナとして運用する
- `ffprobe` は Arq worker コンテナに同梱する（`ffprobe` 専用コンテナは作成しない）
- verifier callback は上級者向け override として扱い、標準経路にはしない

補足:

- 現状の開発環境はコンテナ不使用。アプリケーションは Windows ホスト上で `poetry run server` で直接起動している
- production 向けの想定コンテナ構成: PostgreSQL / Redis / Arq worker の 3 要素（web はホスト or 別途 containerize する場合は +1）
- `ffprobe` は常駐サービスではなく、verification 実行時に worker プロセスから呼び出す

### ffprobe 不在時の方針

- `ffprobe` が存在しない場合は deploy エラーとせず、`verification_failed` として記録する（warning 扱い）
- これはコード現状の動作を正式方針として採用する
- `ffprobe` は worker コンテナに同梱することで不在を防ぐが、万一不在でもサーバーは停止しない

### verification_failed asset の downstream 利用

- fast-domain はアクセス制御を行わない。`verification_failed` の asset も API 経由で取得可能
- 配信・公開・外部連携等での利用可否は consumer project が `verification_status` を参照して判断する
- fast-domain は適切な status を記録する責務のみを持つ

### 環境ごとの前提

**Windows ローカル開発:**
- `arq.enable = False` なら `verify_asset_job` の enqueue はスキップされる
- audio / video asset は `pending` のまま維持される（エラーにはならない）
- `ffprobe` は不要（worker も起動しないため）
- 手動で `verify_assets` invoke タスクを実行すれば検証は可能（ffprobe が必要）

**CI:**
- Arq / Redis を使わない前提で実行する
- `arq.enable = False` で動作させ、`pending` asset が残ることを許容する
- ffprobe 不在でも CI が失敗しないことを前提とする
- verification のコードパスは unit tests（Mock）で担保する

**production:**
- Docker-first。Arq worker コンテナに ffprobe を同梱する
- worker 常駐により `verify_asset_job` を確実に消費する
- 定期再検証は issue #012 Phase 3 の cron 機能完成後に有効化する

## 成果物

- `ffprobe` の配備方針ドキュメント
- Arq worker の構成方針ドキュメント
- worker の起動方法
- retry / stale recheck の運用ルール
- local / production 向けの運用メモ

## 完了条件

- [x] production の正式運用パターンが決まっている
- [x] `ffprobe` の配備ルールが文書化されている
- [x] Arq worker の起動・常駐・再起動方針が文書化されている
- [x] failure / retry 方針が文書化されている
- [x] local 開発時の前提が文書化されている
- [x] CI の前提が文書化されている

## 関連ファイル

- [asset_verification_service.py](/C:/Users/jj/Desktop/workspace_main/projects/fast-domain/src/fast_domain/assets/services/asset_verification_service.py)
- [asset_verification_dispatcher.py](/C:/Users/jj/Desktop/workspace_main/projects/fast-domain/src/fast_domain/assets/services/asset_verification_dispatcher.py)
- [arq_worker.py](/C:/Users/jj/Desktop/workspace_main/projects/fast-domain/src/fast_domain/assets/tasks/arq_worker.py)
- [assets.py](/C:/Users/jj/Desktop/workspace_main/projects/fast-domain/src/fast_domain/assets/tasks/assets.py)
- [configuration.md](/C:/Users/jj/Desktop/workspace_main/projects/fast-domain/docs/guides/assets/configuration.md)
- [api_and_lifecycle.md](/C:/Users/jj/Desktop/workspace_main/projects/fast-domain/docs/guides/assets/api_and_lifecycle.md)

## 関連 Issue

- **Issue #012: Invoke と arq の統合**（[012_invoke_arq_integration.md](../active/012_invoke_arq_integration.md)）
  - 本 issue で決定した Arq worker コンテナ上に、012 Phase 3 の WorkerSettings が載る
  - 定期的な再検証（`verify_assets(mode=stale/failed)`）は、012 の cron 機能が完成することで Arq から自動実行可能になる
  - 013 の運用前提（常駐 worker コンテナ）は 012 Phase 3 の完了を前提とする

## 実装 TODO の移管先

本 issue は運用設計の確定を目的として完了とし、実装タスクは Issue #012 に移管する。

- 移管先: Issue #012 Phase 3（Cron スケジューラ統合）
- 移管内容:
  - Arq worker の cron 定期実行（`verify_assets(mode=stale/failed)`）
  - worker 起動方法と常駐運用（再起動・監視）
  - デプロイ手順（worker runtime + ffprobe 同梱）の具体化

## メモ

- 開発用途としては、現状コードでも verification の流れ自体は動く。
- この issue の目的は、本番運用時の曖昧さを残さないこと。
- 環境によって Arq を動かさない選択をするなら、`pending` asset をどう扱うかも合わせて定義する必要がある。
- 設計はすべて確定。実装フェーズへ移行可能。
- 現在 web コンテナは存在しない。アプリは Windows ホスト上で `poetry run server` で起動している。production containerize は consumer project 側の判断に委ねる。
