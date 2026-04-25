# Issue 089: Link screenshot 取得のブラウザ実行を隔離・制限する

## ステータス

- **作成日**: 2026-04-25
- **完了日**: 2026-04-25
- **優先度**: 高
- **複雑度**: 高

## 実装結果

- Link screenshot capture の初期 URL を Playwright 起動前に external fetch guard で検証するようにした
- Playwright page route を追加し、browser subresource request も同じ guard で検証するようにした
- guard に失敗した subresource request は `route.abort()` するようにした
- `config.assets.screenshot_blocked_resource_types` を追加し、既定で `media` / `font` を abort するようにした
- Browser context を `permissions=[]` で作成し、不要な permission を付与しないようにした
- `docs/guides/assets/configuration.md` に screenshot worker security の運用方針を追加した

## 検証

- `poetry run pytest tests/unit_tests/assets/test_link_screenshot_sync_service.py tests/unit_tests/assets/test_link_tasks.py -q`
- `git diff --check`

## 問題説明

Link asset の screenshot sync は Playwright / Chromium で登録 URL を開く。`config.assets.screenshot_enabled` は既定 `False` だが、有効化した consumer project ではサーバー側ブラウザが任意ページの JavaScript を実行する。

確認した実装:

- `src/fast_domain/assets/config.py:57` で `screenshot_enabled=False`
- `src/fast_domain/assets/services/link_screenshot_sync_service.py:199` で Chromium を headless 起動
- `src/fast_domain/assets/services/link_screenshot_sync_service.py:203` で user-provided URL に `page.goto(...)`
- `src/fast_domain/assets/services/link_screenshot_sync_service.py:203` は `wait_until="networkidle"` で追加リソース取得も許す

現状は SSRF guard、host/IP 制御、browser context の権限制限、resource blocking、同時実行制限、プロセス隔離の運用要件が guide に明確化されていない。

## 影響

- screenshot 対象ページから内部ネットワークや metadata endpoint へ browser request が飛ぶ可能性がある
- 悪意あるページにより CPU / memory / network を消費させられる
- Chromium sandbox / container seccomp / egress policy が不十分な本番環境では、通常の HTTP fetch より影響範囲が広い

## 期待される動作

screenshot sync は、本番では明示 opt-in かつ隔離された worker でのみ実行される。

最低限:

- Issue 088 の URL / redirect / private IP guard を screenshot にも適用する
- browser context で不要な permission を付与しない
- request routing で file/data/internal scheme や必要外 resource を制限する
- worker concurrency と per-host rate limit を設定できる
- 本番 guide に container / network egress の前提を明記する

## 実装計画

1. screenshot sync の本番運用前提を `docs/guides/assets/` に追加する
2. Playwright 起動オプションと context 設定を安全側へ寄せる
3. route handler で request URL を検証し、拒否対象の request を abort する
4. cron / task 側の batch limit と concurrency を確認し、必要なら設定化する
5. SSRF / timeout / oversized page / blocked resource のテストを追加する

## 完了基準

- `screenshot_enabled=True` でも private / loopback / metadata endpoint への遷移と subresource request が既定で拒否される
- screenshot worker の同時実行・timeout・resource 制限が設定可能
- guide に本番で必要な sandbox / container / network egress 要件が記載される

## 関連ドキュメント

- [Assets Guide](../../guides/assets/README.md)
- [Balanced Fetch Guide](../../guides/assets/balanced_fetch_guide.md)
- [Arq Guide](../../guides/arq/README.md)
