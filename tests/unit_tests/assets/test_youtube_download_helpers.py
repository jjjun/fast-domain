from fast_domain.assets.services.youtube_download_client import YoutubeDlpDownloadClient
from fast_domain.assets.services.youtube_download_errors import sanitize_download_error


def test_youtube_dlp_command_terminates_options_and_applies_max_filesize(monkeypatch):
    from fast_domain.config import config

    monkeypatch.setattr(config.assets, "youtube_download_ytdlp_binary", "yt-dlp")
    monkeypatch.setattr(config.assets, "youtube_download_max_file_size_bytes", 1234)

    command = YoutubeDlpDownloadClient._build_ytdlp_command(
        "https://www.youtube.com/watch?v=abc123xyz00",
        format_selector="best",
        output_template="download.%(ext)s",
        extra_args=["--merge-output-format", "mp4"],
    )

    assert "--max-filesize" in command
    assert command[command.index("--max-filesize") + 1] == "1234"
    assert command[-2:] == ["--", "https://www.youtube.com/watch?v=abc123xyz00"]

def test_sanitize_download_error_removes_control_characters_and_truncates():
    message = "first line\r\nsecond\tline\x00" + ("x" * 3000)

    sanitized = sanitize_download_error(message, max_length=32)

    assert sanitized == "first line second line" + ("x" * 10)
    assert "\n" not in sanitized
    assert "\x00" not in sanitized
