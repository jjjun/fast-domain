import pytest

from fast_domain.arq.worker_registry import WorkerRegistry


async def sample_job(ctx):
    return None


async def another_job(ctx):
    return None


def test_worker_registry_registers_jobs_and_cron():
    registry = WorkerRegistry()

    registry.job(sample_job, timeout=30, max_tries=2, scheduled_origin=True)
    registry.cron(another_job, hour=3, minute=30, timeout=60, max_tries=1)

    assert [job.name for job in registry.jobs] == ["sample_job"]
    assert [job.timeout for job in registry.jobs] == [30]
    assert [job.max_tries for job in registry.jobs] == [2]
    assert [job.scheduled_origin for job in registry.jobs] == [True]

    assert [job.name for job in registry.cron_jobs] == ["another_job"]
    assert [job.hour for job in registry.cron_jobs] == [3]
    assert [job.minute for job in registry.cron_jobs] == [30]


def test_worker_registry_uses_function_name_by_default():
    registry = WorkerRegistry()

    registry.job(sample_job)

    assert registry.jobs[0].name == "sample_job"


def test_worker_registry_fails_fast_on_duplicate_name():
    registry = WorkerRegistry()

    registry.job(sample_job, name="shared_name")

    with pytest.raises(ValueError, match="shared_name"):
        registry.cron(another_job, name="shared_name", minute=0)


def test_worker_registry_allows_same_function_name_for_job_and_cron():
    registry = WorkerRegistry()

    registry.job(sample_job)
    registry.cron(sample_job, minute=0)

    assert [job.name for job in registry.jobs] == ["sample_job"]
    assert [job.name for job in registry.cron_jobs] == ["sample_job"]
