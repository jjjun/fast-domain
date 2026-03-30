from fast_domain.tasks.repom import backup, master_data_sync


def test_repom_tasks_expose_arq_cron_metadata():
    assert backup.should_track is True
    assert backup.arq_cron == {"hour": 12, "minute": 0}
    assert master_data_sync.should_track is True
    assert master_data_sync.arq_cron == {"hour": 12, "minute": 2}
