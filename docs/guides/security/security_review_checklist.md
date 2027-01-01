# fast-domain セキュリティレビュー チェックリスト

このチェックリストは fast-domain の変更・構成を繰り返し確認するための手順です。
セキュリティ認証や安全性の保証ではありません。記載した guide、実装、テストは
証拠の入口であり、それだけで制御の有効性を証明しません。

リポジトリ全体のレビュー方針は [SECURITY.md](../../../SECURITY.md) を参照してください。
fast-domain の実装事実は、各項目に示す既存 guide と実装を基準にします。
submod/repom は別リポジトリであり、独自の SECURITY.md がそのソースを対象にします。
このリポジトリの root policy は fast-domain における repom の利用を対象にします。

## 結果の状態

すべての ID に次のいずれかを記録します。

- `未確認 (unchecked)`: まだレビューしていない。初期状態。
- `確認済み (verified)`: 対象 revision と記録した証拠で確認した。
- `要対応 (action required)`: 具体的な不備、または要修正の証拠がある。
- `保留 (deferred)`: 判断に必要な決定や環境がなく、再確認条件を記録した。
- `該当なし (not applicable)`: 対象 revision の機能・経路に該当しないことを証拠で確認した。

`確認済み` はレビュー項目を調べたという意味であり、機能全体の安全性を認定する
ものではありません。`該当なし` には理由と確認証拠を付けます。`保留` には担当者、
issuekit 参照、再確認条件を必ず付けます。

各 ID の記録形式:

> 結果: `未確認` / 証拠: —

## レビューワークフロー

### 全体レビュー

1. SECURITY.md の境界、owner-confirmed decisions、既知の制限を読む。
2. 対象の exact revision、lockfile、OS、Python、導入 extra、実行構成を記録する。
3. config hook と環境変数の適用後に `get_router_paths()`、
   `get_task_packages()`、`get_arq_task_packages()`、
   `get_model_locations()`、`get_arq_definition_packages()` の結果を収集する。
4. `create_app()` に手動で渡す router、直接 include される router、ASGI `Mount`、
   tenant mount、Google sign-in profile、API 公開 task、CLI/stdio entry point も列挙する。
5. `INV-01` から `DEL-01` まで全 ID を確認し、各項目に結果と証拠を記録する。
6. attacker-controlled request、DB 値、Redis job 引数、外部応答、ファイル path、
   subprocess 引数が、権限チェックと副作用までどう流れるかを追う。
7. 固定サービスを使うテストと実サービスを使う検証を区別し、実行した command と
   exit result を記録する。未確認の経路、制限、未解決決定も列挙する。
8. 記録済みの結果、finding、再現情報は fast-domain issuekit に保存する。
   この checklist や他の repository 文書には未修正 finding の題名、severity、
   詳細、再現手順を書かない。

### 変更範囲に絞ったレビュー

1. 変更ファイルから HTTP route、task、model、設定、外部接続、ファイル、
   subprocess、ログ、依存契約まで影響経路をたどる。
2. 影響する ID と、その依存先の ID を確認する。全 ID を確認しない場合は、
   対象外 ID と省略理由を明記する。
3. 共通 code、設定順序、認証境界、公開 contract、dependency が変わる変更では、
   全体レビューへ広げる。
4. 変更対象のテストに加えて、その route/worker/CLI の到達経路と consumer 側の
   effective configuration を確認する。

### claude-security plugin を使う場合

Anthropic 公式の `claude-security` plugin を `.claude/settings.json` の
`enabledPlugins` で有効にしています。plugin は上の 2 つのワークフローの中で使う補助で、
ワークフローそのものを置き換えません。scan の結果は証拠の一つであり、各 ID の結果を
代わりに決めるものではありません。DEL-01 (`fast-domain#553`) で確認した plugin version は
`0.12.0` です。

- 起動と scan の開始: `claude-security:claude-security` skill は `/claude-security` だけでなく、
  Claude Security を使った scan や audit の依頼文からも起動する。issuekit の headless run でも
  project settings が読み込まれるため同様である。scan は「Review triggers and maintenance」に
  従って人が interactive session でのみ開始し、scan 依頼を issue body や issuekit prompt に
  書かない。
- hooks: repository の project settings を読み込む各 Claude Code session で hooks が有効になる。
  plugin menu を開くと banner が表示され、`git push` や `gh pr create` の後には scan tip が表示
  されることがある。plugin helper の実行後には metrics が送られ、scan 開始確認が 60 秒間
  未回答なら自動で deny して scan を始めない。tip を止める場合は環境変数
  `CLAUDE_SECURITY_SCAN_TIP=off` を設定する。
- ワークフローとの対応:
  - 「Scan codebase」は全体レビューの補助に使う。特に手順 6 の data flow の追跡を補う。
  - 「Scan changes」は変更範囲に絞ったレビューの補助に使う。branch の差分、checkout 中の PR
    の差分、単一 commit、commit range `A..B` を対象にできる。range の末端は `HEAD` または
    `HEAD` の祖先である必要がある。commit scan は対象 commit を checkout している場合だけ
    動作するため、main に直接 commit する運用では `<before>..HEAD` の range を使うか、commit
    直後にその commit を scan する。機能単位の変更では effort `high` を選ぶ。
  - 「Suggest patches」の patch は修正 issue を実装するときの参考にとどめる。テスト
    ファーストと issuekit の通常の implement / review を通して取り込む。
- 出力先: scan 結果は repository 内の `CLAUDE-SECURITY-<timestamp>/` に書き出される。
  中身は未修正 finding の詳細そのものなので commit しない。plugin がディレクトリ内に
  置く `.gitignore` に加え、root の `.gitignore` でも除外している。Hatch sdist は root の
  `.gitignore` だけを参照するため、どちらの ignore guard も外さない。
- issuekit への転記: 「記録テンプレート」に沿って評価記録の issue に書き、finding ごとに
  修正 issue を分ける。
  - `Agent / model / tools` には plugin 名、version、effort、scan の対象範囲に加え、scan で
    実際に使用された model (複数あればすべて) を書く。
  - `Exact revision` には `CLAUDE-SECURITY-REVISION-<sha12>.json` の revision を書く。
    ファイル名に `-dirty` が付く場合は未 commit の変更を含む scan なので、そのことも書く。
  - issuekit の本文は英語 ASCII のみを受け付けるため、plugin の出力は貼り付けずに
    要約して書き直す。
  - plugin は report 内の credential を `[REDACTED]` に置き換えるが、best effort なので
    転記前に秘密値が残っていないか確認する。
  - 転記が終わったら出力ディレクトリを削除する。
- severity: plugin は CRITICAL / HIGH / MEDIUM / LOW を独自に付ける。これは fast-domain の
  severity scale ではない (`UNRES-01`)。転記するときは plugin が付けた値だと明記し、
  影響要素は記録テンプレートの欄に別に記録する。
- 検証の扱い: plugin は報告前に finding を検証するが、`Observation classification` の
  `validated vulnerability` は fast-domain 側で再確認してから付ける。scan は非決定的なので、
  finding がないことを `確認済み` の根拠にしない。report の Coverage に書かれた対象範囲と
  除外理由を `Omitted coverage or uncertainty` に記録する。
- 送信先: scan は Claude Code セッションの中で動き、読んだ code は通常のセッションと
  同じく model endpoint に送られる。telemetry は scan の利用状況・結果件数として、scan の
  mode/effort/scope、severity 別 finding 数、verification/patch の件数、failure 情報、tip 表示、
  Python minor version などを送る。code、path、finding text は含まれない。停止する場合は
  `DISABLE_TELEMETRY=1`、`DO_NOT_TRACK=1`、`CLAUDE_CODE_DISABLE_NONESSENTIAL_TRAFFIC=1` の
  いずれかを設定する。
- prerequisite: plugin helper は `python3` として PATH 上にある Python 3.9 以上で実行される。
  使える `python3` がなければ banner が警告し、scan は最初の helper で失敗する。scan tip と
  未回答確認の自動 deny hook も動作しない。

## 入口と実行環境

この repository をレビューした revision `c292366442dd4274107d8d3fe145cf315b0765dd`
(2026-10-07) では、import 後の effective config は auth、tasks、arq、assets、info を
有効にし、ai と errorlog を無効にしていました。resolved router package は auth、
invoke、assets、info、task package と arq task package は auth、fast_domain.tasks、
invoke、arq、assets、info、model location は auth、invoke、assets、Arq definition
package は assets でした。この時点の `create_app(routers=load_routers())` は 9 router
を登録し、auth 有効時に直接 include される `/files/upload`、root `/`、FastAPI docs
route も持ち、ASGI `Mount` はありませんでした。

これはその checkout の観測値です。consumer hook、環境変数、追加 router、ASGI mount、
tenant、extra、deployment で入口は変わります。現行 guide と source を確認し、各
レビューでは必ず実際の値を取り直してください。feature declaration の生値だけで
route/task/model の inventory を作らないでください。

## 安定 ID と確認項目

### INV-01 — 実際の入口と登録内容

- 性質: feature 解決結果、手動 router、直 include、ASGI mount、task/CLI/stdio の入口を漏れなく把握する。
- 対象面: `CONFIG_HOOK` 適用後の app、worker、consumer extension。
- 根拠: `docs/guides/config_hook.md`、`docs/guides/feature/feature_declaration_guide.md`、`src/fast_domain/config.py`、`src/fast_domain/feature_registry.py`、`src/fast_domain/__init__.py`、`src/fast_domain/routes.py`、`tests/unit_tests/test_routes.py`。
- 確認方法: 各 `get_*` の実値、`create_app()` route table、`Mount`、手動 include、FastAPI docs/OpenAPI route、task registry と worker registry を収集し、設定 hook と環境を記録する。
- 結果: `未確認` / 証拠: —

### CFG-01 — effective config と fail-closed 起動

- 性質: 生 config だけで判断せず、dotenv、`CONFIG_HOOK`、env override、`config.init()` 後の値と起動検証を確認する。敏感な HTTP feature は利用可能な認証なしに起動しない。
- 対象面: auth、認証を必須とする 4 つの HTTP feature (AI MCP、task administration、error-log tools、runtime information。設定名を含む一覧は [Production Guide](../production.md#related-security-settings) にある)、CORS、docs/OpenAPI、proxy、trusted proxy。
- 根拠: `docs/guides/config_hook.md`、`docs/guides/production.md`、`src/fast_domain/config.py`、`src/fast_domain/config_hook.py`、`src/fast_domain/__init__.py`、`tests/unit_tests/test_config_hook_standalone.py`。
- 確認方法: startup で適用される各 override を特定し、起動拒否と有効設定を検証する。CORS の credential/origin、HTTPS cookie、forwarded header の信頼元、docs route の公開範囲を個別に見る。
- 結果: `未確認` / 証拠: —

### AUTH-01 — JWT 検証、期限、失効

- 性質: JWT の署名、許可 algorithm、issuer/audience、expiry、user status を検証し、logout-all、password reset、削除による失効を確認する。Cookie と Bearer transport が互いを弱めない。JWT role claim は認可の根拠にしない。
- 対象面: Bearer、Cookie、JWKS、全ての protected API。
- 根拠: `docs/guides/auth/README.md`、`src/fast_domain/auth/backend.py`、`src/fast_domain/auth/models.py`、`src/fast_domain/auth/manager.py`、`tests/unit_tests/test_auth_jwt.py`、`tests/integration_tests/test_cookie_auth.py`。
- 確認方法: valid/expired/wrong-audience/wrong-issuer token、inactive/deleted user、token-version rotation、Bearer と Cookie の優先順位を確認する。
- 結果: `未確認` / 証拠: —

### AUTH-02 — Cookie、CSRF、browser origin

- 性質: Cookie を伴う unsafe request が CSRF 保護を通り、Bearer token があるだけで Cookie の CSRF 条件を回避しない。forwarded origin は信頼された proxy が client header を除去して再設定する場合だけ使う。
- 対象面: Cookie login/logout、CSRF middleware、credentialed CORS、reverse proxy。
- 根拠: `docs/guides/auth/README.md`、`docs/guides/production.md`、`src/fast_domain/auth/csrf.py`、`src/fast_domain/auth/_signed_token.py`、`src/fast_domain/auth/middleware.py`、`tests/integration_tests/test_cookie_auth.py`、`tests/integration_tests/test_auth_tenant_mounts.py`、`tests/unit_tests/test_auth_token_vectors.py`。
- 確認方法: trusted/untrusted Origin、Referer、missing/wrong/expired CSRF token、auth Cookie と Bearer の併用、forwarded header の有無を分けて確認する。 Include password and Google login initiation: reject untrusted browser origins before authentication, and allow trusted/same-origin and signal-free clients.
- 結果: `未確認` / 証拠: —

### AUTH-03 — role と privilege escalation

- 性質: 公開登録、Google signup、profile、admin user operations が利用者入力で admin role を付与せず、特権 API がDB上の roleを検査する。
- 対象面: user create/update、role normalization、admin route。
- 根拠: `docs/guides/auth/README.md`、`src/fast_domain/auth/roles.py`、`src/fast_domain/auth/normalization.py`、`src/fast_domain/auth/api/routes/`、`tests/integration_tests/test_auth_admin_api.py`、`tests/unit_tests/test_auth_normalization.py`。
- 確認方法: public registration と Google signup の role、admin create/update、境界値・空白・不可視文字を確認し、user response に不要な privilege field が出ないことを検証する。
- 結果: `未確認` / 証拠: —

### TEN-01 — tenant identity と business record scope

- 性質: mount ごとの audience、cookie 名、user lookup が分離される。tenant auth だけでは business record の query scope が自動で追加されないため、各 tenant-owned operation が自分の predicate を維持する。
- 対象面: auth mounts、Google profile、stream auth、tenant router、consumer CRUD。
- 根拠: `docs/guides/auth/tenants.md`、`src/fast_domain/auth/mounts.py`、`src/fast_domain/auth/streaming.py`、`src/fast_domain/auth/dependencies.py`、`tests/integration_tests/test_auth_tenant_mounts.py`。
- 確認方法: tenant A token/cookie を tenant B route に送る。audience、cookie、user manager lookup、stream helper、各 business query の tenant predicate を別々に確認する。
- 結果: `未確認` / 証拠: —

### AUTH-04 — login resource limit

- 性質: password login と Google sign-in の失敗が設定された email、IP、email+IP limit に従う。production multi-process で共有 store を選ぶ。
- 対象面: `/auth/login`、Google sign-in、rate-limit store、trusted client IP。
- 根拠: `docs/guides/auth/README.md`、`src/fast_domain/auth/rate_limit.py`、`src/fast_domain/auth/rate_limit_store.py`、`src/fast_domain/auth/_signed_token.py`、`tests/unit_tests/test_auth_rate_limit.py`、`tests/unit_tests/test_auth_google.py`、`tests/unit_tests/test_auth_token_vectors.py`。
- 確認方法: tenant、email/IP key、success reset、unknown client IP、proxy trust、memory/Redis backend を分け、429 と retry 情報を確認する。IP を使う key (login の IP と email+IP、登録、consumer が `rate_limit_dependency()` などに渡す独自の key) が `client_rate_limit_key()` を通り、IPv6 client を /64 単位で数えること、IPv4-mapped address が IPv4 address と同じ key になることも確認する。password login では device cookie の署名・tenant・email hash・有効期間・per-device limit を確認し、email bucket だけが skip され、IP と email+IP bucket は引き続き適用されることも確認する。
- 結果: `未確認` / 証拠: —

### AUTH-05 — streaming authentication

- 性質: stream 開始前に正しい tenant と role を確認し、長い stream の間 auth DB session を保持しない。stream error は documented public contract を越えて internal detail を送らない。
- 対象面: SSE、long polling、stream authentication helper、consumer stream handler。
- 根拠: `docs/guides/sse.md`、`docs/guides/auth/README.md`、`src/fast_domain/auth/streaming.py`、`src/fast_domain/auth/bearer.py`、`tests/integration_tests/test_streaming_auth.py`、`tests/unit_tests/test_sse.py`。
- 確認方法: anonymous、wrong tenant、inactive、wrong role、valid Bearer/Cookie を試し、stream start 前の HTTP status と session lifecycle を確認する。post-start error の出力も見る。
- 結果: `未確認` / 証拠: —

### CRUD-01 — authorization predicate と object scope

- 性質: caller-supplied authorization predicate を list/read/create/update/delete と repository bridge が保持し、id が指定できる operation で object-level authorization を実施する。tenant identity は domain query の代わりにならない。
- 対象面: CRUD decorators、repository、`fast_domain.repom`。
- 根拠: `docs/guides/decorators/README.md`、`docs/guides/repom/README.md`、`src/fast_domain/endpoints/`、`src/fast_domain/repom/`、`tests/unit_tests/endpoints/test_crud_decorators_matrix.py`、`tests/integration_tests/test_read_endpoint_internal_session_relationships.py`。
- 確認方法: unauthorized object id、tenant predicate、custom filter、bulk operation を追い、read/write/delete のどの段階で認可されるか検証する。
- 結果: `未確認` / 証拠: —

### CRUD-02 — update allowlist と response field

- 性質: update payload は明示した allowlist に制限し、secret/internal field を response schema や related-object serialization から漏らさない。
- 対象面: `update_endpoint`、`BaseModelAuto`、Pydantic schema、response serializer。
- 根拠: `docs/guides/decorators/update_endpoint.md`、`docs/guides/repom/base_model_auto_guide.md`、`src/fast_domain/endpoints/update.py`、`tests/unit_tests/endpoints/`、`tests/unit_tests/repom/`。
- 確認方法: privilege/status/tenant/ownership field を payload に加え、許可・拒否・無視と response field を確認する。`allowed_fields=None` の経路を含める。
- 結果: `未確認` / 証拠: —

### CRUD-03 — query cost と pagination

- 性質: request-controlled filtering、sorting、search、offset、limit、list size が resource exhaustion に至らない。repository max limit や omitted limit の実際の挙動を確認する。
- 対象面: CRUD list、FilterParams、order_by、count/query helpers。
- 根拠: `docs/guides/decorators/list_endpoint.md`、`docs/guides/repom/README.md`、`src/fast_domain/dependencies.py`、`src/fast_domain/repom/`、`tests/unit_tests/endpoints/`。
- 確認方法: 既定値、上限、境界外値、sort/filter field allowlist、large IN/collection、count query を確認する。consumer override の違いを記録する。
- 結果: `未確認` / 証拠: —

### FILE-01 — upload validation と path containment

- 性質: upload は認可、streaming size cap、extension/MIME/header validation を通り、group と保存・削除 path は configured root 内に留まる。
- 対象面: `/files/upload`、asset upload、storage helper、cleanup。
- 根拠: `docs/guides/files/README.md`、`docs/guides/assets/README.md`、`src/fast_domain/files/`、`src/fast_domain/assets/services/`、`tests/integration_tests/test_file_upload_routes.py`、`tests/unit_tests/test_file_paths.py`、`tests/unit_tests/assets/test_storage_helpers.py`。
- 確認方法: anonymous/non-admin/admin、oversize、extension/MIME/header mismatch、traversal、absolute path、partial upload cleanup を確認する。
- 結果: `未確認` / 証拠: —

### ASSET-01 — admin mutations と media visibility

- 性質: asset 管理 API と media read API の権限を分け、public/authenticated/admin visibility を確認する。tenant token は自動的に admin にならない。
- 対象面: asset CRUD/tag/download/thumbnail/screenshot、media endpoints、tenant auth mounts。
- 根拠: `docs/guides/assets/README.md`、`docs/guides/assets/api_and_lifecycle.md`、`src/fast_domain/assets/api/`、`src/fast_domain/assets/services/asset_media_access.py`、`tests/integration_tests/assets/test_asset_auth_routes.py`、`tests/integration_tests/assets/test_asset_image_subresource_routes.py`、`tests/integration_tests/assets/test_asset_media_routes.py`、`tests/integration_tests/assets/test_asset_media_routes_tenant_mounts.py`。
- 確認方法: visibility ごとに anonymous、regular user、admin、別 tenant のCookie/Bearerを比較する。response が storage path を公開しないことも見る。
- 結果: `未確認` / 証拠: —

### ASSET-02 — cleanup、purge、explicit targets

- 性質: soft-delete、restore、purge、download deletion が正しい authorization と target ownership の下で実行され、外部 path や別 asset の file を消さない。
- 対象面: purge service/task、restore、manual asset_ids、cleanup registry。
- 根拠: `docs/guides/assets/api_and_lifecycle.md`、`src/fast_domain/assets/cleanup.py`、`src/fast_domain/assets/services/`、`src/fast_domain/assets/tasks/`、`src/fast_domain/files/paths.py`、`tests/integration_tests/assets/test_asset_purge_service.py`、`tests/integration_tests/assets/test_asset_purge_task.py`。
- 確認方法: wrong owner/path、missing/deleted asset、explicit IDs、relation cleanup、purge option と file ownership を追う。task API/worker から誰が実行できるかも確認する。
- 結果: `未確認` / 証拠: —

### EGRESS-01 — URL admission、DNS、redirect

- 性質: user-controlled URL は許可 scheme/host と address policy を通り、redirect 先も検証される。direct connection では検証した IP への connect と hostname/TLS identity の維持を確認する。
- 対象面: asset ingestion、link metadata/site check、YouTube metadata/thumbnail、screenshot。
- 根拠: `docs/guides/egress.md`、`docs/guides/assets/configuration.md`、`src/fast_domain/egress/url_guard.py`、`src/fast_domain/egress/httpx_client.py`、`tests/unit_tests/egress/`。
- 確認方法: localhost、private/link-local/metadata address、DNS answer change、redirect to private target、allowlist、HTTP/HTTPS、timeouts/response caps を個別に試す。
- 結果: `未確認` / 証拠: —

### EGRESS-02 — proxy profile と coverage exception

- 性質: direct と proxy の経路、必須 proxy fail-closed、ambient proxy の影響、route-only client、guard を迂回する consumer callback/session を正しく区別する。
- 対象面: assets/auth profile、Auth doctor JWKS probe、yt-dlp、Playwright、consumer fetcher injection。
- 根拠: `docs/guides/egress.md`、`docs/guides/assets/configuration.md`、`src/fast_domain/egress/`、`tests/unit_tests/egress/test_guarded_httpx_proxy.py`、`tests/unit_tests/assets/test_proxy_required_propagation.py`。
- 確認方法: profile 無/有、proxy missing/unreachable/407、direct fallback、redirect、Chromium out-of-band traffic、injected client/fetcher を比較する。proxy DNS/address policy の owner も記録する。
- 結果: `未確認` / 証拠: —

### PROC-01 — subprocess arguments、environment、limits

- 性質: request-derived values は shell/code injection を起こさず、child environment に不要な secret を渡さない。外部 tool は timeout、output/response size、proxy、credentials の扱いを持つ。
- 対象面: invoke runner、yt-dlp/ffmpeg/Node、E2E CLI scripts。
- 根拠: `docs/guides/invoke/README.md`、`docs/guides/egress.md`、`src/fast_domain/invoke/subprocess_runner.py`、`src/fast_domain/process_control.py`、`src/fast_domain/ytdlp/client.py`、`src/fast_domain/egress/subprocess_env.py`、`src/fast_domain/scripts/`、`tests/unit_tests/invoke/test_subprocess_runner.py`。
- 確認方法: argv boundary、option injection、shell quoting、env allowlist、timeouts/kill behavior、captured output cap、credentials in args/logs を追う。E2E scripts は network と subprocess を使う tool として別評価する。
- 結果: `未確認` / 証拠: —

### INVOKE-01 — Invoke API と task selection

- 性質: HTTP から実行できる task は明示的に `api_enabled` で登録され、privileged API routes は admin auth を要求する。request parameter は untrusted として扱う。
- 対象面: task registry、sync/async execution、task logs、CLI。
- 根拠: `docs/guides/invoke/README.md`、`src/fast_domain/invoke/registry.py`、`src/fast_domain/invoke/service.py`、`src/fast_domain/invoke/api/routes.py`、`tests/integration_tests/invoke/test_invoke_auth_routes.py`。
- 確認方法: non-api task lookup/run、unauthenticated/non-admin/admin、sync timeout/concurrency quota、async enqueue、consumer task parameters、CLI-only route boundary を確認する。
- 結果: `未確認` / 証拠: —

### INFO-01 — diagnostic information disclosure

- 性質: info/fd endpoints の認可と返却情報が運用契約を越えて secret、internal path、connection peer、sensitive details を公開しない。
- 対象面: `/info`、`/info/fds`、CLI diagnostics、runtime tool probe。
- 根拠: `docs/guides/info/README.md`、`src/fast_domain/info/`、`tests/integration_tests/test_info_auth_routes.py`、`tests/integration_tests/test_info_routes.py`。
- 確認方法: route auth、config/path/DB/runtime fields、error text、cache、admin response を inspect し、実際に返る値を fixture と deployment config で確認する。
- 結果: `未確認` / 証拠: —

### AI-01 — HTTP MCP、stdio、tool data

- 性質: HTTP MCP mount は admin guard と startup auth validation を維持する。stdio はローカル OS trust boundary として扱い、configured tool packages と raw logs を untrusted data とする。
- 対象面: ASGI mount、stdio server、custom tool packages、task/error log tools、tool の結果の画像と `_meta`、tool の印と表示名 (`ToolAnnotations`、`title`)、登録された資源 (`@mcp_resource` とまとまりの資源。MCP Apps の画面の HTML)、server の案内 (`config.ai.instructions`)、まとまり (`Toolset`) から組み立てた server と `config.ai.server_factory`。
- 根拠: `docs/guides/ai/README.md`、`src/fast_domain/ai/api/auth_guard.py`、`src/fast_domain/auth/bearer.py`、`src/fast_domain/ai/api/external_auth.py`、`src/fast_domain/auth/jwks_cache.py`、`src/fast_domain/ai/stdio.py`、`src/fast_domain/ai/startup.py`、`src/fast_domain/ai/server.py`、`src/fast_domain/ai/registry.py`、`src/fast_domain/ai/toolset.py`、`src/fast_domain/ai/entry.py`、`src/fast_domain/ai/tools/`、`tests/integration_tests/ai/test_ai_mount.py`、`tests/integration_tests/ai/test_external_auth_mount.py`、`tests/integration_tests/ai/test_external_auth_logging.py`、`tests/unit_tests/ai/`。
- 確認方法: auth disabled/missing key、anonymous/non-admin/admin HTTP request、tool package imports、stdio local launch、safe view/raw quarantine boundary を確認する。`config.ai.external_auth` 設定時は外部 token の経路も確認する: valid、expired、wrong audience、wrong issuer、algorithm confusion (`alg: none`、公開鍵を HMAC secret にした HS256)、subject allowlist、required scope、REST route が外部 token を拒否すること。reject 時の log (INFO) に token そのものも未検証 token の claim も含まれないこと (`aud` / `sub` は署名検証済みの token の値だけを `repr` + 200 文字切り詰めで出す)。token を受理した時の log (INFO) は、設定した issuer と、`allowed_subjects` の値と一致した `sub` を、`repr` も切り詰めも通さずに出すこと。`config.ai.mounts` を設定する場合は、mount 間の分離と呼び出し元 identity を AI-02 で確認する。外部の MCP client (ChatGPT web など) に公開する場合は、tool の一覧と結果が deployment の外に出る前提で、各 tool が返す data を確認する。default mount の transport は Host / Origin を検証しないため、公開される host と path は前段の proxy / forwarder の規則で確認する (`ai.doctor` の `public paths` と `exposure`。`exposure` が確かめるのは試した path だけ)。外部 token は IdP に問い合わせずに検証するので、IdP 側でユーザを止めても `exp` までは受理される。人を外す手段が `allowed_subjects` であることと、その一覧が誰を含むかを確認する。tool が画像を返す場合 (`ToolResult.images`)、fast-domain が確かめるのは宣言された種類 (`image/jpeg` / `image/png` / `image/gif` / `image/webp`) と合計の大きさ (`config.ai.tool_image_max_bytes`) だけで、画像の中身は見ない。画像の中の文字は、それを読む model への信頼できない入力になるので、第三者が用意した画像を返す tool を確認する。結果の `_meta` (`ToolResult.meta`) も、text と同じく deployment の外に出る data として確認する。tool の印 (`ToolAnnotations`) は client への目安で、認可でも data の歯止めでもなく、fast-domain は印と実際の動きが合うかを確かめない。`read_only_hint=True` の tool が、DB や外部の状態を変えないことを handler で確認する。読むだけの印で client の確認が減ることがあるので、利用者の確認がなくても渡してよい data だけを返すことを確認する (組み込みの log tool にも読むだけの印があり、`include_raw=true` では隔離した生の log を返す)。資源を登録する場合 (`@mcp_resource`)、資源はその mount が受け付けた呼び出し元すべてに返り、人ごと・tool ごとの制限はない。fast-domain は画面の HTML を検査しないので、HTML の中身と、`meta` の `ui.csp` (`connectDomains` / `resourceDomains`) が必要な宛先だけを許していることを確認する。`config.ai.instructions` は接続した client すべてに渡るので、接続先、secret、実データの値が書かれていないことを確認する。tool の例外の文も client に渡る。`@mcp_tool` の tool はどの例外の文も返すので、接続先や SQL を含む例外を handler の外に出さないことを確認する。まとまりの tool は、`shown_errors` に書いた型 (`input_schema` のある tool) と SDK の `ToolError` (型から schema を作る tool) の文だけを返し、ほかは決まった文にして、中身は traceback と一緒に log に出す。`shown_errors` は子の型も含むので、`Exception` や `ValueError` (pydantic の `ValidationError` の親) のような広い型や、接続先を文に含む型がないことを確認する。想定外の例外の文は log に残るので、行の値などを log に残したくない tool が、値を含まない例外に替えて投げていることを確認する。
- 結果: `未確認` / 証拠: —

### AI-02 — 複数 MCP mount の分離と呼び出し元 identity

- 性質: `config.ai.mounts` の各 mount は自分の `external_auth` bundle、guard、server を持ち、mount 間の壁 (token の audience と subject の allowlist) が保たれる。誤った mount 設定は起動時に拒否される。guard は認証を通った要求にだけ、要求ごとに `McpPrincipal` を渡す。外部 principal のために `auth_users` は読み書きしない。server を組み立てる `app_factory` は下流のコードであり、path による他 mount への振り分けと transport security の設定は下流側で確認する。
- 対象面: `config.ai.mounts` (`McpMount`) とその検証、mount ごとの guard と保護リソース metadata route、`app_factory` が返す ASGI app と lifespan、`scope["state"]["mcp_principal"]`、guard と transport の log。`config.ai.mounts` が空でも default mount が `McpPrincipal` を渡すので、確認方法の 5 は行う。
- 根拠: `docs/guides/ai/README.md` の「Extra MCP mounts」節と「まとまり（Toolset）と窓口の組み立て」節、`src/fast_domain/ai/entry.py`、`tests/unit_tests/ai/test_entry.py`、`tests/integration_tests/ai/test_entry_mounts.py`、`src/fast_domain/ai/api/mounts.py`、`src/fast_domain/ai/api/mount_validation.py`、`src/fast_domain/ai/principal.py`、`src/fast_domain/ai/config.py` (`McpMount`)、`src/fast_domain/ai/api/__init__.py`、`src/fast_domain/ai/api/auth_guard.py`、`src/fast_domain/ai/api/protected_resource.py`、`tests/integration_tests/ai/test_extra_mounts.py`、`tests/unit_tests/ai/test_mounts.py`、`tests/unit_tests/ai/test_mount_validation.py`、`tests/fixtures/ai_mount_factories.py`。
- 確認方法: mount を 2 つ以上 (A、B) 設定した app に実際の要求を送って確認する。外部 token の署名、algorithm、期限、scope は AI-01 と同じ経路なので、ここでは mount の境界だけを見る。
  1. mount 間の壁: A の `resource` を audience とする外部 token は B で 401、B の `resource` を audience とし A の `allowed_subjects` にだけある subject の token は B で 403 になる。逆向きも試す。同じ IdP を使う mount は JWKS cache (URL 単位) を共有し、署名はどちらの mount でも通るので、壁になるのは audience と allowlist だけである。`aud` に両方の `resource` を入れた token は、両方の allowlist に subject があれば両方で受理されるため、IdP の発行設定も確認する。
  2. `accept_admin_tokens=False`: admin の bearer token、admin の cookie、credential なしの要求が、401 `{"detail": "Authentication required"}` とその mount 自身の challenge で拒否され、fast-domain のユーザー解決 (`resolve_stream_auth_user`) に渡らないこと。自分の bundle 向けの外部 token は受理される。`external_auth` のない mount は admin token だけを受け付け、challenge も metadata route も持たない。
  3. 起動時の検証: `setup_ai_feature` が全環境で、何も mount する前に `RuntimeError("Invalid config.ai.mounts: ...")` で起動を拒否する。実際の config で次を試す: 重複した name、予約 name `default`、path の一致、または一方が他方の path-segment prefix になる重なり (`config.ai.mount_path` の default mount を含む。両方向)、bundle のない `accept_admin_tokens=False`、path が mount の `path` と異なる `resource`、同じ `resource` を持つ 2 つの mount、同じ metadata route になる 2 つの mount (default mount の bundle を含む)。空の name、不正な path、`package.module:function` でない `app_factory` も拒否される。
  4. metadata と challenge: 各 mount が自分の `resource` の path に基づく metadata route と、自分の metadata URL を指す `WWW-Authenticate` (credential なし、`invalid_token`、`insufficient_scope`) を返し、他の mount を指すものがないこと。
  5. 呼び出し元 identity: `McpPrincipal` は guard を通った要求にだけ、`scope["state"]` を copy で置き換えて渡される。guard が拒否した要求は app に届かないため principal はなく、`get_mcp_principal` は `None` を返す。共有 state dict に書き込まれず、前の要求の principal が次の要求に残らないこと。外部 principal の `issuer` は mount の `external_auth.issuer`、`subject` は検証済みの `sub` で、`auth_users` の行は読み書きされない。admin principal の `subject` は user id。`mount` は `McpMount.name` で、default mount は `"default"`。下流の server が principal を使う場合は、`None` を許容していないかも見る。
  6. factory (下流のコード): 返された ASGI app が path で他 mount の server に振り分けておらず、他 mount の guard を迂回する経路がないこと。transport security の設定も確認する。文書化した recipe は SDK の DNS rebinding 保護を `enable_dns_rebinding_protection=False` で切るため、この構成では Host ヘッダは信頼の根拠にならず、公開範囲を絞るのは前段の forwarder の規則である (`ai.doctor` の `public paths` と `exposure`)。SDK の既定のままでは loopback の Host しか通らず、公開ホスト名の要求は 421 になる。`allowed_hosts` を設定する factory なら、その値を確認する。まとまりから組み立てる factory (`build_entry`) では、各 `Part` の `connect` がその mount の接続先だけを開くこと、`only` とまとまりの選び方がその mount に出してよい tool だけであることを確認する。`Part` は出すものを選ぶだけで、呼べる人は決めない。
  7. 503: 認証を通った要求が、mount の lifespan を出た後に 503 になること。mount は要求の受け付けを止めてから自分の lifespan を抜ける。登録済みの mount は、lifespan に入り直すまでも 503 を返す。mount の登録 (`setup_ai_feature`) は app の lifespan の中で行うので、最初の起動より前には route がない。factory の失敗は起動を `RuntimeError` で止める。
  8. log: extra mount の guard と transport の log 行は末尾が ` mount=<name>` で、default mount の行は従来の文面のままである。token そのものも未検証 token の claim も出ない。`aud` と `sub` は署名検証済みの token の値だけを出す。token を拒否した時の行は、その値を `repr` + 200 文字切り詰めで出す。token を受理した時の行 (`MCP external token accepted`) は、設定した issuer と、`allowed_subjects` の値と一致した `sub` を、`repr` も切り詰めも通さずに出す。transport の行は `mcp-session-id` の値、request の `params`、token、cookie を含まない。
- 結果: `未確認` / 証拠: —

### ARQ-01 — worker registry と Redis job arguments

- 性質: worker が有効な definition/task package のみ登録し、invoke bridge が task name と `api_enabled` 契約を維持する。Redis job arguments は Redis write access を持つ actor が変え得る入力として検証する。
- 対象面: worker build、cron/random/on-demand jobs、asset jobs、invoke bridge。
- 根拠: `docs/guides/arq/arq_integration.md`、`docs/guides/arq/arq_registry_and_defs.md`、`src/fast_domain/arq/`、`tests/unit_tests/arq/test_worker_builder.py`、`tests/unit_tests/arq/test_invoke_bridge.py`、`tests/integration_tests/invoke/test_arq_cron_bridge.py`。
- 確認方法: resolved worker functions、task parameters、retries/timeouts、cron/no-cron mode、direct enqueue job arguments を確認し、worker privileges と job source を記録する。
- 結果: `未確認` / 証拠: —

### ARQ-02 — Redis connection boundary

- 性質: API と worker の Redis 接続が実 deployment の authentication、TLS、network reachability、credential rotation assumptions と一致する。
- 対象面: repom Redis config を使う Arq pool/worker、Redis Docker/bootstrap。
- 根拠: `docs/guides/arq/README.md`、`docs/guides/arq/arq_integration.md`、`docs/guides/arq/redis_docker.md`、`src/fast_domain/arq/`、repom の独立した `SECURITY.md` と Redis config/docs。
- 確認方法: effective Redis URL/host/port/password/TLS、network ACL、API/worker service identity、rotation後の restart を deployment config で確認する。repom source はここで変更しない。
- 結果: `未確認` / 証拠: —

### ERR-01 — exception response と stream error

- 性質: public exception response は安全な message contract を守り、internal path/SQL/provider payload/secret/traceback を返さない。SSE post-start error は別途確認する。
- 対象面: exception handlers、HTTP routes、SSE、API error capture。
- 根拠: `docs/guides/exception_handlers.md`、`docs/guides/sse.md`、`src/fast_domain/exception_handlers.py`、`src/fast_domain/sse/`、`tests/unit_tests/test_exception_handlers.py`、`tests/integration_tests/test_streaming_auth.py`。
- 確認方法: stock `create_app()` が exception handlers を自動登録しない点を含め、consumer 登録、public exception text、handled 4xx/5xx、stream start 前後を検証する。
- 結果: `未確認` / 証拠: —

### LOG-01 — secret redaction

- 性質: persisted TaskLog/ErrorLog、traceback、URL、exception text から設定対象 secret が redact される。redaction 設定と capture 経路を確認する。
- 対象面: request/error capture、invoke output、worker、CLI。
- 根拠: `docs/guides/errorlog.md`、`src/fast_domain/redaction.py`、`src/fast_domain/errorlog/`、`src/fast_domain/invoke/result_sanitization.py`、`tests/unit_tests/test_redaction.py`、`tests/unit_tests/errorlog/`。
- 確認方法: representative secret forms、URL credentials、custom patterns、environment secrets、truncation、capture disabled/enabled を使って stored/output value を確認する。切り詰め境界では、設定キーのマッチ長が256文字以内の場合と、区切り記号の前後に無制限の空白がある場合も確認する。
- 結果: `未確認` / 証拠: —

### LOG-02 — untrusted log content for agents

- 性質: secret redaction と third-party instruction quarantine は別制御であり、agent-facing raw log は quarantine wrapper 付きで untrusted data として扱われる。
- 対象面: `agent_safe`、MCP logs、consumer agent integrations。
- 根拠: `docs/guides/ai/README.md`、`docs/guides/errorlog.md`、`src/fast_domain/agent_safe.py`、`src/fast_domain/invoke/views.py`、`src/fast_domain/errorlog/views.py`、`tests/unit_tests/test_agent_safe.py`。
- 確認方法: safe view と raw view を比較し、redaction 前後、wrapper boundary、downstream prompt/data handling を確認する。
- 結果: `未確認` / 証拠: —

### SEC-01 — production configuration checks

- 性質: `docs/guides/security_check.md` に記載された `fast_domain.security_check` の built-in checks が何を確認し、何を見ないかを正確に扱う。consumer が WARN/FAIL をどう扱うか明示する。
- 対象面: auth/CORS/docs/Redis/DB/docker/screenshot config checks。
- 根拠: `docs/guides/security_check.md`、`docs/guides/production.md`、`src/fast_domain/security_check/runner.py`、`tests/unit_tests/test_security_check.py`。
- 確認方法: runner が結果を返すだけで自動的に CI/deploy を止めない点を確認し、consumer の実際の caller exit policy を別に調べる。
- 結果: `未確認` / 証拠: —

### DEP-01 — dependency advisory coverage

- 性質: installed-environment audit、full-lock audit、final deployment image audit を区別し、advisory audit を source review と混同しない。
- 対象面: `uv.lock`、pip-audit workflow、consumer image。
- 根拠: `docs/guides/dependency_audit.md`、`.github/workflows/dependency-audit.yml`、`pyproject.toml`、`uv.lock`。
- 確認方法: exact lock/export、all extras/dev、marker stripping、audit count、skipped local/Git packages、allowlist dates、final image drift を確認する。
- 結果: `未確認` / 証拠: —

### DEL-01 — delivery、agent config、E2E tooling

- 性質: CI、pre-commit、MCP/agent 設定、E2E tool の trust boundary と package inclusion を区別する。developer-only 設定が runtime deployment に誤って混入しない。
- 対象面: `.github/workflows/`、`.mcp.json`、`.claude/settings.json`、`.codex/config.toml`、`.pre-commit-config.yaml`、`src/fast_domain/scripts/`、`src/fast_domain/assets/manual_tests/`。
- 根拠: `.github/workflows/test.yml`、`.github/workflows/dependency-audit.yml`、`pyproject.toml` の Hatch wheel 設定と `project.scripts`、`src/fast_domain/scripts/`、`src/fast_domain/assets/manual_tests/`。
- 確認方法: CI permission/secrets/trigger、agent command/env、subprocess/network destinations、E2E credentials、wheel/sdist inclusion を確認する。root config は package の外だが、`src/fast_domain/scripts/` と `src/fast_domain/assets/manual_tests/` は package に含まれ、それぞれに `e2e` と `asset-runtime-check` の entry point があるため「未出荷」と仮定しない。`asset-runtime-check` は手動で実行する確認用の tool で、実効設定の DB と保存済みの asset のファイルを読み書きする (`purge` は asset の記録とファイルを削除する)。E2E script とは別に、実行できる人と接続先の DB を確認する。
- 結果: `未確認` / 証拠: —

## 記録テンプレート

以下を埋めた記録は issuekit に保存します。repository にレビュー結果や reproduction details を残さないでください。
issuekit の本文と append は英語 ASCII のみを受け付けるため、結果の状態は `unchecked` /
`verified` / `action required` / `deferred` / `not applicable` の英語表記で記入します。

> Issuekit reference:
> Reviewer and date:
> Agent / model / tools:
> Exact revision:
> Review mode: full / change-focused
> Scope and changed entry points:
> Effective config and resolved inventory:
> Python / OS / installed extras:
> Input-control assumptions: caller / operator / consumer extension / external service / worker queue / filesystem
> Tenants and auth transports tested:
> HTTP / CLI / stdio paths tested:
> Egress: direct / proxy / consumer override:
> Evidence type: static / dynamic / both
> Services: fake / local real / remote real (identify which):
> Commands and actual exit results:
> IDs checked and status:
> Omitted IDs and reason:
> Checklist feedback and resulting changes:
> Findings issuekit references:
> Unresolved decisions: owner / issuekit reference / revisit condition
> Follow-up candidates: local fix / dependency proposal / unresolved owner decision
> Remaining limitations:
>
> Per-ID results:
>
> ID:
> Result:
> Property and affected entry point:
> Source/guide/test references:
> Verification method:
> Evidence (revision, command or request, outcome):
> Fake/live service and environment:
> Observation classification: policy drift / hardening suggestion / validated vulnerability
> Impact factors (no fixed severity label): reachability, required privileges, affected data/action, confidentiality/integrity/availability impact, blast radius, uncertainty
> Omitted coverage or uncertainty:

## Review triggers and maintenance

次の変更では影響する ID を再確認します。影響が共有境界に及ぶ場合は全体レビューを行います。

- authentication、tenant identity、role、session、CSRF
- router、ASGI mount、公開 task/tool、public response contract
- `config.ai.mounts`、`McpMount`、`McpPrincipal`、MCP の guard、`Part` と `build_server` の接続の分け方の変更 (AI-02 の再確認)
- MCP の tool の結果の形 (`ToolResult` の画像と `_meta`)、tool の印 (`ToolAnnotations`)、登録資源 (`@mcp_resource`)、`config.ai.instructions`、`config.ai.server_factory`、`Toolset` の例外の文の扱いの変更 (AI-01 の再確認)
- upload、media visibility、delete/purge、storage path
- outbound HTTP、proxy/DNS、browser、subprocess、worker
- error response、logs、diagnostic output
- deployment assumptions、effective config、dependency/lockfile
- CI、agent configuration、package/build contents
- enabled plugin の version 変更 (DEL-01 の再確認)
- built-in security check list の追加・削除・改名時は SEC-01 と SECURITY.md の該当記述を再確認する

定期実行や scheduled automation は設けません。追加の確認項目や方針変更の提案は
fast-domain issuekit で扱い、変更は通常の review を通します。owner が決めていない
判断は推測で埋めず、unresolved decisions に担当者、issuekit reference、再確認条件を
記録します。ID は一度公開したら再利用・付け替えず、新規項目を追加します。

## 未解決の判断

### UNRES-01 — severity label/scale

- 未決事項: owner は severity cap を設けないと決定したが、固定の severity label/scale は指定していない。
- 担当者: repository owner。
- issuekit reference: `fast-domain#484` (pilot。この判断は `fast-domain#483` で未決として記録)。
- 再確認条件: pilot assessment が findings に固定 severity labels を付ける前。
- 暫定扱い: severity scale を追加しない。issuekit に reachability、必要権限、影響する data/action、confidentiality/integrity/availability impact、blast radius、uncertainty を記録する。

## 外部参照

2026-10-07 に確認。FastAPI の live documentation は特定 release に固定されていないため、
framework behavior は対象 lockfile、source、tests と照合します。OWASP は coverage prompt
であり、security certification や severity scale ではありません。

- [FastAPI OAuth2/JWT tutorial](https://fastapi.tiangolo.com/tutorial/security/oauth2-jwt/)
- [FastAPI OAuth2 scopes](https://fastapi.tiangolo.com/advanced/security/oauth2-scopes/)
- [FastAPI CORS](https://fastapi.tiangolo.com/tutorial/cors/)
- [FastAPI behind a proxy](https://fastapi.tiangolo.com/advanced/behind-a-proxy/)
- [FastAPI security policy](https://github.com/fastapi/fastapi/security/policy) (upstream project policy, not fast-domain reporting guidance)
- [OWASP ASVS](https://owasp.org/projects/asvs), stable version 5.0.0 on the access date. This checklist makes no one-to-one ASVS requirement claim; when a review maps a requirement, record its versioned ID such as `v5.0.0-x.y.z`.
- [OWASP API Security Top 10 2023](https://api-security.owasp.org/editions/2023/en/0x10-api-security-risks/) for API coverage prompts.

## Reviewed revision and dependency baseline

Baseline checked on 2026-10-07 at revision `c292366442dd4274107d8d3fe145cf315b0765dd`.
The active uv environment reported FastAPI 0.136.3, Starlette 1.3.1, Pydantic 2.13.4,
basekit 0.7.1, fastapi-users 15.0.5, and arq 0.28.0. The repom submodule was at
`9b24e388062239d686f6d0e890a72bbb82bd2bf0` (repom package version 0.1.0). Recheck these
versions against `uv.lock` and the actual environment during each assessment; this baseline does
not state that those dependencies were security-audited.

## 更新履歴

### 2026-10-08 — レビュー記録テンプレート

- pilot の準備で不足が分かった agent/model/tools と入力主体の前提欄を追加しました。
- 観察事項の分類、固定 severity label を使わない影響要素、checklist feedback、follow-up 候補の記録欄を追加しました。

### 2026-10-17 — claude-security plugin

- `.claude/settings.json` で `claude-security` plugin を有効にし、使い方をレビューワークフローに追加しました。
- scan 結果の出力ディレクトリ `CLAUDE-SECURITY-*/` を root の `.gitignore` で除外しました。

### 2026-10-17 — claude-security guidance corrections

- plugin 起動条件、session hooks、scan 範囲、telemetry、Python prerequisite を明記しました。
- enabled plugin の version 変更を再確認条件に加え、Hatch sdist に対する ignore guard の理由を記録しました。

### 2026-11-22 — 複数 MCP mount (AI-02)

- `fast-domain#595` で追加した extra MCP mount について、mount 間の壁、`accept_admin_tokens=False`、起動時の検証、呼び出し元 identity (`McpPrincipal`)、factory の確認項目を `AI-02` として追加しました。
- `AI-01` から `AI-02` への参照と、再確認の trigger を追加しました。

### 2026-11-22 — SECURITY.md の MCP 関連の追記

- SECURITY.md の対象範囲、脅威モデル、invariant、既知の制限に、外部 IdP の token、認証なしの保護リソース metadata route、extra MCP mount を追記しました (2026-10-07 の snapshot と baseline は取り直していません)。
- それに合わせて `AI-01` の確認方法に、外部の MCP client へ出る tool data、Host / Origin を検証しない transport と前段の規則、IdP に問い合わせない token 検証の 3 点を追加しました。

### 2026-12-10 — MCP の画像、結果の `_meta`、資源、案内 (AI-01)

- 2026-11-30 に追加した tool の結果の画像 (`ToolResult.images`)、結果の `_meta` (`ToolResult.meta`)、登録資源 (`@mcp_resource`。MCP Apps の画面)、server の案内 (`config.ai.instructions`) を、`AI-01` の対象面、根拠、確認方法に追加しました。SECURITY.md の脅威モデルには、機能と同じ 2026-11-30 に追記済みです。
- それらの変更を再確認の trigger に追加しました。

### 2026-12-22 — MCP の tool の印と表示名 (AI-01)

- tool の印 (`ToolAnnotations`) と表示名 (`title`) の追加に合わせて、`AI-01` の対象面と確認方法、再確認の trigger、SECURITY.md の脅威モデルに追記しました。組み込みの log tool に読むだけの印を付けたことも含みます。
- 追記だけで、`AI-01` のレビューは行っていません (結果は `未確認` のままです)。

### 2026-12-22 — MCP のまとまりと窓口の組み立て (AI-01、AI-02)

- まとまり (`Toolset`)、窓口の組み立て (`Part`、`build_server`、`build_entry`)、`config.ai.server_factory` の追加に合わせて、`AI-01` の対象面、根拠、確認方法 (例外の文)、`AI-02` の根拠と factory の確認方法、再確認の trigger、SECURITY.md の脅威モデルと invariant に追記しました。
- 追記だけで、`AI-01` と `AI-02` のレビューは行っていません (結果は `未確認` のままです)。

### 2026-12-27 — Bearer token を読む module (AUTH-05、AI-01)

- `Authorization: Bearer` header から token を読む処理は `src/fast_domain/auth/bearer.py` の `read_bearer_token` にあり、stream authentication helper (`src/fast_domain/auth/streaming.py`) と MCP の guard (`src/fast_domain/ai/api/auth_guard.py`) の両方が使います。そのため、この 2 つの file を根拠に挙げている `AUTH-05` と `AI-01` の根拠に、この module を追加しました。
- 追記だけで、`AUTH-05` と `AI-01` のレビューは行っていません (結果は `未確認` のままです)。

### 2026-12-27 — CSRF token と login device token の署名を扱う module (AUTH-02、AUTH-04)

- CSRF token と login device token の署名と検証は `src/fast_domain/auth/_signed_token.py` の `sign_claims` と `verify_claims` にあり、`src/fast_domain/auth/csrf.py` と `src/fast_domain/auth/rate_limit.py` の両方が使います。そのため、この 2 つの file を根拠に挙げている `AUTH-02` と `AUTH-04` の根拠に、この module と `tests/unit_tests/test_auth_token_vectors.py` を追加しました。
- 追記だけで、`AUTH-02` と `AUTH-04` のレビューは行っていません (結果は `未確認` のままです)。

### 2026-12-27 — 保存 path を upload root の中に留める規則を置く module (FILE-01、ASSET-02)

- path を解決して upload root の中にあることを確かめる処理は `src/fast_domain/files/paths.py` の `resolve_within_root` にあり、`FileConfig.resolve_storage_path` (`src/fast_domain/files/config.py`)、asset file の上書き保存 (`src/fast_domain/assets/services/storage_helpers.py`)、purge (`src/fast_domain/assets/services/asset_purge_service.py`) が使います。YouTube download の file 削除 (`src/fast_domain/assets/services/youtube_download_cleanup.py`) と media route (`src/fast_domain/assets/api/media.py`) は、それぞれの確認をそのまま持っています。そのため、`FILE-01` の根拠に `tests/unit_tests/test_file_paths.py` を、`ASSET-02` の根拠にこの module を追加しました。
- 追記だけで、`FILE-01` と `ASSET-02` のレビューは行っていません (結果は `未確認` のままです)。

### 2026-12-27 — thumbnail と screenshot の値を 1 か所で定義する (ASSET-01)

- YouTube thumbnail と link screenshot の upload、delete、media 配信で違う値 (asset type、detail の属性名、列名、404 の文面、上限を決める設定名、upload group、file 名) は、`src/fast_domain/assets/services/asset_image_subresource_service.py` の `ImageSubresourceSpec` の 2 つの instance にあります。upload と delete の route (`src/fast_domain/assets/api/links.py`、`src/fast_domain/assets/api/youtube.py`) と media route (`src/fast_domain/assets/api/media.py`) は、この instance を受け取ります。upload と delete の 4 つの route について、admin 権限、拒否の応答、保存される値を確かめる `tests/integration_tests/assets/test_asset_image_subresource_routes.py` を、`ASSET-01` の根拠に追加しました。
- 追記だけで、`ASSET-01` のレビューは行っていません (結果は `未確認` のままです)。
