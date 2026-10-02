from pathlib import Path


def stub_locked_unlink(
    monkeypatch,
    target_path: Path,
    *,
    failures: int | None,
    message: str,
) -> list[Path]:
    original_unlink = Path.unlink
    attempts: list[Path] = []

    def flaky_unlink(self, *args, **kwargs):
        if self == target_path and (failures is None or len(attempts) < failures):
            attempts.append(self)
            raise PermissionError(message)
        return original_unlink(self, *args, **kwargs)

    monkeypatch.setattr(Path, "unlink", flaky_unlink)
    return attempts
