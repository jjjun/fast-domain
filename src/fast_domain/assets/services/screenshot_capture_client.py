"""Playwright-backed, network-restricted screenshot capture."""

from __future__ import annotations

import asyncio
import logging
from concurrent.futures import ThreadPoolExecutor
from contextlib import contextmanager
from dataclasses import dataclass
from typing import Any, Iterator, Mapping, Protocol

import httpx

from fast_domain.assets.services.bounded_parallel import ParallelOutcome
from fast_domain.config import config as fast_domain_config
from fast_domain.egress.config import EGRESS_PROFILE_ASSETS
from fast_domain.egress.deadline import ExternalFetchDeadline
from fast_domain.egress.httpx_client import (
    build_guarded_async_httpx_client,
    build_guarded_httpx_client,
)
from fast_domain.egress.policy import resolve_profile
from fast_domain.egress.proxy import ProxyRequiredError, resolve_egress_proxy
from fast_domain.egress.url_guard import (
    validate_external_fetch_url,
    validate_external_redirect_url,
)
from fast_domain.redaction import redact_url_userinfo

logger = logging.getLogger(__name__)

_SCREENSHOT_REQUEST_HEADER_ALLOWLIST = {"accept", "accept-language", "referer", "user-agent"}
_SCREENSHOT_RESPONSE_HEADER_BLOCKLIST = {
    "connection", "content-encoding", "content-length", "keep-alive",
    "proxy-authenticate", "proxy-authorization", "te", "trailer",
    "transfer-encoding", "upgrade",
}
_SCREENSHOT_ROUTE_METHODS = {"GET", "HEAD"}
_SCREENSHOT_REDIRECT_STATUSES = {301, 302, 303, 307, 308}
_CHROMIUM_NETWORK_HARDENING_ARGS = [
    "--disable-dev-shm-usage",
    "--disable-quic",
    "--disable-webrtc",
    "--force-webrtc-ip-handling-policy=disable_non_proxied_udp",
]
_SYNC_ROUTE_FETCH_EXECUTOR = ThreadPoolExecutor(
    max_workers=4,
    thread_name_prefix="screenshot-route-fetch",
)


def _chromium_launch_kwargs() -> dict[str, Any]:
    """Launch options for the capture browser, including the egress proxy.

    Page traffic is re-issued through the guarded client by page.route, but
    Chromium can still emit out-of-band requests. Without a launch proxy those
    would leave from the raw host address while page traffic went through the
    proxy, which is exactly the correlation the proxy is meant to prevent.
    """
    kwargs: dict[str, Any] = {
        "headless": True,
        "args": _CHROMIUM_NETWORK_HARDENING_ARGS,
    }
    resolved = resolve_egress_proxy(resolve_profile(EGRESS_PROFILE_ASSETS))
    if resolved is not None:
        proxy: dict[str, str] = {"server": resolved.server}
        if resolved.username is not None:
            proxy["username"] = resolved.username
            proxy["password"] = resolved.password or ""
        kwargs["proxy"] = proxy
    return kwargs


@dataclass(frozen=True)
class ScreenshotCaptureInput:
    """A screenshot request safe to process outside the persistence session."""

    asset_id: int
    url: str


class ScreenshotCaptureClient(Protocol):
    """Capture boundary used by screenshot synchronization orchestration."""

    def capture(self, url: str, *, browser: object | None = None) -> bytes | None: ...

    def capture_parallel(
        self, inputs: list[ScreenshotCaptureInput], *, parallelism: int
    ) -> list[ParallelOutcome[bytes | None]]: ...

    def capture_with_browser(self, url: str, browser: object) -> bytes | None: ...

    def open_browser(self) -> Iterator[object]: ...


class PlaywrightScreenshotCaptureClient:
    """Capture screenshots without allowing browser-owned network connections."""

    def capture(self, url: str, *, browser: object | None = None) -> bytes | None:
        url = self._validate_url(url)
        if browser is not None:
            return self.capture_with_browser(url, browser)
        try:
            outcome = self.capture_parallel(
                [ScreenshotCaptureInput(asset_id=0, url=url)],
                parallelism=1,
            )[0]
            if outcome.error is not None:
                raise outcome.error
            return outcome.value
        except ProxyRequiredError:
            raise
        except RuntimeError as exc:
            if "playwright is not installed" in str(exc):
                raise
            logger.warning(
                "Screenshot capture failed for %s: %s",
                redact_url_userinfo(url),
                redact_url_userinfo(str(exc)),
            )
            return None
        except ImportError:
            raise
        except Exception as exc:
            logger.warning(
                "Screenshot capture failed for %s: %s",
                redact_url_userinfo(url),
                redact_url_userinfo(str(exc)),
            )
            return None

    @contextmanager
    def open_browser(self) -> Iterator[object]:
        try:
            from playwright.sync_api import sync_playwright
        except ImportError:
            raise RuntimeError(
                "playwright is not installed. "
                "Install it with: pip install fast-domain[screenshots] && "
                "playwright install chromium"
            )
        with sync_playwright() as playwright:
            browser = playwright.chromium.launch(**_chromium_launch_kwargs())
            try:
                yield browser
            finally:
                browser.close()

    def capture_with_browser(self, url: str, browser: object) -> bytes | None:
        cfg = fast_domain_config.assets
        context = None
        try:
            context = browser.new_context(
                viewport={"width": cfg.screenshot_viewport_width, "height": cfg.screenshot_viewport_height},
                permissions=[],
                service_workers="block",
                java_script_enabled=cfg.screenshot_java_script_enabled,
            )
            context.route("**/*", self._handle_route)
            context.route_web_socket("**/*", self._block_web_socket)
            page = context.new_page()
            page.goto(url, timeout=cfg.screenshot_timeout_seconds * 1000, wait_until="networkidle")
            return page.screenshot(type="png", full_page=False)
        except ProxyRequiredError:
            raise
        except Exception as exc:
            logger.warning(
                "Screenshot capture failed for %s: %s",
                redact_url_userinfo(url),
                redact_url_userinfo(str(exc)),
            )
            return None
        finally:
            if context is not None:
                context.close()

    def capture_parallel(
        self, inputs: list[ScreenshotCaptureInput], *, parallelism: int
    ) -> list[ParallelOutcome[bytes | None]]:
        def run_capture() -> list[ParallelOutcome[bytes | None]]:
            capture = self._capture_parallel_async(inputs, parallelism=parallelism)
            try:
                return asyncio.run(capture)
            except BaseException:
                capture.close()
                raise

        try:
            asyncio.get_running_loop()
        except RuntimeError:
            return run_capture()
        with ThreadPoolExecutor(max_workers=1) as executor:
            return executor.submit(run_capture).result()

    async def _capture_parallel_async(
        self, inputs: list[ScreenshotCaptureInput], *, parallelism: int
    ) -> list[ParallelOutcome[bytes | None]]:
        try:
            from playwright.async_api import async_playwright
        except ImportError:
            error = RuntimeError(
                "playwright is not installed. "
                "Install it with: pip install fast-domain[screenshots] && "
                "playwright install chromium"
            )
            return [ParallelOutcome(error=error) for _ in inputs]
        try:
            async with async_playwright() as playwright:
                browser = await playwright.chromium.launch(**_chromium_launch_kwargs())
                try:
                    semaphore = asyncio.Semaphore(parallelism)

                    async def capture_one(item: ScreenshotCaptureInput) -> ParallelOutcome[bytes | None]:
                        async with semaphore:
                            try:
                                return ParallelOutcome(value=await self._capture_async(item.url, browser))
                            except ProxyRequiredError:
                                raise
                            except Exception as exc:
                                return ParallelOutcome(error=exc)

                    return await asyncio.gather(*(capture_one(item) for item in inputs))
                finally:
                    await browser.close()
        except ProxyRequiredError:
            raise
        except Exception as exc:
            logger.warning(
                "Shared screenshot browser launch failed: %s",
                redact_url_userinfo(str(exc)),
            )
            return [ParallelOutcome(error=exc) for _ in inputs]

    async def _capture_async(self, url: str, browser: object) -> bytes | None:
        url = self._validate_url(url)
        cfg = fast_domain_config.assets
        context = None
        try:
            context = await browser.new_context(
                viewport={"width": cfg.screenshot_viewport_width, "height": cfg.screenshot_viewport_height},
                permissions=[],
                service_workers="block",
                java_script_enabled=cfg.screenshot_java_script_enabled,
            )
            await context.route("**/*", self._handle_route_async)
            await context.route_web_socket("**/*", self._block_web_socket)
            page = await context.new_page()
            await page.goto(url, timeout=cfg.screenshot_timeout_seconds * 1000, wait_until="networkidle")
            return await page.screenshot(type="png", full_page=False)
        except ProxyRequiredError:
            raise
        except Exception as exc:
            logger.warning(
                "Screenshot capture failed for %s: %s",
                redact_url_userinfo(url),
                redact_url_userinfo(str(exc)),
            )
            return None
        finally:
            if context is not None:
                await context.close()

    @staticmethod
    def _block_web_socket(web_socket: Any) -> None:
        # A routed WebSocket stays disconnected unless its handler connects it.
        pass

    def _handle_route(self, route: Any, request: Any) -> None:
        if not self._should_allow_request(request.url, request.resource_type):
            route.abort()
            return
        try:
            self._fulfill_route(route, request)
        except ProxyRequiredError:
            # An operator misconfiguration, not a blocked resource. Degrading it
            # to a warning would produce a silently blank screenshot.
            raise
        except Exception as exc:
            logger.warning(
                "Screenshot route fetch blocked for %s: %s",
                redact_url_userinfo(request.url),
                redact_url_userinfo(str(exc)),
            )
            route.abort()

    async def _handle_route_async(self, route: Any, request: Any) -> None:
        if not self._should_allow_request(request.url, request.resource_type):
            await route.abort()
            return
        try:
            await self._fulfill_route_async(route, request)
        except ProxyRequiredError:
            raise
        except Exception as exc:
            logger.warning(
                "Screenshot route fetch blocked for %s: %s",
                redact_url_userinfo(request.url),
                redact_url_userinfo(str(exc)),
            )
            await route.abort()

    def _fulfill_route(self, route: Any, request: Any) -> None:
        method = str(request.method).upper()
        if method not in _SCREENSHOT_ROUTE_METHODS:
            route.abort()
            return
        cfg = fast_domain_config.assets
        deadline = ExternalFetchDeadline(cfg.external_fetch_deadline_seconds)
        deadline.check()
        current_url = self._validate_url(request.url)
        request_headers = self._request_headers(request.headers)
        future = _SYNC_ROUTE_FETCH_EXECUTOR.submit(
            self._fetch_route_response,
            method=method,
            current_url=current_url,
            request_headers=request_headers,
            deadline=deadline,
        )
        try:
            status, headers, body = future.result(timeout=deadline.remaining_seconds)
        except TimeoutError as exc:
            future.cancel()
            raise httpx.TimeoutException(
                f"screenshot route exceeded its {deadline.timeout_seconds:g} second deadline"
            ) from exc
        route.fulfill(status=status, headers=headers, body=body)

    def _fetch_route_response(
        self,
        *,
        method: str,
        current_url: str,
        request_headers: dict[str, str],
        deadline: ExternalFetchDeadline,
    ) -> tuple[int, dict[str, str], bytes]:
        cfg = fast_domain_config.assets
        visited_urls = {str(httpx.URL(current_url))}
        redirect_count = 0
        with build_guarded_httpx_client(
            profile=EGRESS_PROFILE_ASSETS,
            timeout=deadline.httpx_timeout(cfg.screenshot_timeout_seconds),
            follow_redirects=False,
            allow_private_networks=cfg.external_fetch_allow_private_networks,
        ) as client:
            while True:
                deadline.check()
                with client.stream(
                    method,
                    current_url,
                    headers=request_headers,
                ) as response:
                    deadline.check()
                    if response.status_code in _SCREENSHOT_REDIRECT_STATUSES:
                        current_url = self._next_redirect_url(
                            current_url,
                            response.headers.get("location"),
                            visited_urls=visited_urls,
                            redirect_count=redirect_count,
                            max_redirects=cfg.external_fetch_max_redirects,
                        )
                        redirect_count += 1
                        continue
                    body = (
                        b""
                        if method == "HEAD"
                        else self._read_body(
                            response,
                            max_bytes=cfg.external_fetch_max_response_bytes,
                            deadline=deadline,
                        )
                    )
                    return (
                        response.status_code,
                        self._response_headers(response.headers),
                        body,
                    )

    async def _fulfill_route_async(self, route: Any, request: Any) -> None:
        cfg = fast_domain_config.assets
        deadline = ExternalFetchDeadline(cfg.external_fetch_deadline_seconds)
        try:
            async with asyncio.timeout_at(deadline.expires_at):
                await self._fulfill_route_async_with_deadline(
                    route,
                    request,
                    deadline=deadline,
                )
        except TimeoutError as exc:
            raise httpx.TimeoutException(
                f"screenshot route exceeded its {deadline.timeout_seconds:g} second deadline"
            ) from exc

    async def _fulfill_route_async_with_deadline(
        self,
        route: Any,
        request: Any,
        *,
        deadline: ExternalFetchDeadline,
    ) -> None:
        method = str(request.method).upper()
        if method not in _SCREENSHOT_ROUTE_METHODS:
            await route.abort()
            return
        cfg = fast_domain_config.assets
        deadline.check()
        current_url = self._validate_url(request.url)
        visited_urls = {str(httpx.URL(current_url))}
        redirect_count = 0
        async with build_guarded_async_httpx_client(
            profile=EGRESS_PROFILE_ASSETS,
            timeout=deadline.httpx_timeout(cfg.screenshot_timeout_seconds),
            follow_redirects=False,
            allow_private_networks=cfg.external_fetch_allow_private_networks,
        ) as client:
            while True:
                deadline.check()
                async with client.stream(
                    method,
                    current_url,
                    headers=self._request_headers(request.headers),
                ) as response:
                    deadline.check()
                    if response.status_code in _SCREENSHOT_REDIRECT_STATUSES:
                        current_url = self._next_redirect_url(
                            current_url,
                            response.headers.get("location"),
                            visited_urls=visited_urls,
                            redirect_count=redirect_count,
                            max_redirects=cfg.external_fetch_max_redirects,
                        )
                        redirect_count += 1
                        continue
                    body = (
                        b""
                        if method == "HEAD"
                        else await self._read_body_async(
                            response,
                            max_bytes=cfg.external_fetch_max_response_bytes,
                            deadline=deadline,
                        )
                    )
                    await route.fulfill(
                        status=response.status_code,
                        headers=self._response_headers(response.headers),
                        body=body,
                    )
                    return

    @staticmethod
    def _next_redirect_url(
        base_url: str,
        location: str | None,
        *,
        visited_urls: set[str],
        redirect_count: int,
        max_redirects: int,
    ) -> str:
        if not location:
            raise ValueError("screenshot route redirect has no Location header")
        if redirect_count >= max_redirects:
            raise ValueError("screenshot route exceeded max redirects")
        target_url = validate_external_redirect_url(
            base_url=base_url,
            location=location,
            allowed_hosts=fast_domain_config.assets.external_fetch_allowed_hosts,
            allow_private_networks=fast_domain_config.assets.external_fetch_allow_private_networks,
        )
        normalized_target = str(httpx.URL(target_url))
        if normalized_target in visited_urls:
            raise ValueError("screenshot route redirect loop detected")
        visited_urls.add(normalized_target)
        return target_url

    @staticmethod
    def _request_headers(headers: Mapping[str, str]) -> dict[str, str]:
        return {key: value for key, value in headers.items() if key.lower() in _SCREENSHOT_REQUEST_HEADER_ALLOWLIST}

    @staticmethod
    def _response_headers(headers: Mapping[str, str]) -> dict[str, str]:
        return {key: str(value) for key, value in headers.items() if key.lower() not in _SCREENSHOT_RESPONSE_HEADER_BLOCKLIST}

    @staticmethod
    def _read_body(
        response: httpx.Response,
        *,
        max_bytes: int,
        deadline: ExternalFetchDeadline | None = None,
    ) -> bytes:
        chunks: list[bytes] = []
        total_size = 0
        for chunk in response.iter_bytes(chunk_size=None):
            if deadline is not None:
                deadline.check()
            total_size += len(chunk)
            if total_size > max_bytes:
                raise ValueError("screenshot route response exceeds max size")
            chunks.append(chunk)
        if deadline is not None:
            deadline.check()
        return b"".join(chunks)

    @staticmethod
    async def _read_body_async(
        response: httpx.Response,
        *,
        max_bytes: int,
        deadline: ExternalFetchDeadline | None = None,
    ) -> bytes:
        chunks: list[bytes] = []
        total_size = 0
        async for chunk in response.aiter_bytes():
            if deadline is not None:
                deadline.check()
            total_size += len(chunk)
            if total_size > max_bytes:
                raise ValueError("screenshot route response exceeds max size")
            chunks.append(chunk)
        if deadline is not None:
            deadline.check()
        return b"".join(chunks)

    def _validate_url(self, url: str) -> str:
        return validate_external_fetch_url(url, allowed_hosts=fast_domain_config.assets.external_fetch_allowed_hosts, allow_private_networks=fast_domain_config.assets.external_fetch_allow_private_networks)

    def _should_allow_request(self, url: str, resource_type: str) -> bool:
        if resource_type in set(fast_domain_config.assets.screenshot_blocked_resource_types):
            return False
        try:
            self._validate_url(url)
        except ValueError:
            return False
        return True
