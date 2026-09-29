"""Invoke Executor with task tracking to database."""

import asyncio
import inspect
from typing import Any, Dict, Tuple, Union

from invoke import Executor, Task
from invoke.parser import ParserContext
from invoke.runners import Result
from invoke.util import debug

from fast_domain.invoke.manager import TaskLogManager
from fast_domain.invoke.tracking import execute_with_task_log


class TrackedExecutor(Executor):
    """Invoke executor that records tracked task execution in TaskLog."""

    def __init__(self, collection, config=None, core=None):
        super().__init__(collection, config, core)

        fd_config = getattr(collection, "_fast_domain_config", None)
        task_config = fd_config.tasks if fd_config else None

        if task_config is None:
            from fast_domain.invoke.config import TaskConfig

            task_config = TaskConfig()

        settings = {
            "enable_tracking": task_config.enable_tracking,
            "enable_message_logging": task_config.enable_message_logging,
            "max_stored_message_chars": task_config.max_stored_message_chars,
            "check_duplicate": task_config.check_duplicate,
            "block_without_psutil": task_config.block_without_psutil,
        }
        self.task_log_manager = TaskLogManager(settings)
        self.enable_message_logging = settings["enable_message_logging"]

    def execute(
        self,
        *tasks: Union[str, Tuple[str, Dict[str, Any]], ParserContext],
    ) -> Dict[Task, Result]:
        """Execute invoke tasks with per-task TaskLog tracking."""
        logging_capture = None
        errorlog_config = getattr(
            getattr(self.collection, "_fast_domain_config", None), "errorlog", None
        )
        if errorlog_config is None:
            from fast_domain.config import config as fast_domain_config

            errorlog_config = fast_domain_config.errorlog

        try:
            if getattr(errorlog_config, "enable", False):
                from fast_domain.errorlog.capture import install_errorlog_logging

                logging_capture = install_errorlog_logging(errorlog_config)

            debug("Examining top level tasks {!r}".format([x for x in tasks]))
            calls = self.normalize(tasks)
            debug("Tasks (now Calls) with kwargs: {!r}".format(calls))

            direct = list(calls)
            expanded = self.expand_calls(calls)
            try:
                dedupe = self.config.tasks.dedupe
            except AttributeError:
                dedupe = True
            calls = self.dedupe(expanded) if dedupe else expanded

            results = {}
            for call in calls:
                autoprint = call in direct and call.autoprint
                debug("Executing {!r}".format(call))

                config = self.config
                collection_config = self.collection.configuration(call.called_as)
                config.load_collection(collection_config)
                config.load_shell_env()
                debug("Finished loading collection & shell env configs")

                context = call.make_context(config, core_parse_result=self.core)
                args = (context, *call.args)
                task_name = call.called_as or call.task.name
                resource_keys = tuple(getattr(call.task, "resource_keys", ()))
                resource_policy = getattr(call.task, "resource_policy", None)
                if resource_policy != "remote_fail_closed":
                    resource_policy = None
                remote_acknowledged_completion = getattr(
                    call.task, "remote_resource_acknowledged_completion", False
                )
                should_track = (
                    self.task_log_manager.enable_tracking
                    and bool(getattr(call.task, "should_track", False))
                ) or bool(resource_keys)

                def run_call():
                    if inspect.iscoroutinefunction(call.task.body):
                        result = asyncio.run(call.task.body(*args, **call.kwargs))
                    else:
                        result = call.task(*args, **call.kwargs)
                    if autoprint:
                        print(result)
                    return result

                outcome = execute_with_task_log(
                    task_name=task_name,
                    task_callable=run_call,
                    task_log_manager=self.task_log_manager,
                    should_track=should_track,
                    tee=self.enable_message_logging,
                    resource_keys=resource_keys,
                    resource_policy=resource_policy,
                    remote_acknowledged_completion=remote_acknowledged_completion,
                )
                if outcome.error is not None:
                    raise outcome.error.with_traceback(outcome.error_traceback)

                results[call.task] = outcome.result

            return results
        finally:
            if logging_capture is not None:
                logging_capture.stop()
