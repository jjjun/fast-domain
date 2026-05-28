# Issue: #056 assets の visibility 導入と asset-aware media 配信 endpoint 整備

## ステータス
- **作成日**: 2026-03-30
- **完了日**: 2026-03-30
- **優先度**: 高
- **複雑度**: 高
- **状態**: Completed

## 問題説明

現在の `fast-domain` では、generic `/assets` API と `GET /files/{file_path}` がともに admin-only です。

- `/assets/*` は admin-only router として実装されている
- `GET /files/{file_path}` も admin-only router dependency 配下にある
- assets の file-backed asset response は `storage_path` を返すが、公開可否や配信用 URL を返していない
- file-backed asset の実ファイル表示は consumer project 側で `/files/{path}` を直接使う前提になりやすい

この構成では、次の要求を generic core で素直に扱えない。

1. 未認証でも見られる画像・動画
2. 認証済みユーザーのみ見られる画像・動画
3. 管理者のみ見られる画像・動画

また、Bearer ベースで admin API を叩けていても、`<img>` / `<video>` のブラウザ直取得には Authorization header が自動付与されないため、`/files/{path}` の保護と相性が悪い。Cookie auth を使えばブラウザ配信との相性は良いが、現状の `/files/{path}` は asset 単位の公開レベル判定を持たず、単に path を admin-only で返すだけである。

そのため、`storage_path` 直参照ではなく、asset 自身の公開ポリシーを見て配信可否を決める asset-aware media endpoint が必要である。

## 現状整理

### 実装上の現状

- `src/fast_domain/assets/models/asset_item.py`
  - asset 共通モデルは `type`, `storage_path`, `verification_status` などを持つ
  - 公開レベルを表す `visibility` はまだ存在しない
- `src/fast_domain/assets/serializers.py`
  - file-backed asset response に `storage_path` は含まれる
  - `content_url` のような配信 endpoint は含まれない
- `src/fast_domain/files/api/routes.py`
  - `/files/upload` と `/files/{file_path}` が admin-only
  - path traversal 対策と物理 path 解決が責務で、asset 単位の認可判定は持たない
- `src/fast_domain/auth/dependencies.py`
  - `get_current_user_with_role(...)` と `get_optional_user(...)` が利用可能
- `src/fast_domain/auth/api/routes.py`
  - login 時に cookie を発行可能で、Cookie auth を browser media delivery に使える

### 仕様上のギャップ

- `docs/guides/assets/README.md` は generic `/assets` API の admin-only 方針を明記している
- `docs/guides/files/README.md` は `GET /files/{file_path}` が admin-only であることを明記している
- generic core には「asset を公開する」「認証済みのみ見せる」「admin のみ見せる」の 3 段階ポリシーがまだ存在しない
- browser 向け media delivery に必要な cookie 前提の設計指針が assets / files guide にまだない

## 期待される動作

- asset 共通モデルに visibility を持てる
- file-backed asset は `storage_path` の直接露出ではなく、asset-aware な配信 endpoint で取得する
- 新しい配信 endpoint は asset の visibility を見てアクセス可否を判定する
- visibility は少なくとも次の 3 段階を持つ
  - `public`
  - `authenticated`
  - `admin`
- browser の `<img>` / `<video>` / `<audio>` から自然に再利用できるよう、cookie auth 前提で動作する
- generic `/assets` admin API と media delivery policy を切り分ける
  - admin API: asset 管理
  - media endpoint: 閲覧配信

## 方針

### 1. asset に visibility を導入する

`AssetItemModel` に asset 共通の公開レベルを追加する。

候補:

- `public`
- `authenticated`
- `admin`

今回の方針では、新規 asset create の default visibility は `authenticated` とする。

合わせて、次の判断を明示する。

- 新規 asset create の default visibility は `authenticated`
- 既存 DB 行に対する migration/backfill 方針
- link / youtube のような file-backed ではない asset の visibility の扱い

### 2. `/media/assets/{id}` のような asset-aware endpoint を新設する

新しい endpoint は path ではなく asset ID を入口にする。

期待する処理:

1. asset を取得する
2. soft-delete 状態や file-backed 種別かどうかを確認する
3. visibility に応じて optional auth / active user / admin を判定する
4. 許可された場合のみ `storage_path` から実ファイルを返す

この endpoint は、従来の path 直指定配信を置き換える canonical media delivery endpoint とする。

- `/media/assets/{id}`
  - フロント向けの canonical media delivery endpoint
  - asset policy を見て認可する
- `GET /files/{path}`
  - 廃止対象
  - 互換性は残さない

### 3. クライアントは `storage_path` ではなく media endpoint を使う

asset serializer / schema には、少なくとも consumer project が media endpoint を組み立てやすい情報が必要である。

今回の方針では response の `storage_path` は廃止し、フロント向け canonical field として `content_url` を返す。
内部実装上の保存先は引き続き server-side で管理するが、API response では露出しない。

cookie auth 前提とし、browser が cookie を送信する構成を標準導線にする。

### 4. cookie 前提の browser media delivery を guide と test に落とす

必要な確認事項:

- login response の auth cookie が browser media request で使えること
- `public` asset は未認証で取得できること
- `authenticated` asset は未認証で拒否、認証済み user/admin で許可されること
- `admin` asset は user を拒否し admin を許可すること

## 実装計画

1. asset visibility の仕様を定義する
2. `AssetItemModel` に visibility を追加し、schema / serializer / create flow の扱いを設計する
3. file-backed asset 配信用の `GET /media/assets/{id}` endpoint を追加する
4. media endpoint 内で optional auth / active user / admin の visibility 判定を実装する
5. media endpoint から `storage_path` を安全に解決して実ファイルを返す
6. asset response から `storage_path` を廃止し、`content_url` に統一する
7. Cookie auth 前提の integration test を追加する
8. assets / files / auth / testing guide を現行実装に合わせて更新する
9. `GET /files/{path}` を削除し、関連 docs / test を整理する
10. `docs/guides/tmp/` に mine-py 向け修正指示書を追加する

## 論点

### 1. visibility の default

新規作成 asset の default visibility は `authenticated` とする。

必要な実装論点:

- create API で visibility を省略した場合の default
- 既存 DB 行の backfill を `authenticated` に寄せるかどうか
- consumer project 側で create 時に明示 override できるか

### 2. link / youtube の扱い

今回の media endpoint は file-backed asset 向けが主眼である。

- image / video / audio は media endpoint で返す
- link / youtube は `url` / `youtube_url` を使う既存挙動を維持するか
- それでも visibility を asset 共通属性として持たせるか

を整理する必要がある。

### 3. `GET /files/{path}` の扱い

今回の方針では `GET /files/{path}` は削除する。

必要な整理:

- 関連 test を削除または media endpoint 向けに置換する
- guide から旧 endpoint の説明を除去する
- 共有 route としての export 影響を整理する

### 4. response で `storage_path` をどう扱うか

今回の方針では API response の `storage_path` は廃止し、`content_url` に統一する。

必要な整理:

- serializer / schema / test の全面更新
- docs 内の response 例の置換
- DB 内部表現としての `storage_path` と API 表現を明確に分離する

### 5. 動画配信の Range request

当面は `FileResponse` の既存挙動を活かす想定だが、`/media/assets/{id}` 導入後も video/audio 再生で必要な header と partial content の挙動を確認する必要がある。

## 完了基準

- asset 共通モデルに visibility が導入されている
- file-backed asset を配信する canonical endpoint が `/media/assets/{id}` として定義されている
- `public` / `authenticated` / `admin` の 3 段階 visibility が integration test で固定されている
- Cookie auth 前提で browser media delivery を行う方針が guide に記載されている
- assets response では `storage_path` ではなく `content_url` が返る
- `GET /files/{path}` が削除され、関連 docs / test が整理されている
- `docs/guides/tmp/` に mine-py 向け修正指示書が追加されている

## 関連ドキュメント

- `docs/guides/assets/README.md`
- `docs/guides/files/README.md`
- `docs/guides/auth/README.md`
- `docs/guides/testing/README.md`
- `docs/issues/completed/032_separate_asset_and_file_upload_locations.md`
- `docs/issues/completed/043_auth_testing_standardization_for_consumer_projects.md`
- `docs/issues/completed/047_assets_documentation_alignment_and_refactor_scope.md`
- `src/fast_domain/assets/models/asset_item.py`
- `src/fast_domain/assets/serializers.py`
- `src/fast_domain/files/api/routes.py`
- `src/fast_domain/auth/dependencies.py`
- `src/fast_domain/auth/api/routes.py`
