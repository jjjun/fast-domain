# mine-py 修正指示書: asset visibility と media endpoint 移行

## 目的

`fast-domain` 側で assets の配信仕様が変更されたため、`mine-py` 側も追従する。

今回の前提変更:

- asset に `visibility` が入った
- file-backed asset の API response は `storage_path` ではなく `content_url`
- asset の canonical 配信口は `GET /media/assets/{id}`
- `GET /files/{path}` は廃止
- ブラウザ向け media 表示は cookie auth 前提

## 必須対応

### 1. API client / 型定義の更新

- asset response 型から `storage_path` を削除する
- asset response 型に `content_url: string | null` を追加する
- asset response 型に `visibility: "public" | "authenticated" | "admin"` を追加する

### 2. 画像・動画・音声表示コードの更新

- `storage_path` から URL を組み立てている箇所をやめる
- `content_url` をそのまま `<img>` / `<video>` / `<audio>` に渡す
- `content_url === null` の場合の表示分岐を追加する

### 3. create / update フォームの更新

- asset create UI に `visibility` を追加する
- default は `authenticated`
- asset edit UI がある場合は `visibility` を更新できるようにする

### 4. 認証方式の確認

- asset media 表示は cookie auth 前提で動作確認する
- login 後にブラウザの cookie が `/media/assets/{id}` に送られることを確認する
- Bearer を `<img src>` などに載せる実装は削除する

### 5. 古い `/files/` 依存の削除

- `/files/{path}` を参照する client code を削除する
- `storage_path` を URL と見なす helper を削除する
- `files` proxy や `/files/` 直参照のテストがあれば削除または置換する

## 画面別の確認ポイント

- asset 一覧で画像サムネイルが表示される
- 詳細画面で video / audio が再生される
- 未ログイン時に `public` asset は見える
- 未ログイン時に `authenticated` asset は見えない
- 一般ユーザーで `admin` asset は見えない

## テスト修正の指示

- frontend unit test / component test の mock response を `content_url` ベースに置き換える
- E2E があれば `public` / `authenticated` / `admin` の 3 ケースを追加する
- `/files/` を前提にした expectation を全て削除する

## 移行時の注意

- `youtube` / `link` は `content_url = null` のままでも正常
- `storage_path` は server 内部情報なので、UI で保持しない
- 旧互換は残さない前提で進める
