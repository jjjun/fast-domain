"""Verify that a documented installation extra exposes its runtime modules."""

from __future__ import annotations

import sys

from fast_domain.optional_dependencies import require_extra


def main() -> None:
    extra = sys.argv[1]
    require_extra(extra)


if __name__ == "__main__":
    main()
