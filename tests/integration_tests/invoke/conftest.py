import asyncio

import pytest

from fast_domain.invoke.service import execute_task_object


def _execute_inline(
    task_obj,
    *,
    task_name,
    kwargs,
    require_api_enabled,
    tracking_mode,
    task_log_id=None,
    task_log_option_json=None,
):
    return execute_task_object(
        task_obj,
        task_name=task_name,
        kwargs=kwargs,
        require_api_enabled=require_api_enabled,
        tracking_mode=tracking_mode,
        task_log_id=task_log_id,
        task_log_option_json=task_log_option_json,
    )


@pytest.fixture
def run_inline():
    async def execute_inline(*args, **kwargs):
        return _execute_inline(*args, **kwargs)

    return execute_inline


@pytest.fixture
def threaded_run_inline():
    async def execute_inline(
        task_obj,
        *,
        task_name,
        kwargs,
        require_api_enabled,
        tracking_mode,
        task_log_id,
    ):
        return await asyncio.to_thread(
            _execute_inline,
            task_obj,
            task_name=task_name,
            kwargs=kwargs,
            require_api_enabled=require_api_enabled,
            tracking_mode=tracking_mode,
        )

    return execute_inline
