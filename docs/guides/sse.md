# SSE Guide

`fast_domain.sse` は Server-Sent Events (`text/event-stream`) を返す endpoint
向けの小さなヘルパーです。fast-domain 自身の router や task はこの package を
使っておらず、下流 project の endpoint が直接 import して使います。

- feature declaration、`config` の項目、router の自動登録はありません。
  設定は `SSEConfig` を `sse_response()` に渡して行います。
- 実際の送出は `sse-starlette` の `EventSourceResponse` が行います。
  `sse-starlette` は fast-domain の core dependency なので、extra の追加
  インストールは不要です。

## 公開 API

```python
from fast_domain.sse import SSEConfig, SSEEvent, format_sse_event, sse_response
```

### `SSEEvent`

wire format に変換する前の event です (`frozen=True` の dataclass)。

```python
@dataclass(frozen=True)
class SSEEvent:
    data: str
    event: str | None = None
    id: str | None = None
    retry: int | None = None

    @classmethod
    def json(
        cls,
        data: object,
        *,
        event: str | None = None,
        id: str | None = None,
        retry: int | None = None,
    ) -> "SSEEvent": ...
```

`SSEEvent.json()` は `data` を `json.dumps(data, ensure_ascii=False,
separators=(",", ":"))` で compact な JSON 文字列にして `SSEEvent` を作ります。
dict / list をそのまま流したいときに使います。日本語などの非 ASCII 文字は
エスケープされません。

### `format_sse_event`

```python
def format_sse_event(event: SSEEvent) -> str
```

`SSEEvent` を `text/event-stream` の文字列にします。

- 行は `event` → `data` → `id` → `retry` の順に出力され、末尾は空行 (`\n\n`)
  です。`None` のフィールドは出力されません。
- `data` 内の改行 (`\n` / `\r\n` / `\r`) は `\n` に正規化され、1 行ごとに
  `data:` 行へ分割されます。
- `event` / `id` に改行が含まれると `ValueError`
  (`SSE event field must be a single line` など) を送出します。
- `retry` が負数のときも `ValueError` を送出します。
- `SSEConfig.retry` の補完は行いません。補完は `sse_response()` が行います。

```python
>>> format_sse_event(SSEEvent(data="a\nb", event="update", id="1", retry=0))
'event: update\ndata: a\ndata: b\nid: 1\nretry: 0\n\n'
```

### `SSEConfig`

`sse_response()` に渡す共通設定です (`frozen=True` の dataclass)。

| フィールド | 型 | 既定値 | 用途 |
|------------|----|--------|------|
| `ping` | `int` | `15` | `EventSourceResponse(ping=...)` に渡す keep-alive ping の間隔 (秒) |
| `retry` | `int \| None` | `3000` | `retry` 未指定の event に補う再接続間隔 (ミリ秒)。`None` で補完しない |
| `media_type` | `str` | `"text/event-stream"` | response の media type |
| `cache_control` | `str` | `"no-cache"` | `Cache-Control` header |
| `connection` | `str` | `"keep-alive"` | `Connection` header |
| `x_accel_buffering` | `str` | `"no"` | `X-Accel-Buffering` header (nginx の buffering 無効化) |
| `extra_headers` | `Mapping[str, str]` | `{}` | 追加 header。既定 header の上書きにも使える |

`response_headers() -> dict[str, str]` は `Cache-Control` / `Connection` /
`X-Accel-Buffering` に `extra_headers` を重ねた dict を返します。

`extra_headers` で既定 header を上書きするときは、`Cache-Control` のように
既定と同じ表記のキーを使ってください。`cache-control` のように大文字小文字を
変えると上書きではなく別のキーとして dict に残ります。

### `sse_response`

```python
def sse_response(
    events: AsyncIterable[SSEMessage],
    config: SSEConfig | None = None,
) -> Response
```

`events` を `EventSourceResponse` にして返します。戻り値の型は
`starlette.responses.Response` です。`config` を省略すると `SSEConfig()` を使います。

`SSEMessage = SSEEvent | str | bytes` (`fast_domain.sse.response.SSEMessage`。
`fast_domain.sse` の `__all__` には含まれません) で、yield した値は次のように
扱われます。

| yield する値 | 扱い |
|--------------|------|
| `SSEEvent` | `format_sse_event()` で整形して送出。`retry` が `None` で `config.retry` があれば補う |
| `str` | `SSEEvent(data=<str>, retry=config.retry)` として整形して送出 |
| `bytes` | 整形せずそのまま送出。`\n\n` での区切りは呼び出し側の責任 (`b": keep-alive\n\n"` のような comment 行にも使える) |

`retry` の補完は event ごとに行われるため、`config.retry` が `None` でなければ
全 event に `retry:` 行が付きます。付けたくない場合は `SSEConfig(retry=None)` を渡します。

再接続時の `Last-Event-ID` header の解釈と event の再送は、このヘルパーでは
行いません。必要なら endpoint 側で処理してください。

## 最小の endpoint

```python
import asyncio
from collections.abc import AsyncIterator

from fastapi import APIRouter

from fast_domain.sse import SSEConfig, SSEEvent, sse_response

router = APIRouter()


@router.get("/events")
async def events():
    async def body() -> AsyncIterator[SSEEvent]:
        for tick in range(3):
            yield SSEEvent.json({"tick": tick}, event="tick", id=str(tick))
            await asyncio.sleep(1)

    return sse_response(body(), SSEConfig(ping=10, retry=5000))
```

このとき response body は次のようになります。

```text
event: tick
data: {"tick":0}
id: 0
retry: 5000

event: tick
data: {"tick":1}
id: 1
retry: 5000

event: tick
data: {"tick":2}
id: 2
retry: 5000

```

## auth との組み合わせ

`SSEConfig` の docstring どおり、認証は stream を組み立てる前に解決します。
route の auth dependency は response の終了まで DB session を保持し得るため、
長時間続く stream には向きません。
[Auth Guide の Stream-Safe Auth](./auth/README.md#stream-safe-auth-for-sse-and-long-polling)
にある `fast_domain.auth.streaming.resolve_stream_auth_user()` を endpoint の
先頭で呼びます。戻り値の `StreamAuthUser` は SQLAlchemy から切り離されているため、
stream の間保持しても auth 用の DB session は開いたままになりません。

```python
from collections.abc import AsyncIterator

from fastapi import APIRouter, Request

from fast_domain.auth.streaming import resolve_stream_auth_user
from fast_domain.sse import SSEEvent, sse_response

router = APIRouter()


@router.get("/admin/events")
async def admin_events(request: Request):
    user = await resolve_stream_auth_user(request, required_role="admin")

    async def body() -> AsyncIterator[SSEEvent]:
        yield SSEEvent.json({"hello": user.email}, event="ready")

    return sse_response(body())
```

- 認証に失敗したときは stream が始まる前に `401` (未認証) / `403` (role 不足) の
  通常の JSON response になります。SSE の response にはなりません。
- stream の中で DB を読む場合は、tick ごとに短命の session を開いて閉じます。
  auth 用の session や request scope の session を stream の間保持しないでください。
- 複数 tenant を使う場合は `resolve_stream_auth_user(request, tenant=...)` を使います。
  詳細は [Tenants guide](./auth/tenants.md#stream-safe-auth-with-tenants) を参照してください。

## 関連

- 実装: `src/fast_domain/sse/`
- テスト: `tests/unit_tests/test_sse.py`,
  `tests/integration_tests/test_streaming_auth.py`
- [Auth Guide](./auth/README.md)
