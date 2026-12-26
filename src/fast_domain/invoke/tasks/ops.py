"""Operator workflow tasks for fast-domain."""

from __future__ import annotations

import os

from fast_domain.invoke import task

# The package root re-exports this task so it appears as a root-level invoke
# command. Skip collecting this module directly to avoid a duplicate ops.* name.
__fast_domain_skip_task_collection__ = True


def _prepend_root_path_to_pythonpath(root_path: object) -> None:
    root = str(root_path)
    current = os.environ.get("PYTHONPATH", "")
    parts = current.split(os.pathsep) if current else []
    if root not in parts:
        os.environ["PYTHONPATH"] = os.pathsep.join([root, *parts])


@task(name="server")
def server(c):
    """Launch the fast-domain app with uvicorn."""
    from fast_domain.config import config
    from fast_domain.run import main

    _prepend_root_path_to_pythonpath(config.root_path)
    main()
