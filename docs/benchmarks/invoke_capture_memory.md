# Invoke capture memory benchmark

Run from the repository root:

```bash
uv run python benchmarks/invoke_capture_memory.py
```

The benchmark writes reusable 64 KiB chunks and measures Python allocations
with `tracemalloc`. The unbounded baseline uses the previous `io.StringIO`
capture. The bounded result uses `BoundedCaptureWriter` with the default 65,536
character cap.

Results recorded on 2026-07-25:

| Input | Unbounded retained | Unbounded peak | Bounded retained | Bounded peak |
| ---: | ---: | ---: | ---: | ---: |
| 1 MiB | 1,048,576 chars | 2.50 MiB | 65,536 chars | 0.19 MiB |
| 10 MiB | 10,485,760 chars | 25.00 MiB | 65,536 chars | 0.19 MiB |
| 100 MiB | 104,857,600 chars | 250.00 MiB | 65,536 chars | 0.19 MiB |

The measured bounded peak stays constant as input grows, while the previous
capture grows linearly with total output.
