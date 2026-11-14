"""The assets-side adapter around `fast_domain.ytdlp`."""

from __future__ import annotations

from dataclasses import fields
from unittest.mock import Mock, patch

import pytest

from fast_domain.assets.config import AssetConfig, build_ytdlp_settings
from fast_domain.assets.services import ytdlp_runtime
from fast_domain.assets.services.ytdlp_runtime import (
    build_ytdlp_client,
    ensure_po_token_provider_ready,
)
from fast_domain.config import config
from fast_domain.egress.config import EGRESS_PROFILE_ASSETS, EgressProfile
from fast_domain.egress.proxy import ProxyRequiredError
from fast_domain.info.models import RuntimeToolInfo
from fast_domain.ytdlp import ProxySpec, YtdlpSettings
from tests.support.ytdlp import FakePopen

POPEN = "fast_domain.ytdlp.client.subprocess.Popen"


def _youtube_download_keys() -> set[str]:
    return {
        field.name.removeprefix("youtube_download_")
        for field in fields(AssetConfig)
        if field.name.startswith("youtube_download_")
    }


def test_build_ytdlp_settings_maps_every_youtube_download_key():
    non_default = AssetConfig(
        youtube_download_ytdlp_binary="my-yt-dlp",
        youtube_download_js_runtime="node:/opt/node",
        youtube_download_po_token_provider_enabled=True,
        youtube_download_po_token_provider_base_url="http://pot.internal:9999",
        youtube_download_po_token_provider_version="9.9.9",
        youtube_download_player_client="tv,web_safari",
        youtube_download_ffmpeg_binary="my-ffmpeg",
        youtube_download_ffprobe_binary="my-ffprobe",
        youtube_download_timeout_seconds=123,
        youtube_download_max_file_size_bytes=456,
        youtube_download_max_duration_seconds=789,
        youtube_download_allow_live_streams=True,
        youtube_download_normal_format="normal-format",
        youtube_download_audio_format="audio-format",
        youtube_download_video_format="video-format",
        youtube_download_fallback_format="fallback-format",
        youtube_download_audio_ext="opus",
        youtube_download_container="mkv",
    )

    settings = build_ytdlp_settings(non_default)

    assert settings == YtdlpSettings(
        ytdlp_binary="my-yt-dlp",
        js_runtime="node:/opt/node",
        po_token_provider_enabled=True,
        po_token_provider_base_url="http://pot.internal:9999",
        po_token_provider_version="9.9.9",
        player_client="tv,web_safari",
        ffmpeg_binary="my-ffmpeg",
        ffprobe_binary="my-ffprobe",
        timeout_seconds=123,
        max_file_size_bytes=456,
        max_duration_seconds=789,
        allow_live_streams=True,
        normal_format="normal-format",
        audio_format="audio-format",
        video_format="video-format",
        fallback_format="fallback-format",
        audio_ext="opus",
        container="mkv",
    )


def test_every_youtube_download_key_has_a_settings_field():
    # `youtube_download_enabled` gates the feature and is not a yt-dlp input.
    assert _youtube_download_keys() - {"enabled"} == {
        field.name for field in fields(YtdlpSettings)
    }


def test_ytdlp_settings_defaults_match_the_asset_config_defaults():
    assert build_ytdlp_settings(AssetConfig()) == YtdlpSettings()


def test_ytdlp_settings_repr_hides_the_provider_base_url():
    settings = YtdlpSettings(po_token_provider_base_url="http://user:secret@pot:4416")

    assert "secret" not in repr(settings)


def test_build_ytdlp_settings_reads_the_live_config(monkeypatch):
    monkeypatch.setattr(config.assets, "youtube_download_audio_format", "live-audio")

    assert build_ytdlp_settings(config.assets).audio_format == "live-audio"


@pytest.fixture
def assets_profile(monkeypatch):
    def set_profile(profile: EgressProfile) -> None:
        monkeypatch.setitem(config.egress.profiles, EGRESS_PROFILE_ASSETS, profile)

    return set_profile


def _run_audio(client, tmp_path, **popen_kwargs):
    with patch(POPEN, **popen_kwargs):
        return client._run_audio("dQw4w9WgXcQ", temp_dir=tmp_path)


def test_build_ytdlp_client_without_a_proxy(assets_profile, tmp_path):
    assets_profile(EgressProfile())
    output = tmp_path / "audio.m4a"
    seen = {}

    def fake_popen(command, **kwargs):
        output.write_bytes(b"audio")
        seen["command"] = command
        seen["env"] = kwargs["env"]
        return FakePopen()

    _run_audio(build_ytdlp_client(), tmp_path, side_effect=fake_popen)

    assert "--proxy" not in seen["command"]
    assert "HTTP_PROXY" not in seen["env"]
    assert "HTTPS_PROXY" not in seen["env"]


def test_build_ytdlp_client_passes_the_assets_proxy_to_ytdlp_and_environment(
    assets_profile, tmp_path
):
    proxy_url = "http://127.0.0.1:8888"
    assets_profile(EgressProfile(proxy_url=proxy_url, proxy_required=True))
    output = tmp_path / "audio.m4a"

    def fake_popen(command, **kwargs):
        output.write_bytes(b"audio")
        assert command[command.index("--proxy") + 1] == proxy_url
        assert kwargs["env"]["HTTP_PROXY"] == proxy_url
        assert kwargs["env"]["HTTPS_PROXY"] == proxy_url
        assert kwargs["env"]["http_proxy"] == proxy_url
        assert kwargs["env"]["https_proxy"] == proxy_url
        return FakePopen()

    result = _run_audio(build_ytdlp_client(), tmp_path, side_effect=fake_popen)

    assert result == (output, "bestaudio/best")


def test_build_ytdlp_client_keeps_a_credentialed_proxy_out_of_argv(
    assets_profile, tmp_path
):
    assets_profile(
        EgressProfile(
            proxy_url="http://user:secret@127.0.0.1:8888", proxy_required=True
        )
    )
    output = tmp_path / "audio.m4a"

    def fake_popen(command, **kwargs):
        output.write_bytes(b"audio")
        assert "--proxy" not in command
        assert all("user" not in argument for argument in command)
        assert all("secret" not in argument for argument in command)
        assert kwargs["env"]["HTTPS_PROXY"] == "http://user:secret@127.0.0.1:8888"
        assert "NO_PROXY" not in kwargs["env"]
        assert "no_proxy" not in kwargs["env"]
        return FakePopen()

    result = _run_audio(build_ytdlp_client(), tmp_path, side_effect=fake_popen)

    assert result == (output, "bestaudio/best")


def test_build_ytdlp_client_resolves_the_proxy_spec(assets_profile):
    assets_profile(
        EgressProfile(
            proxy_url="http://user:secret@127.0.0.1:8888", proxy_required=True
        )
    )

    client = build_ytdlp_client()

    assert client._proxy == ProxySpec(
        server="http://127.0.0.1:8888", has_credentials=True
    )


def test_build_ytdlp_client_fails_closed_without_a_required_assets_proxy(
    assets_profile, monkeypatch
):
    assets_profile(EgressProfile(proxy_required=True))
    popen = Mock()
    monkeypatch.setattr(POPEN, popen)

    with pytest.raises(ProxyRequiredError):
        build_ytdlp_client()

    popen.assert_not_called()


def test_build_ytdlp_client_uses_the_current_config(
    monkeypatch, assets_profile, tmp_path
):
    assets_profile(EgressProfile())
    monkeypatch.setattr(config.assets, "youtube_download_ytdlp_binary", "yt-dlp-live")
    output = tmp_path / "audio.m4a"
    binaries = []

    def fake_popen(command, **kwargs):
        binaries.append(command[0])
        output.write_bytes(b"audio")
        return FakePopen()

    _run_audio(build_ytdlp_client(), tmp_path, side_effect=fake_popen)

    assert binaries == ["yt-dlp-live"]


def _tool(name: str, status: str) -> RuntimeToolInfo:
    return RuntimeToolInfo(
        name=name,
        configured_binary=name,
        resolved_path=None,
        available=status == "ok",
        status=status,
    )


def test_ensure_po_token_provider_ready_fails_closed_when_unavailable(monkeypatch):
    monkeypatch.setattr(
        ytdlp_runtime,
        "collect_po_token_provider_info",
        lambda: [
            _tool("bgutil-ytdlp-pot-provider", "unavailable"),
            _tool("bgutil-ytdlp-pot-provider-server", "ok"),
        ],
    )

    with pytest.raises(
        RuntimeError,
        match="PO Token support is enabled but unavailable: bgutil-ytdlp-pot-provider$",
    ):
        ensure_po_token_provider_ready()


def test_ensure_po_token_provider_ready_names_every_unavailable_tool(monkeypatch):
    monkeypatch.setattr(
        ytdlp_runtime,
        "collect_po_token_provider_info",
        lambda: [
            _tool("bgutil-ytdlp-pot-provider", "version_mismatch"),
            _tool("bgutil-ytdlp-pot-provider-server", "unavailable"),
        ],
    )

    with pytest.raises(RuntimeError) as error:
        ensure_po_token_provider_ready()

    assert str(error.value) == (
        "PO Token support is enabled but unavailable: "
        "bgutil-ytdlp-pot-provider, bgutil-ytdlp-pot-provider-server"
    )


def test_ensure_po_token_provider_ready_passes_when_the_provider_is_ok(monkeypatch):
    monkeypatch.setattr(
        ytdlp_runtime,
        "collect_po_token_provider_info",
        lambda: [
            _tool("bgutil-ytdlp-pot-provider", "ok"),
            _tool("bgutil-ytdlp-pot-provider-server", "ok"),
        ],
    )

    ensure_po_token_provider_ready()


def test_ytdlp_download_service_does_not_mark_a_proxy_failure_from_client_build(
    assets_profile, monkeypatch, tmp_path
):
    from fast_domain.assets.models.asset_item_youtube import YoutubeDownloadMode
    from fast_domain.assets.services.youtube_download_service import (
        YoutubeDownloadService,
    )

    assets_profile(EgressProfile(proxy_required=True))
    youtube = Mock(
        asset_item_id=1,
        download_requested=True,
        download_mode=YoutubeDownloadMode.NORMAL,
    )
    service = YoutubeDownloadService.__new__(YoutubeDownloadService)
    service.session = Mock()
    service.download_client = None
    service.upload_root = tmp_path
    service._progress_clock = lambda: 0.0
    monkeypatch.setattr(config.assets, "youtube_download_enabled", True)
    monkeypatch.setattr(service, "_load_download_candidate", lambda asset_id: youtube)
    monkeypatch.setattr(
        service, "_claim_for_processing", lambda model, *, force=False: True
    )
    popen = Mock()
    monkeypatch.setattr(POPEN, popen)

    with pytest.raises(ProxyRequiredError):
        service._download_model(youtube.asset_item_id)

    popen.assert_not_called()
