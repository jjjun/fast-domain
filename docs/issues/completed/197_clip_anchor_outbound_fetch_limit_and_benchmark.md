# Issue 197: clip anchor outbound fetch limit and benchmark

## ステータス

- 作成日: 2026-05-16
- 完了日: 2026-05-16
- 状態: completed

## 前提

依頼時に指定された `docs/issues/active/197_clip_anchor_outbound_fetch_limit_and_benchmark.md`
は、ローカルの `main` と `origin` fetch 後の履歴には存在しなかった。

タイトルから、Playwright link screenshot capture のページ内 request が
guarded httpx route fulfillment 経由で多数の outbound fetch を発生させうる点を対象にした。

## 対応内容

- `AssetConfig.screenshot_outbound_fetch_limit` を追加した。
  - 既定値は `100`
  - `None` の場合は無制限
- `LinkScreenshotSyncService` の同期 / 非同期 Playwright route handler に、
  capture 単位の outbound fetch budget を適用した。
- ブロック済み resource type や guard で拒否された URL は budget を消費しない。
- 上限超過時は guarded httpx fetch を実行せず、Playwright route を abort する。
- `docs/guides/assets/configuration.md` に設定名、既定値、運用方針を追加した。
- クライアント側の clip anchor 対応は別途完了済みとして確認した。

## 検証

```bash
poetry run pytest tests/unit_tests/assets/test_link_screenshot_sync_service.py --no-cov -q
poetry run ruff check src\fast_domain\assets\config.py src\fast_domain\assets\services\link_screenshot_sync_service.py tests\unit_tests\assets\test_link_screenshot_sync_service.py
poetry run pytest tests/unit_tests/assets tests/integration_tests/assets --no-cov -q
git diff --check
```

結果:

- `tests/unit_tests/assets/test_link_screenshot_sync_service.py`: 25 passed
- assets unit / integration: 326 passed, 1 skipped
- ruff: all checks passed
- `git diff --check`: passed

軽量 benchmark:

```text
unlimited_try_acquire=0.159355s
limited_try_acquire=0.198424s
exhausted_has_remaining=0.103836s
```

各値は 1,000,000 回実行時のローカル実測。budget 判定は route fulfillment
本体の HTTP fetch / Playwright 処理に対して十分小さいため、追加の専用
benchmark test は作らない。

## 残リスク

- 実ブラウザでの大規模ページ capture の負荷計測は、Playwright が利用可能な隔離 worker
  環境で別途確認する余地がある。
- runtime E2E は今回の変更対象である link screenshot capture を直接通らないため、
  単体テストで route contract を確認した。
