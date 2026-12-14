"""Redis-backed daily batch queue: run state survives restarts via TTL hashes."""

import json

import pytest

from app.services import daily_batch_queue as queue


class FakeRedis:
    """Minimal async Redis stand-in for hash + list + TTL calls."""

    def __init__(self):
        self.hashes: dict[str, dict[str, str]] = {}
        self.lists: list[tuple[str, str]] = []
        self.expires: dict[str, int] = {}
        self.closed = False

    async def hset(self, key, mapping=None, **kwargs):
        data = dict(mapping or {})
        data.update(kwargs)
        self.hashes.setdefault(key, {}).update(
            {k: "" if v is None else str(v) for k, v in data.items()}
        )
        return len(data)

    async def hgetall(self, key):
        return dict(self.hashes.get(key, {}))

    async def expire(self, key, ttl):
        self.expires[key] = int(ttl)
        return True

    async def rpush(self, key, value):
        self.lists.append((key, value))
        return len(self.lists)

    async def aclose(self):
        self.closed = True


class FakeSummary:
    def model_dump(self, mode="json"):
        return {"status": "COMPLETED", "new_jobs_created": 7}


@pytest.mark.asyncio
async def test_enqueue_writes_run_hash_queue_and_ttl():
    redis = FakeRedis()

    enqueued = await queue.enqueue_daily_batch(
        "run-1", limit_per_source=15, scan_mode="quick", redis_client=redis
    )

    assert enqueued is True
    key = queue._run_key("run-1")
    assert redis.hashes[key]["status"] == "QUEUED"
    assert redis.hashes[key]["scan_mode"] == "quick"
    assert redis.expires[key] == queue.DAILY_BATCH_RUN_TTL_SECONDS
    assert redis.lists == [
        (
            queue.DAILY_BATCH_QUEUE_KEY,
            json.dumps({"run_id": "run-1", "limit_per_source": 15, "scan_mode": "quick"}),
        )
    ]


@pytest.mark.asyncio
async def test_get_run_returns_none_and_falls_back_to_local_registry():
    redis = FakeRedis()
    assert await queue.get_daily_batch_run("missing", redis_client=redis) is None

    record = queue.build_run_record("local-1", None)
    queue.register_local_run(record)

    fetched = await queue.get_daily_batch_run("local-1", redis_client=redis)
    assert fetched is not None
    assert fetched["run_id"] == "local-1"
    assert fetched["status"] == "QUEUED"


@pytest.mark.asyncio
async def test_process_payload_persists_completed_summary(monkeypatch):
    from app.services.daily_runner import daily_batch_runner

    async def fake_run(**kwargs):
        assert kwargs["session"] is None
        assert kwargs["limit_per_source"] == 12
        return FakeSummary()

    monkeypatch.setattr(daily_batch_runner, "run_daily_batch", fake_run)
    redis = FakeRedis()
    key = queue._run_key("run-2")

    await queue.process_daily_batch_payload(
        json.dumps({"run_id": "run-2", "limit_per_source": 12, "scan_mode": None}),
        redis_client=redis,
    )

    assert redis.hashes[key]["status"] == "COMPLETED"
    assert json.loads(redis.hashes[key]["summary"])["new_jobs_created"] == 7
    assert redis.hashes[key]["finished_at"]
    assert redis.expires[key] == queue.DAILY_BATCH_RUN_TTL_SECONDS


@pytest.mark.asyncio
async def test_process_payload_persists_failure(monkeypatch):
    from app.services.daily_runner import daily_batch_runner

    async def boom(**kwargs):
        raise RuntimeError("collector crashed")

    monkeypatch.setattr(daily_batch_runner, "run_daily_batch", boom)
    redis = FakeRedis()
    key = queue._run_key("run-3")

    await queue.process_daily_batch_payload(
        json.dumps({"run_id": "run-3", "limit_per_source": 5, "scan_mode": "full"}),
        redis_client=redis,
    )

    assert redis.hashes[key]["status"] == "FAILED"
    assert "collector crashed" in redis.hashes[key]["error"]


def test_local_registry_is_bounded():
    queue._LOCAL_RUNS.clear()
    for i in range(queue._LOCAL_RUN_LIMIT + 10):
        queue.register_local_run(queue.build_run_record(f"run-{i}", None))

    assert len(queue._LOCAL_RUNS) == queue._LOCAL_RUN_LIMIT
    assert "run-0" not in queue._LOCAL_RUNS
    assert f"run-{queue._LOCAL_RUN_LIMIT + 9}" in queue._LOCAL_RUNS
