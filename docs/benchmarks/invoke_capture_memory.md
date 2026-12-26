# Invoke capture memory benchmark

Run from the repository root:

```bash
uv run python benchmarks/invoke_capture_memory.py
```

The benchmark writes reusable 64 KiB chunks and measures Python allocations
with `tracemalloc`. Each chunk holds 1,024 copies of one 64-character line of
plain text that no redaction rule matches. The unbounded baseline uses the
previous `io.StringIO` capture. The bounded result uses `BoundedCaptureWriter`
with the default 65,536 character cap.

Results recorded on 2026-12-26, measuring `BoundedCaptureWriter` at commit
`9bf7092c` with Python 3.12.8 on Windows:

| Input | Unbounded retained | Unbounded peak | Bounded retained | Bounded peak |
| ---: | ---: | ---: | ---: | ---: |
| 1 MiB | 1,048,576 chars | 2.50 MiB | 65,435 chars | 0.56 MiB |
| 10 MiB | 10,485,760 chars | 25.00 MiB | 65,435 chars | 0.56 MiB |
| 100 MiB | 104,857,600 chars | 250.00 MiB | 65,435 chars | 0.56 MiB |

`BoundedCaptureWriter.getvalue()` cuts the retained head and tail at line
breaks, so the bounded writer returns 65,435 characters here, 101 fewer than
the cap: 511 whole lines before the truncation marker, the 27-character marker,
and 511 whole lines after it.

The measured bounded peak stays constant as input grows, while the previous
capture grows linearly with total output.
