"""invoke タスク単位の TaskLog 保存制御とAPI公開制御テスト

このモジュールは fast_domain.invoke.task デコレータが
should_track と api_enabled 属性を正しく設定する動作を確認します。
"""

import pytest

from fast_domain.invoke import task


class TestTaskDecorator:
    """fast_domain.invoke.task デコレータのテスト"""

    def test_task_with_track_false_sets_should_track_false(self):
        """@task(track=False) は should_track=False を設定"""

        @task(track=False)
        def untracked(c):
            pass

        assert hasattr(untracked, 'should_track')
        assert untracked.should_track is False

    def test_task_with_track_true_sets_should_track_true(self):
        """@task(track=True) は should_track=True を設定"""

        @task(track=True)
        def tracked(c):
            pass

        assert hasattr(tracked, 'should_track')
        assert tracked.should_track is True

    def test_task_default_sets_should_track_false(self):
        """@task（パラメータなし）は should_track=False を設定（デフォルト）"""

        @task
        def default_task(c):
            pass

        assert hasattr(default_task, 'should_track')
        assert default_task.should_track is False

    def test_task_with_invoke_parameters(self):
        """invoke標準パラメータと track パラメータの併用"""

        @task(track=True, help="Custom help text")
        def custom_task(c):
            pass

        assert custom_task.should_track is True
        assert custom_task.help == "Custom help text"

    def test_task_with_name_parameter(self):
        """name パラメータとの併用"""

        @task(track=False, name="my-custom-name")
        def custom_named(c):
            pass

        assert custom_named.should_track is False
        assert custom_named.name == "my-custom-name"

    def test_task_callable_object_is_task_instance(self):
        """デコレータされたオブジェクトが invoke.Task インスタンス"""
        from invoke import Task

        @task
        def my_task(c):
            pass

        assert isinstance(my_task, Task)

    def test_task_preserves_function_docstring(self):
        """タスクの docstring が help に設定される"""

        @task(track=True, help="This is a documented task")
        def documented_task(c):
            """This is a documented task"""
            pass

        assert documented_task.help == "This is a documented task"

    # ==========================================
    # API Enabled パラメータのテスト
    # ==========================================

    def test_task_with_api_enabled_true(self):
        """@task(api_enabled=True) は api_enabled=True を設定"""

        @task(api_enabled=True)
        def api_task(c):
            pass

        assert hasattr(api_task, 'api_enabled')
        assert api_task.api_enabled is True

    def test_task_with_api_enabled_false(self):
        """@task(api_enabled=False) は api_enabled=False を設定"""

        @task(api_enabled=False)
        def non_api_task(c):
            pass

        assert hasattr(non_api_task, 'api_enabled')
        assert non_api_task.api_enabled is False

    def test_task_default_sets_api_enabled_false(self):
        """@task（パラメータなし）は api_enabled=False を設定（デフォルト）"""

        @task
        def default_task(c):
            pass

        assert hasattr(default_task, 'api_enabled')
        assert default_task.api_enabled is False

    def test_task_with_track_and_api_enabled(self):
        """@task(track=True, api_enabled=True) は両属性を設定"""

        @task(track=True, api_enabled=True)
        def fully_enabled_task(c):
            pass

        assert fully_enabled_task.should_track is True
        assert fully_enabled_task.api_enabled is True

    def test_task_with_track_true_api_enabled_false(self):
        """@task(track=True, api_enabled=False) は tracking のみ有効"""

        @task(track=True, api_enabled=False)
        def tracked_not_api_task(c):
            pass

        assert tracked_not_api_task.should_track is True
        assert tracked_not_api_task.api_enabled is False

    def test_task_with_all_parameters(self):
        """track, api_enabled, name, help パラメータを併用"""

        @task(
            track=True,
            api_enabled=True,
            name="backup-db",
            help="Backup database"
        )
        def comprehensive_task(c):
            pass

        assert comprehensive_task.should_track is True
        assert comprehensive_task.api_enabled is True
        assert comprehensive_task.name == "backup-db"
        assert comprehensive_task.help == "Backup database"

    def test_task_with_arq_cron_metadata(self):
        @task(arq_cron={"hour": 3, "minute": 0})
        def cron_task(c):
            pass

        assert cron_task.arq_cron == {"hour": 3, "minute": 0}

    def test_task_with_arq_cron_parameters_metadata(self):
        raw_parameters = {"retention_days": 30}

        @task(arq_cron={"hour": 3, "minute": 0, "parameters": raw_parameters})
        def cron_task(c, retention_days=7):
            pass

        assert cron_task.arq_cron == {
            "hour": 3,
            "minute": 0,
            "parameters": {"retention_days": 30},
        }
        assert cron_task.arq_cron["parameters"] is not raw_parameters

    def test_task_without_arq_cron_sets_none(self):
        @task
        def regular_task(c):
            pass

        assert regular_task.arq_cron is None

    def test_task_with_invalid_arq_cron_type_raises(self):
        with pytest.raises(TypeError, match="arq_cron must be a dict"):
            @task(arq_cron="invalid")
            def invalid_task(c):
                pass

    def test_task_with_invalid_arq_cron_key_raises(self):
        with pytest.raises(TypeError, match="unsupported keys"):
            @task(arq_cron={"day": 1})
            def invalid_task(c):
                pass

    def test_task_with_invalid_arq_cron_parameters_type_raises(self):
        with pytest.raises(TypeError, match="arq_cron parameters must be a dict"):
            @task(arq_cron={"minute": 0, "parameters": ["retention_days"]})
            def invalid_task(c):
                pass

    def test_task_with_null_arq_cron_parameters_raises(self):
        with pytest.raises(TypeError, match="arq_cron parameters must be a dict"):
            @task(arq_cron={"minute": 0, "parameters": None})
            def invalid_task(c):
                pass

    def test_task_with_arq_random_metadata(self):
        @task(arq_random={"runs": 5, "window": "1d"})
        def random_task(c):
            pass

        assert random_task.arq_random == {"runs": 5, "window": "1d"}

    def test_task_with_arq_random_parameters_metadata(self):
        raw_parameters = {"mode": "full"}

        @task(arq_random={"runs": 5, "window": "1d", "parameters": raw_parameters})
        def random_task(c, mode="incremental"):
            pass

        assert random_task.arq_random == {
            "runs": 5,
            "window": "1d",
            "parameters": {"mode": "full"},
        }
        assert random_task.arq_random["parameters"] is not raw_parameters

    def test_task_without_arq_random_sets_none(self):
        @task
        def regular_task(c):
            pass

        assert regular_task.arq_random is None

    def test_task_with_arq_cron_and_arq_random_raises(self):
        with pytest.raises(TypeError, match="mutually exclusive"):
            @task(arq_cron={"minute": 0}, arq_random={"runs": 1, "window": "1d"})
            def invalid_task(c):
                pass

    def test_task_with_invalid_arq_random_type_raises(self):
        with pytest.raises(TypeError, match="arq_random must be a dict"):
            @task(arq_random="invalid")
            def invalid_task(c):
                pass

    def test_task_with_invalid_arq_random_key_raises(self):
        with pytest.raises(TypeError, match="unsupported keys: min_gap"):
            @task(arq_random={"runs": 5, "window": "1d", "min_gap": "30m"})
            def invalid_task(c):
                pass

    def test_task_with_invalid_arq_random_parameters_type_raises(self):
        with pytest.raises(TypeError, match="arq_random parameters must be a dict"):
            @task(arq_random={"runs": 5, "window": "1d", "parameters": ["mode"]})
            def invalid_task(c):
                pass

    def test_task_with_null_arq_random_parameters_raises(self):
        with pytest.raises(TypeError, match="arq_random parameters must be a dict"):
            @task(arq_random={"runs": 5, "window": "1d", "parameters": None})
            def invalid_task(c):
                pass

    def test_task_with_non_positive_arq_random_runs_raises(self):
        with pytest.raises(TypeError, match="runs must be a positive int"):
            @task(arq_random={"runs": 0, "window": "1d"})
            def invalid_task(c):
                pass

    def test_task_with_invalid_arq_random_window_raises(self):
        with pytest.raises(TypeError, match="window is invalid"):
            @task(arq_random={"runs": 5, "window": "daily"})
            def invalid_task(c):
                pass

    def test_task_with_arq_job_metadata(self):
        @task(api_enabled=True, arq_job={"timeout": 900, "max_tries": 1})
        def api_task(c):
            pass

        assert api_task.arq_job == {"timeout": 900, "max_tries": 1}

    def test_task_without_arq_job_sets_none(self):
        @task
        def regular_task(c):
            pass

        assert regular_task.arq_job is None

    def test_task_with_invalid_arq_job_type_raises(self):
        with pytest.raises(TypeError, match="arq_job must be a dict"):
            @task(arq_job="invalid")
            def invalid_task(c):
                pass

    def test_task_with_invalid_arq_job_key_raises(self):
        with pytest.raises(TypeError, match="unsupported keys: queue"):
            @task(api_enabled=True, arq_job={"queue": "slow"})
            def invalid_task(c):
                pass

    def test_task_with_expected_outcome_metadata(self):
        raw_expected_outcome = {"max_duration_sec": 30}

        @task(expected_outcome=raw_expected_outcome)
        def health_checked(c):
            pass

        assert health_checked.expected_outcome == {"max_duration_sec": 30}
        assert health_checked.expected_outcome is not raw_expected_outcome

    def test_task_with_resource_metadata(self):
        @task(resource=["browser-profile", "remote-runtime", "browser-profile"])
        def browser_task(c):
            pass

        assert browser_task.resource_keys == ("browser-profile", "remote-runtime")

    def test_task_with_remote_fail_closed_resource_policy(self):
        @task(
            resource="remote-browser",
            resource_policy="remote_fail_closed",
            remote_resource_acknowledged_completion=True,
        )
        def browser_task(c):
            pass

        assert browser_task.resource_policy == "remote_fail_closed"
        assert browser_task.remote_resource_acknowledged_completion is True

    @pytest.mark.parametrize("resource_policy", ["unknown", "local"])
    def test_task_with_invalid_resource_policy_raises(self, resource_policy):
        with pytest.raises(TypeError, match="resource_policy"):
            @task(resource="remote-browser", resource_policy=resource_policy)
            def invalid_task(c):
                pass

    def test_remote_fail_closed_policy_requires_resource(self):
        with pytest.raises(TypeError, match="requires at least one resource key"):
            @task(resource_policy="remote_fail_closed")
            def invalid_task(c):
                pass

    @pytest.mark.parametrize("acknowledged", [1, "true", object()])
    def test_remote_acknowledged_completion_requires_bool(self, acknowledged):
        with pytest.raises(TypeError, match="must be a bool"):
            @task(
                resource="remote-browser",
                resource_policy="remote_fail_closed",
                remote_resource_acknowledged_completion=acknowledged,
            )
            def invalid_task(c):
                pass

    @pytest.mark.parametrize("resource", ["", [], ["valid", ""]])
    def test_task_with_invalid_resource_raises(self, resource):
        with pytest.raises(TypeError, match="resource"):
            @task(resource=resource)
            def invalid_task(c):
                pass

    def test_task_without_expected_outcome_sets_none(self):
        @task
        def regular_task(c):
            pass

        assert regular_task.expected_outcome is None

    def test_task_with_invalid_expected_outcome_type_raises(self):
        with pytest.raises(TypeError, match="expected_outcome must be a dict"):
            @task(expected_outcome="invalid")
            def invalid_task(c):
                pass
