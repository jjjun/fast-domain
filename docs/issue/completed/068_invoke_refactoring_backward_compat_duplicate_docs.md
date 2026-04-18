# Issue: invoke タスク機能のリファクタリング — 後方互換残存・重複記述・パフォーマンス・資料不一致

## ステータス
- **作成日**: 2026-04-18
- **優先度**: 中
- **複雑度**: 中
- **起点**: コードベース調査

## 概要

`src/fast_domain/invoke/` 全体を調査した結果、以下の4カテゴリで改善対象を確認した。

1. **後方互換のために残されている記述 (BC)** — 死んだコード・冗長な防御コード
2. **重複記述 (DUP)** — 同一ロジックの二重定義・類似 dataclass
3. **パフォーマンス低下箇所 (PERF)** — registry キャッシュの未活用
4. **資料不一致 (DOC)** — 文字化け・設定の記載漏れ・挙動の未文書化

---

## BC: 後方互換残存

### BC-1 `execute_task_object` の `Context(**kwargs)` — 常に失敗する try/except

- **ファイル**: `src/fast_domain/invoke/service.py`（L211–L214）
- **概要**: invoke の `Context` コンストラクタは任意の `**kwargs` を受け付けないため、`kwargs` が空でなければ常に `TypeError` が発生し `except` 側が実行される。`try` ブロックが実質的に死んでいる。
- **コード**:
  ```python
  try:
      context = Context(config=config, **kwargs)
  except TypeError:
      context = Context(config=config)
  ```
- **対応方針**: `Context(config=config)` に統一し、`kwargs` は `task.body(context, **kwargs)` に渡す形に変更する。kwargs の意図が「タスク引数の受け渡し」であれば、呼び出し側の設計を再確認する。

### BC-2 `_get_task_tracking_settings` の冗長な `getattr`

- **ファイル**: `src/fast_domain/invoke/service.py`（L153–L165）
- **概要**: `TaskConfig` は dataclass でデフォルト値が定義済み。`getattr(config.tasks, "enable_tracking", True)` のようにフォールバック付きでアクセスする必要がない。旧 config 構造への防御と思われる。
- **コード**:
  ```python
  def _get_task_tracking_settings() -> Dict[str, bool]:
      from fast_domain.config import config
      return {
          "enable_tracking": bool(getattr(config.tasks, "enable_tracking", True)),
          "enable_message_logging": bool(getattr(config.tasks, "enable_message_logging", True)),
          "check_duplicate": bool(getattr(config.tasks, "check_duplicate", True)),
          "block_without_psutil": bool(getattr(config.tasks, "block_without_psutil", True)),
      }
  ```
- **対応方針**: `config.tasks.enable_tracking` のように直接アクセスに変更する。

### BC-3 `TrackedExecutor.__init__` の冗長な `getattr` チェーン

- **ファイル**: `src/fast_domain/invoke/executor.py`（L40–L52）
- **概要**: BC-2 と同様のパターン。`task_config` が `None` の場合の防御と `getattr` フォールバックが二重になっている。
- **コード**:
  ```python
  "enable_message_logging": getattr(task_config, "enable_message_logging", True) if task_config else True,
  "check_duplicate": getattr(task_config, "check_duplicate", True) if task_config else True,
  "block_without_psutil": getattr(task_config, "block_without_psutil", True) if task_config else True,
  ```
- **対応方針**: `task_config` が `None` の場合は早期に `TaskConfig()` デフォルトインスタンスを作り、以降は直接アクセスにする。

### BC-4 `execute_task_object` 内の関数内 `import sys`

- **ファイル**: `src/fast_domain/invoke/service.py`（L216）
- **概要**: `sys` はファイル先頭で未 import だが標準ライブラリなので関数内 import にする理由がない。`io` は先頭で import 済み。他ファイル（executor.py）はファイル先頭で `import sys` している。
- **対応方針**: ファイル先頭の import に移動する。

---

## DUP: 重複記述

### DUP-1 IO キャプチャの二重実装 — executor.py と service.py

- **ファイル**: `src/fast_domain/invoke/executor.py`（L92–L95）、`src/fast_domain/invoke/service.py`（L218–L221）
- **概要**: CLI 実行（`TrackedExecutor`）では Tee パターン（画面 + バッファ両方に出力）、API 実行（`execute_task_object`）では単純なストリーム差し替え（バッファのみ）を使用。目的は同じだが方式が異なり、保守時に片方だけ修正される恐れがある。
- **executor.py の実装**: Tee クラスを `_create_tee` で生成
  ```python
  sys.stdout = self._create_tee(original_stdout, buffer)
  sys.stderr = self._create_tee(original_stderr, buffer)
  ```
- **service.py の実装**: 単純差し替え
  ```python
  sys.stdout = stdout_capture
  sys.stderr = stderr_capture
  ```
- **対応方針**: 共通の IO キャプチャコンテキストマネージャを作成する。CLI 用（tee=True）と API 用（tee=False）をパラメータで制御する。

### DUP-2 `TaskMetadata` と `CachedTaskMetadata` のフィールド重複

- **ファイル**: `src/fast_domain/invoke/service.py`（`TaskMetadata`）、`src/fast_domain/invoke/registry.py`（`CachedTaskMetadata`）
- **概要**: ほぼ同じフィールド構成（`name`, `doc`, `track`, `api_enabled`）。`TaskMetadata` は `is_running` を追加しただけ。registry → service の変換で毎回全フィールドをコピーしている。
- **対応方針**: `CachedTaskMetadata` を `TaskMetadata` のベースとして使うか、1つに統合して `is_running` をオプショナルフィールドにする。

---

## PERF: パフォーマンス低下箇所

### PERF-1 `get_cron_configured_tasks()` が registry キャッシュを使わず毎回パッケージスキャン

- **ファイル**: `src/fast_domain/invoke/service.py`（L105–L134）
- **概要**: `get_api_enabled_tasks()` は `get_task_registry()` のキャッシュを使うが、`get_cron_configured_tasks()` は `list_tasks_from_packages()` を直接呼び出して毎回パッケージ探索を行う。
- **コード**:
  ```python
  def get_cron_configured_tasks() -> List[CronTaskMetadata]:
      task_packages = config.get_arq_task_packages()
      tasks = list_tasks_from_packages(...)  # ← キャッシュなし
  ```
- **制約**: `CachedTaskMetadata` に `arq_cron` フィールドがないため、現状は registry から取得できない。
- **対応方針**: `CachedTaskMetadata` に `arq_cron` フィールドを追加し、registry スナップショットから取得できるようにする。

---

## DOC: 資料不一致

### DOC-1 `configuration.md` の「TaskLog retention cleanup」セクションが文字化け

- **ファイル**: `docs/guides/invoke/configuration.md`（L171–L182）
- **概要**: `task_log_retention_days` の説明文が Shift_JIS 破損しており判読不能。
- **対応方針**: UTF-8 で日本語として書き直す。

### DOC-2 `configuration.md` 冒頭の `TaskConfig` に `task_log_retention_days` が未記載

- **ファイル**: `docs/guides/invoke/configuration.md`（L10–L18）
- **概要**: 冒頭の `TaskConfig` コードブロックに `task_log_retention_days` フィールドが含まれていない。実際の `src/fast_domain/invoke/config.py` には `task_log_retention_days: int = field(default=30)` が存在する。
- **対応方針**: コードブロックに `task_log_retention_days` を追加する。

### DOC-3 API 実行時は常に TaskLog を記録する挙動が明示されていない

- **ファイル**: `docs/guides/invoke/api.md`
- **概要**: `tracked_task.md` には記載があるが、`api.md` には「API 実行時は `track=False` でも常に TaskLog を記録する（監査要件）」という重要な挙動が書かれていない。API ガイドだけを読んだ場合に見落とされる。
- **対応方針**: `api.md` のエンドポイント説明に補足を追加する。

---

## 対応優先度まとめ

| ID | 項目 | 優先度 | 影響範囲 |
|---|---|---|---|
| DOC-1 | 文字化け修正 | 高 | ドキュメント |
| DOC-2 | `task_log_retention_days` 記載追加 | 高 | ドキュメント |
| DUP-1 | IO キャプチャ統合 | 高 | executor.py, service.py |
| BC-1 | 死んだ try/except 削除 | 中 | service.py |
| DUP-2 | TaskMetadata 統合 | 中 | service.py, registry.py |
| PERF-1 | cron task の registry 活用 | 中 | service.py, registry.py |
| DOC-3 | API tracking 挙動の補足 | 中 | api.md |
| BC-2 | getattr 冗長削除 (service) | 低 | service.py |
| BC-3 | getattr 冗長削除 (executor) | 低 | executor.py |
| BC-4 | import sys 移動 | 低 | service.py |
