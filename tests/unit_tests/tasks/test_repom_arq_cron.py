from fast_domain.tasks.repom import backup, master_data_sync


def test_repom_tasks_expose_arq_cron_metadata():
    assert backup.should_track is True
    assert backup.api_enabled is True
    assert backup.arq_cron == {"hour": 12, "minute": 0, "timeout": 900}
    assert master_data_sync.should_track is True
    assert master_data_sync.api_enabled is True
    assert master_data_sync.arq_cron == {"hour": 12, "minute": 2}


def test_repom_tasks_are_discoverable_as_api_enabled_namespaced_tasks():
    from fast_domain.invoke.loader import list_tasks_from_packages

    tasks = dict(list_tasks_from_packages(["fast_domain.tasks"]))

    assert "repom.backup" in tasks
    assert tasks["repom.backup"].api_enabled is True
    assert "repom.master-data-sync" in tasks
    assert tasks["repom.master-data-sync"].api_enabled is True
