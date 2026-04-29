# Proposal #007: mine-py で video asset verification E2E を運用確認する

## Metadata

| Item | Value |
|------|---|
| ID | 007 |
| Target package | `mine-py` |
| Type | `guide / contract / runtime-check` |
| Status | `draft` |
| Created | 2026-04-29 |
| Updated | 2026-04-29 |

---

## Summary

fast-domain issue #101 で、generic assets の動画メタデータ検証を実 API server 経由で確認する runtime E2E script を追加した。

mine-py は fast-domain の assets 機能を利用しているため、assets まわりの大きな変更時には、mine-py runtime に対してこの script を実行し、mine-py の config / migration / API exposure / task API / ffprobe / upload storage が正しく組み合わさっていることを確認する必要がある。

この proposal は、mine-py 側に取り込むべき作業、実行手順、完了基準を整理する。

---

## Background

mine-js-monorepo 側の Issue #030 Server Verification Checklist では、dashboard の browser smoke だけでは real server の upload、ffprobe、ARQ/task、DB 更新、media delivery までは確認できないことが整理されている。

この確認対象の中核は mine-py 固有実装ではなく、fast-domain の generic assets contract である。そのため、fast-domain 側では `src/fast_domain/scripts/video_asset_verification_e2e.py` を追加し、running API server に対して以下を確認できるようにした。

- `POST /assets/videos`
- `assets.verify` task API sync 実行
- server-measured `width` / `height` / `fps` / `duration_ms` / `codec`
- `GET /media/assets/{id}`
- `DELETE /assets/items/{id}`
- `assets.purge` with `retention_days=0`
- webm / mov rejection
- audio / image regression check

mine-py 側では、この script を mine-py server に向けて実行できる状態にし、mine-py 固有の config hook / migration chain / domain endpoint / dashboard proxy について必要な確認を追加する。

---

## Current state and problem

### Current state

fast-domain 側では次が実装済みである。

- `src/fast_domain/scripts/video_asset_verification_e2e.py`
- `tests/unit_tests/test_video_asset_verification_e2e_script.py`
- `docs/guides/assets/usage.md` の runtime 実行手順
- `docs/guides/testing/assets_testing.md` の Large Assets Change Verification
- `AGENTS.md` の assets 大規模変更時 runtime E2E 指示

script は fixture がない場合、`ffmpeg` で最小の MP4 / MP3 / PNG fixture を生成する。既存 fixture を使いたい場合は `--fixture-dir` を指定できる。

### Problem

mine-py 側でこの fast-domain 更新を取り込まない場合、dashboard や mine-js-monorepo 側で要求されている real server confirmation を fast-domain 標準手順として実行できない。

また、fast-domain script 単体が通っても、mine-py 側の以下は別途確認が必要である。

- mine-py の `config_hook` で assets / tasks / auth / upload path が有効か
- mine-py の DB migration chain が fast-domain assets schema と一致しているか
- mine-py server から `POST /assets/videos` と task API が利用可能か
- mine-py runtime で `ffmpeg` / `ffprobe` が解決できるか
- mine-py 固有 endpoint や dashboard proxy が generic `/assets/*` contract に正しく接続しているか

---

## Proposed change

### Proposal

mine-py 側で次を実施する。

1. fast-domain dependency または submodule を、issue #101 実装を含む revision へ更新する。
2. mine-py の `config_hook` と runtime 設定を確認し、assets / task API / upload storage / ffprobe が利用可能であることを確認する。
3. mine-py server を起動し、admin user で login できる状態にする。
4. mine-py server に対して fast-domain の E2E script を実行する。
5. mine-js-monorepo の Issue #030 fixture を使う場合は `--fixture-dir` で明示する。
6. mine-py 固有 endpoint / dashboard proxy がある場合は、別途 mine-py 側の smoke or integration check として追加する。
7. 大きな assets 変更時の確認手順として、mine-py の docs / AGENTS 相当の指示に runtime E2E を追記する。

推奨実行例:

```bash
poetry run python -m fast_domain.scripts.video_asset_verification_e2e \
  --base-url http://localhost:<mine-py-port> \
  --cases all
```

mine-js-monorepo の fixture を使う場合:

```bash
poetry run python -m fast_domain.scripts.video_asset_verification_e2e \
  --base-url http://localhost:<mine-py-port> \
  --cases all \
  --fixture-dir C:/Users/jj/Desktop/workspace_main/projects/mine-js-monorepo/docs/guides/assets/issue030/test_assets
```

YouTube asset download behavior も変更対象に含む場合:

```bash
poetry run python -m fast_domain.scripts.youtube_asset_download_e2e \
  --base-url http://localhost:<mine-py-port>
```

### Non-goals

- mine-py 固有 domain endpoint の仕様変更
- dashboard UI の実装変更
- fast-domain の generic assets contract 変更
- ARQ worker 自動実行完了待ちの完全自動化

ARQ worker の background 実行確認は環境差が大きいため、fast-domain script は task API sync 実行を標準とする。mine-py 側で worker 起動込みの確認が必要な場合は、mine-py docs 側に追加の manual checklist として残す。

---

## Impact

### Impact on mine-py

必要な対応:

- fast-domain dependency / submodule 更新
- mine-py runtime で `video_asset_verification_e2e` を実行できることの確認
- `ffmpeg` / `ffprobe` が PATH または config で解決できることの確認
- upload storage が writable であることの確認
- admin user / auth 設定の確認
- task API sync 実行が使えることの確認

推奨 docs 更新:

- mine-py の assets / testing guide
- mine-py の agent 指示ファイル
- mine-js-monorepo Issue #030 から mine-py server confirmation への導線

### Impact on fast-domain

fast-domain 側の実装は issue #101 で完了済みであり、mine-py 対応のために追加の fast-domain 実装は不要である。

ただし、mine-py 側で使って不足が見つかった場合は、fast-domain 側に追加 issue として戻す。

---

## Migration or rollout notes

### 1. fast-domain 更新

mine-py が submodule で fast-domain を参照している場合:

```bash
cd submod/fast-domain
git fetch
git checkout <issue-101-included-commit>
cd ../..
git add submod/fast-domain
```

mine-py が package dependency として参照している場合は、該当する version / commit へ更新する。

### 2. runtime readiness

mine-py server 起動前に次を確認する。

- `CONFIG_HOOK=mine_py.config_hook:hook_config` 相当が有効
- assets feature が有効
- task API が有効
- upload root が writable
- `ffmpeg` / `ffprobe` が利用可能
- admin user が存在する

確認コマンド例:

```bash
poetry run invoke fast-domain.info
```

### 3. E2E 実行

mine-py server を起動し、port を確認してから実行する。

```bash
poetry run python -m fast_domain.scripts.video_asset_verification_e2e \
  --base-url http://localhost:<mine-py-port> \
  --cases all
```

期待される完了ログ:

```text
[1/5] login as ...
[2/5] verify assets runtime readiness
[3/5] run verification cases
      case=omitted-video
      ...
      case=unsupported-video
[4/5] cleanup created assets
[5/5] completed
```

### 4. cleanup policy

script は作成 asset を case ごとに soft delete / purge する。調査用に残す場合のみ `--keep-on-failure` を使う。

---

## Completion criteria

- mine-py が issue #101 実装を含む fast-domain を参照している
- mine-py runtime に対して `video_asset_verification_e2e --cases all` が完走する
- mine-js-monorepo fixture を使う場合の `--fixture-dir` 実行も確認する
- YouTube download に影響がある変更では `youtube_asset_download_e2e` も mine-py runtime に対して実行する
- mine-py の docs / agent 指示に、大きな assets 変更時の runtime E2E 実行手順が追記されている
- 実行できない runtime check がある場合、理由と未検証リスクが mine-py 側の作業記録に残っている

---

## Related files

fast-domain:

- `src/fast_domain/scripts/video_asset_verification_e2e.py`
- `src/fast_domain/scripts/youtube_asset_download_e2e.py`
- `docs/guides/testing/assets_testing.md`
- `docs/guides/assets/usage.md`
- `docs/issues/completed/101_video_asset_verification_api_e2e_script.md`

mine-py:

- `src/mine_py/config_hook.py`
- `submod/fast-domain/`
- mine-py testing / assets guide
- mine-py agent instruction file

mine-js-monorepo:

- `docs/guides/tmp/issue030_server_verification_checklist.md`
- `docs/guides/assets/issue030/test_assets/`

---

## Discussion log

### 2026-04-29

- Server verification checklist の中核は fast-domain generic assets contract と判断した。
- fast-domain 側に runtime E2E script を追加し、mine-py 側はその script を mine-py runtime に向けて実行する責務分担とした。

---

## Decision

<!--
- Decision: Accepted / Rejected / Withdrawn / Implemented
- Date:
- Related issue / PR:
-->
