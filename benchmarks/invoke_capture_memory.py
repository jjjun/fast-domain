"""Compare unbounded and bounded invoke output capture memory."""

import gc
import io
import tracemalloc
from collections.abc import Callable
from typing import Any

from fast_domain.invoke.io_capture import BoundedCaptureWriter

CAPTURE_LIMIT = 65536
CHUNK_SIZE = 65536
SIZES_MB = (1, 10, 100)
# One line of plain task output: 64 characters including the line break. No
# redaction rule matches it. BoundedCaptureWriter.getvalue() cuts the retained head
# and tail at line breaks, so the payload needs line breaks to show how much the
# writer retains.
PAYLOAD_LINE = "invoke capture memory benchmark: one line of plain task output.\n"


def measure(factory: Callable[[], Any], size_mb: int) -> tuple[int, float]:
    writer = factory()
    chunk = (PAYLOAD_LINE * (CHUNK_SIZE // len(PAYLOAD_LINE) + 1))[:CHUNK_SIZE]
    writes = size_mb * 1024 * 1024 // CHUNK_SIZE

    gc.collect()
    tracemalloc.start()
    for _ in range(writes):
        writer.write(chunk)
    retained_chars = len(writer.getvalue())
    _, peak_bytes = tracemalloc.get_traced_memory()
    tracemalloc.stop()
    return retained_chars, peak_bytes / 1024 / 1024


def main() -> None:
    print("input_mb,unbounded_chars,unbounded_peak_mb,bounded_chars,bounded_peak_mb")
    for size_mb in SIZES_MB:
        unbounded_chars, unbounded_peak_mb = measure(io.StringIO, size_mb)
        bounded_chars, bounded_peak_mb = measure(
            lambda: BoundedCaptureWriter(CAPTURE_LIMIT),
            size_mb,
        )
        print(
            f"{size_mb},{unbounded_chars},{unbounded_peak_mb:.2f},"
            f"{bounded_chars},{bounded_peak_mb:.2f}"
        )


if __name__ == "__main__":
    main()
