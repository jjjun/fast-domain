# Issue #060: cron 設定済み task 一覧を確認するための調査と実装方針

## ステータス

- 作成日: 2026-04-02
- 完了日: 2026-04-02
- 優先度: 中
- 複雑度: 中
- 状態: Completed

## 背景

現状の fast-domain では invoke task 一覧は `GET /tasks` で取得できますが、ここで見えるのは `api_enabled=True` の task のみであり、cron 設定の有無は返していません。

一方で、Arq worker 側では `@task(..., arq_cron=...)` を付けた invoke task が自動的に cron 登録される仕組みがあり、実際には「cron が設定されている task」は存在します。

そのため、CLI から確認できる専用 task を追加し、現在の cron 設定済み task 一覧を取得できるようにしたい。

## 調査結果

### 1. task package 解決は feature declaration 前提

- `src/fast_domain/config.py` の `config.get_task_packages()` が task package の最終解決を担う。
- ここでは `config.tasks.get_task_packages()` に加えて、feature declaration 経由の task package も合成される。
- guide どおり、`config.tasks.task_packages` の生値だけでは最終的な task 一覧は決まらない。

関連:

- `docs/guides/feature/feature_declaration_guide.md`
- `src/fast_domain/config.py`

### 2. 既存の invoke task registry は cron 情報を持っていない

- `src/fast_domain/invoke/registry.py` の `TaskRegistrySnapshot` は以下のみを保持している。
  - `tasks_by_name`
  - `api_metadata`
- `api_metadata` の要素 `CachedTaskMetadata` は以下のみを持つ。
  - `name`
  - `doc`
  - `track`
  - `api_enabled`
- `arq_cron` は registry に保存されない。

このため、既存の `/tasks` 一覧や `get_api_enabled_tasks()` をそのまま使っても「cron が設定されている task 一覧」は取れない。

また、この registry は `GET /tasks` 用の API 公開 task cache という責務を持っているため、CLI 用の cron 一覧要件を満たすためにここへ `api_enabled=False` の cron task を混在させるのは適さない。

関連:

- `src/fast_domain/invoke/registry.py`
- `src/fast_domain/invoke/service.py`
- `src/fast_domain/invoke/api/routes.py`

### 3. cron 登録は worker build 時に別経路で解決される

Arq worker 側の cron は大きく 2 系統ある。

1. invoke task 側の `arq_cron`
2. `register_arq(registry)` で直接登録する Arq cron

#### invoke task 側

- `src/fast_domain/invoke/decorators.py`
  - `@task(..., arq_cron=...)` で `Task` オブジェクトに `arq_cron` 属性を注入する。
- `src/fast_domain/arq/invoke_bridge.py`
  - `register_invoke_task_crons()` が task を走査し、`task_obj.arq_cron` を見て `registry.cron(...)` へ変換する。
- `src/fast_domain/arq/worker_builder.py`
  - `build_registry()` が `config.get_arq_task_packages()` から task package を解決し、上記 bridge を呼ぶ。
- `src/fast_domain/config.py`
  - `get_arq_task_packages()` は現状 `get_task_packages()` をそのまま返している。

#### Arq 定義側

- `src/fast_domain/arq/worker_builder.py`
  - `config.get_arq_definition_packages()` で `arq_defs` module を解決する。
- 各 module の `register_arq(registry)` で `registry.cron(...)` が呼ばれる。
- こちらは invoke task ではなく、必ずしも「task 一覧」とは一致しない。

### 4. 現在の要件は対象範囲の定義が必要

「cron が設定されている task 一覧」を要件にする場合、少なくとも次の 2 解釈がある。

1. `@task(..., arq_cron=...)` が付いた invoke task のみを対象にする
2. worker に載る cron 全体を対象にする

ただし 2 には `register_arq(registry)` 由来の cron が含まれ、これは task ではなく worker cron 定義である。

今回の依頼文は「登録 task 一覧」「新たな task を作る」という文脈なので、まずは 1 を主対象とするのが自然。

## 現状の不足点

- cron 設定済み invoke task を一覧化する専用 service / task がない
- `/tasks` API は `api_enabled=True` task のみに限定されており、cron 情報を返さない
- CLI 用途に対して API cache を流用すると、責務が混ざる
- Arq 定義側 cron と invoke task 側 cron が別経路のため、一覧対象を曖昧にすると仕様がぶれる

## 実装方針案

### 方針の結論

- 今回の対象は `@task(..., arq_cron=...)` を持つ invoke task に限定する
- 処理は CLI 前提とし、API cache には載せない
- 実行のたびに `config.get_arq_task_packages()` と task discovery を使って現在の状態を解決する

この方針により、feature declaration を含む最終的な task package 解決結果を常に反映できる。

### Phase 1: 非キャッシュの cron 一覧取得ロジックを追加

- `config.get_arq_task_packages()` を入口として task package を解決する
- `fast_domain.invoke.loader.list_tasks_from_packages()` を使って Task 一覧を取得する
- `task_obj.arq_cron` を持つ task のみを抽出する
- 一覧要素には最低限以下を含める
  - `name`
  - `doc`
  - `track`
  - `api_enabled`
  - `arq_cron`

候補配置:

- `src/fast_domain/invoke/service.py` に一覧取得関数を追加
- または cron 用 service を別ファイルで切り出す

想定動作:

- 毎回 task package を解決する
- 毎回 task discovery を行う
- 取得件数と対象 package をログ出力する
- キャッシュされた過去状態ではなく「今の設定」を返す

### Phase 2: CLI から見られる task を追加

- 新しい invoke task を追加する
- 候補名:
  - `tasks.list-cron`
  - `tasks.list-cron-tasks`
- 出力はまず人間が読める形式でよい
- 可能なら戻り値として dict/list も返して、将来 API 化しやすくする

候補配置:

- `src/fast_domain/invoke/tasks/tasks.py`

出力ポリシー:

- package 解決結果
- scan した task 数
- cron 設定済み task 数

を標準出力で分かるようにする。

### Phase 3: 必要なら worker cron 全体の表示へ拡張

将来的に `register_arq(registry)` 由来の cron も確認対象にしたい場合は、`build_registry()` の結果 `registry.cron_jobs` を読む別機能として扱う方が安全。

理由:

- それは「task 一覧」ではなく「worker cron 一覧」に近い
- `arq_defs` 由来の cron は invoke task と 1 対 1 対応しない

## 期待する出力イメージ

```text
Registered cron tasks:
- repom.backup: hour=12 minute=0 track=True api_enabled=False
- repom.master-data-sync: hour=12 minute=2 track=True api_enabled=False
- assets.purge-assets: hour=12 minute=4 track=True api_enabled=True
- assets.verify-failed-assets: minute=0 track=True api_enabled=False
- assets.verify-stale-assets: hour=3 minute=30 track=True api_enabled=False
```

または構造化戻り値:

```python
[
    {
        "name": "assets.purge-assets",
        "track": True,
        "api_enabled": True,
        "arq_cron": {"hour": 12, "minute": 4},
    }
]
```

## テスト方針

`docs/guides/testing/README.md` の方針に沿って、まず unit test で一覧抽出ロジックを押さえる。

### Unit Test

- `arq_cron` を持つ task だけが抽出される
- `config.get_arq_task_packages()` が使われる
- `doc` / `track` / `api_enabled` / `arq_cron` が正しく返る
- cron 未設定時に空配列になる
- CLI task が service 結果を整形して出力できる

候補:

- `tests/unit_tests/invoke/test_cron_task_listing.py`
- または `tests/unit_tests/invoke/test_invoke_service.py` へ追加

### Integration Test

- `tasks.list-cron` 実行時に既知の built-in task が出力される
- feature declaration 解決込みの task package から抽出できる

候補:

- `tests/integration_tests/invoke/test_list_cron_tasks.py`

## 既存実装・既存テストで確認できたこと

- built-in 側で `arq_cron` を持つ task はすでに存在する
  - `src/fast_domain/tasks/repom/__init__.py`
  - `src/fast_domain/assets/tasks/assets.py`
  - `src/fast_domain/invoke/tasks/task_logs.py`
- worker build 側の cron 解決は既存テストでカバーされている
  - `tests/unit_tests/arq/test_worker_builder.py`
  - `tests/unit_tests/arq/test_invoke_bridge.py`
  - `tests/integration_tests/invoke/test_arq_cron_bridge.py`
- ただし「一覧表示用 task」は未実装

## 論点

- 今回の対象は invoke task の `arq_cron` のみとするか
- `register_arq(registry)` 由来 cron を別機能として扱うか
- 出力形式を標準出力中心にするか、戻り値も構造化するか
- 将来的に `/tasks` API へ cron 情報を統合するか

## 影響範囲

- `src/fast_domain/invoke/service.py` または新規 service
- `src/fast_domain/invoke/tasks/tasks.py`
- `tests/unit_tests/invoke/...`
- `tests/integration_tests/invoke/...`
- 必要に応じて `docs/guides/invoke/README.md`

## 結論

現状の実装だけでも、`config.get_arq_task_packages()` と `list_tasks_from_packages()` を使えば「invoke task のうち cron 設定済みのもの」を一覧化するための情報は取得できます。

一方で、その情報は既存 task registry や `/tasks` API には載っていないため、要件を満たすには CLI 実行時に毎回解決する専用の一覧取得処理と、それを呼び出す新規 task の追加が必要です。API cache の拡張は今回の要件には採用しない。
