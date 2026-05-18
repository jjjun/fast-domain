# Issue: #138-#143 で追加した asset/exception helper のリファクタリング棚卸し

## ステータス
- **作成日**: 2026-05-18
- **優先度**: 中
- **複雑度**: 中

## 背景

mine-py からの取り込みで、以下の helper / contract を fast-domain 側に追加した。

- `#138` `src/fast_domain/assets/repositories/asset_link_helpers.py`
- `#139` `src/fast_domain/assets/services/asset_link_lifecycle.py`
- `#139` / `#143` `src/fast_domain/assets/services/asset_ingestion_loops.py`
- `#140` `AssetCreateService.get_or_create_uploaded_image_asset` / `get_or_create_uploaded_video_asset` / `AssetTitleService.resolve_role_title`
- `#141` `src/fast_domain/exception_handlers.py` / `fast_domain.exceptions.ConflictError` / `ExternalAPIPaymentRequiredError`
- `#142` `src/fast_domain/assets/cleanup.py`

実装ファイルとテスト・ガイドを読み返した結果、下記のリファクタリング論点が残っている。
ひとまず inventory として 1 つの issue にまとめ、必要に応じて個別 issue に切り出す。

## 問題説明

### A. デッドコード / 重複

A-1. `_is_deleted(row)` ヘルパーが [asset_link_lifecycle.py:80-83](src/fast_domain/assets/services/asset_link_lifecycle.py#L80-L83) と [asset_ingestion_loops.py:245-248](src/fast_domain/assets/services/asset_ingestion_loops.py#L245-L248) に重複定義されている。挙動も同じ。

A-2. soft-delete 判定ロジックが計 3 箇所で個別に再実装されている。
  - [asset_link_helpers.py:97-106](src/fast_domain/assets/repositories/asset_link_helpers.py#L97-L106) (`_filter_not_deleted`、`is_deleted` と `deleted_at` の両対応)
  - `asset_link_lifecycle.py` / `asset_ingestion_loops.py` の `_is_deleted` (両対応)
  - [cleanup.py:78-93](src/fast_domain/assets/cleanup.py#L78-L93) (`_build_soft_delete_statement`、`deleted_at` のみ)
  判定方針 (どの列が soft-delete を表すか) が 3 箇所でずれているため、対象 model 次第で挙動が分岐する。

A-3. `AssetCreateService` 内の `_get_or_create_uploaded_file_asset`
([asset_create_service.py:383-477](src/fast_domain/assets/services/asset_create_service.py#L383-L477)) と
`create_file_backed_asset` ([asset_create_service.py:300-381](src/fast_domain/assets/services/asset_create_service.py#L300-L381)) は、
upload → identity → prepare → validate → persist → cleanup の流れが大半重複している。
両者で `identity` の振る舞い (`ensure_unique_identity` で raise する vs. 既存を返す) と
detail row の組み立て方が違うだけで、外側の orchestration はほぼ同一。

### B. 過去互換 / パターン不整合 (削除候補)

B-1. `asset_link_helpers.py` は SQLAlchemy 1.x スタイルの `repo.session.query(...)` を新規追加コードで採用している
([:53](src/fast_domain/assets/repositories/asset_link_helpers.py#L53), [:73](src/fast_domain/assets/repositories/asset_link_helpers.py#L73), [:91](src/fast_domain/assets/repositories/asset_link_helpers.py#L91))。
fast-domain の他 service では一部 2.0 スタイル (`select(...)` + `session.execute(...)`) が定着し始めており、
新規 helper が 1.x スタイルを増やすのは過去互換側のコードを増やす方向の修正になっている。

B-2. `AssetLinkRegistry._build_soft_delete_statement` は `deleted_at` 列の存在を前提に
`.values(deleted_at=...)` を組み立てる ([cleanup.py:84-93](src/fast_domain/assets/cleanup.py#L84-L93))。
一方 `asset_link_helpers._filter_not_deleted` は `is_deleted` boolean 列でも soft-delete とみなす。
mine-py 側で `is_deleted` boolean 系 model を登録した場合、helper では「未削除」扱いだが、
registry の soft-delete dispatcher では `getattr(model, "deleted_at")` で `AttributeError` になる。
過去互換的な「2 種類のソフトデリート」を fast-domain 側で混在させない方針なら、
片方に統一して contract を明示するのが望ましい。

B-3. `register_exception_handlers` で `app.middleware_stack = None` を直接代入
([exception_handlers.py:82-83](src/fast_domain/exception_handlers.py#L82-L83))。
これは FastAPI の middleware を再構築させる internal な書き換えで、Starlette/FastAPI のバージョン更新で挙動が変わる
可能性がある。`exception_handlers_lifespan()` 経由なら startup 時に登録されるため middleware_stack 触らずに済む。
旧来の「import 直後に register」用途のためだけに残っているなら、lifespan ベースへ寄せて削除する選択肢がある。

### C. パフォーマンス

C-1. [asset_create_service.py:487-499](src/fast_domain/assets/services/asset_create_service.py#L487-L499)
`_find_existing_uploaded_asset` は `asset_type` に関わらず常に `selectinload(image)` と `selectinload(video)` の両方をロードする。
image asset を作るときに video relation を、video asset を作るときに image relation を毎回ロードしており、
ホットパスでない一方で常時無駄が出る。asset_type で分岐するか、必要時のみロードする。

C-2. `sync_role_asset_links` の `_mark_role_missing`
([asset_ingestion_loops.py:237-242](src/fast_domain/assets/services/asset_ingestion_loops.py#L237-L242)) は、
1 つの role を missing にするために `existing_links` を毎回フルスキャンする。
入力 `roles_and_urls` の長さ × `existing_links` の長さの計算量。
`existing_by_role` の lookup 辞書を 1 度作るだけで O(N + M) に落ちる。

C-3. `sync_child_thumbnail_asset_links`
([asset_ingestion_loops.py:107-201](src/fast_domain/assets/services/asset_ingestion_loops.py#L107-L201)) は、
URL が変わっていないケースでも `set_status(record, status_ready)` を必ず呼んで `changed = True` にする。
状態が変わっていない record にも flush を発生させ得る。実 ORM では既存値と同値の代入は dirty 判定されないため
SQL 自体は発行されないが、`changed = True` が `session.flush()` を強制するため、
本当に変更がないバッチでも空 flush が発生する。`set_status` 前に値比較するか、record-level の changed 判定を行うのが望ましい。

C-4. `AssetLinkRegistry` は登録 model ごとに `UPDATE` / `DELETE` を分けて発行する
([cleanup.py:40-76](src/fast_domain/assets/cleanup.py#L40-L76))。
1 asset_id に対し N 文の SQL を順に発行する。
登録 link model 数が増えると asset 1 件あたりのレイテンシが線形に増える。
複数 asset_id をまとめて一括 dispatch する API がない (purge / soft-delete は 1 件単位のみ)。

### D. セキュリティ

D-1. `build_exception_handler` は登録 exception を `JSONResponse({"detail": str(exc)})` で返す
([exception_handlers.py:56-60](src/fast_domain/exception_handlers.py#L56-L60))。
`ServiceError` 派生クラスは基本的にユーザ向けメッセージのみという暗黙前提があるが、
将来 `ServiceError(f"...{internal_path}...")` のような raise が増えると、
内部情報がそのまま 4xx で外部に流れる。
project 側 status_codes に独自 exception を追加した場合、その exception の `str(exc)` も同様に露出する。
責務分界と「`str(exc)` が露出して困らない exception だけ登録する」運用ルールを guide に明記する。

D-2. `sync_role_asset_links` / `sync_child_thumbnail_asset_links` の `on_ingest_error` callback には
`label = f"{role}, url={source_url}"` 形式で URL がそのまま渡る
([asset_ingestion_loops.py:71](src/fast_domain/assets/services/asset_ingestion_loops.py#L71),
[:165](src/fast_domain/assets/services/asset_ingestion_loops.py#L165))。
caller が log / metric に label をそのまま流すと、ユーザ提供 URL がログに残る点を guide で明記する。
ssrf 対策は ingest 前に `is_valid_url` callback に委ねる契約なので、helper 内部では既に sanitized 前提だが、
caller 側のログ保存ポリシーには影響する。

### E. 資料不足

E-1. link model contract が helper ごとに散在している。
  - `asset_link_helpers` は `<parent>_id` 列 / `asset_item_id` / `role` / 任意の soft-delete 列を期待
  - `asset_link_lifecycle` は `asset_item` / `first_seen_at` / `last_seen_at` / `last_missing_at` / `is_current_source` / `selection_score` / `is_preferred` / `display_order` / soft-delete を期待
  - `asset_ingestion_loops` は上記に加え `source_url`、record 側に `id` を期待
  - `AssetLinkRegistry` は `asset_item_id` (or 指定 FK) と `deleted_at` を期待
  これらを `docs/guides/assets/` の 1 箇所に「link model contract」として表でまとめる必要がある。

E-2. `is_deleted` vs `deleted_at` のどちらを soft-delete 標準とするかが、コードと資料の双方で言及されていない。
B-2 と同じ論点だが、guide にも「fast-domain 標準は `deleted_at`」と書く or 「両方サポート」と明記する必要がある。

E-3. `AssetTitleService.resolve_role_title` は
[asset_title_service.py:29-56](src/fast_domain/assets/services/asset_title_service.py#L29-L56) に追加されたが、
`docs/guides/assets/api_and_lifecycle.md` の「Service Create-Or-Get Flow」セクションに使用例がない。
mine-py 側で migration が進む前にガイド側を更新しておく。

E-4. `AssetLinkRegistry` は `purge_for_asset` の async 版が無い ([cleanup.py:66-76](src/fast_domain/assets/cleanup.py#L66-L76))。
sync purge / async soft-delete / sync soft-delete だけが提供されていて非対称。
非対称である理由 (purge は task / cron 経路で sync session のみ、など) を guide に明記するか、
async purge を追加するかを決める必要がある。

E-5. `_filter_not_deleted` ([asset_link_helpers.py:97-106](src/fast_domain/assets/repositories/asset_link_helpers.py#L97-L106)) は、
`is_deleted` / `deleted_at` のどちらも無い model に対しては fallback として query を素通しする。
silent fallback は誤って削除済み行を含めて返すリスクがあるため、
契約 (両方無い model は registry にもこの helper にも乗せない) を guide に明記する。

## 期待される動作

1 つの inventory issue にまとめた上で、上記 A-E を個別の修正 PR / 個別 issue に切り出して
段階的に対応する。優先順位の目安:

- 先に B-2 / E-2 を decide: soft-delete contract を fast-domain 側で固定する
- 次に A-1 / A-2 を統合: `_is_deleted` と soft-delete filter を 1 箇所に寄せる
- C-2 / C-3 / C-1: ホット側の無駄を順次削減
- A-3: `AssetCreateService` の uploaded helper と file-backed helper を共通化
- D-1 / D-2 / E-1 / E-3 / E-4 / E-5: guide 整備
- B-1: `asset_link_helpers` の SQLAlchemy 2.0 スタイル移行
- B-3: lifespan 経由登録への寄せ、`app.middleware_stack` 触りの撤去

## 実装計画

1. soft-delete contract を 1 つに決める (`deleted_at` か `is_deleted` か、両対応か)。
   - `docs/guides/assets/README.md` または `configuration.md` に明記する。
   - `cleanup.py` / `asset_link_helpers.py` / `asset_link_lifecycle.py` / `asset_ingestion_loops.py` の判定実装を合わせる。
2. `_is_deleted` を `fast_domain.assets.services.asset_link_lifecycle` に集約し、`asset_ingestion_loops` から re-import する。
3. `_filter_not_deleted` 相当を `asset_link_lifecycle` か `asset_link_helpers` の単一 helper に寄せる。
4. `_find_existing_uploaded_asset` を asset_type 別の selectinload に切り替える。
5. `_mark_role_missing` の existing_links スキャンを辞書化する。
6. `sync_child_thumbnail_asset_links` の `set_status` を値比較してから呼ぶようにし、空 flush を抑える。
7. `AssetCreateService` の `create_file_backed_asset` と `_get_or_create_uploaded_file_asset` の共通部分を内部 helper にする。
8. exception handler の `app.middleware_stack = None` 経路を撤去できるか確認し、
   出来なければ guide に「lifespan 経由を推奨」と書く。
9. `asset_link_helpers` の `session.query(...)` を `select(...)` + `session.execute(...)` に書き換える。
10. `docs/guides/assets/api_and_lifecycle.md` に link model contract 表と `resolve_role_title` の例を追記する。
11. `AssetLinkRegistry` の async purge を追加するか、追加しない方針を guide に書く。
12. unit test / integration test を必要に応じて拡充する (soft-delete 列が無い model の挙動、空 flush の抑制、selectinload 差分など)。

## 完了基準

- soft-delete 列の取り扱いが fast-domain 側で 1 つに統一されている
- `_is_deleted` / soft-delete filter の重複が解消されている
- `_find_existing_uploaded_asset` が asset_type に応じた selectinload を行う
- `_mark_role_missing` が `existing_links` のフルスキャンを行わない
- `sync_child_thumbnail_asset_links` が状態未変化のときに空 flush を起こさない
- `AssetCreateService` の uploaded helper と file-backed helper の重複が縮小されている
- exception handler が FastAPI internal な `middleware_stack` を直接書き換えないか、書き換える理由が guide に明記されている
- link model contract と `AssetLinkRegistry` の async/sync 提供範囲が guide にまとまっている
- `asset_link_helpers` が SQLAlchemy 2.0 スタイルに揃っている

## 関連ドキュメント

- `docs/issues/completed/138_asset_link_repository_helpers.md`
- `docs/issues/completed/139_image_asset_link_lifecycle_helpers.md`
- `docs/issues/completed/140_asset_create_followup_uploaded_helpers_and_role_title.md`
- `docs/issues/completed/141_exception_contract_and_handler_helpers.md`
- `docs/issues/completed/142_asset_link_cleanup_registry.md`
- `docs/issues/completed/143_child_thumbnail_asset_ingestion_loop.md`
- `docs/guides/assets/README.md`
- `docs/guides/assets/api_and_lifecycle.md`
- `docs/guides/assets/configuration.md`
