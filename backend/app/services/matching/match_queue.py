import asyncio
import json
import logging
import uuid
from typing import Any, Dict, Optional

import redis.asyncio as aioredis

from app.core.config import settings
from app.core.database import AsyncSessionLocal
from app.services.matching.match_service import job_match_service

logger = logging.getLogger("match_queue")

MATCH_QUEUE_KEY = "match:batch:queue"
MATCH_TASK_KEY_PREFIX = "match:task:"
TASK_TTL_SECONDS = 86400

# Fallback in-memory task registry when Redis is unreachable (e.g. unit tests)
_local_tasks: Dict[str, Dict[str, Any]] = {}
_background_tasks: set[asyncio.Task[Any]] = set()


def _task_key(task_id: str) -> str:
    return f"{MATCH_TASK_KEY_PREFIX}{task_id}"


def _build_redis_client() -> aioredis.Redis:
    return aioredis.from_url(
        settings.REDIS_URL,
        decode_responses=True,
        socket_connect_timeout=1.0,
        socket_timeout=1.0,
    )


async def _run_local_task(
    task_id: str,
    candidate_id: uuid.UUID,
    user_id: uuid.UUID,
    session_factory: Any,
) -> None:
    _local_tasks[task_id]["status"] = "processing"
    try:
        async with session_factory() as session:
            total = await job_match_service.batch_calculate_all(
                session, candidate_id=candidate_id, user_id=user_id
            )
        _local_tasks[task_id]["status"] = "completed"
        _local_tasks[task_id]["total_jobs"] = total
    except Exception as exc:
        logger.error("Local batch match task %s failed: %s", task_id, exc, exc_info=True)
        _local_tasks[task_id]["status"] = "failed"
        _local_tasks[task_id]["error"] = str(exc)


async def enqueue_batch_match(
    candidate_id: uuid.UUID,
    user_id: uuid.UUID,
    session_factory: Any = None,
) -> str:
    """Enqueue a batch match job to Redis (with in-process asyncio fallback when Redis is unavailable)."""
    task_id = str(uuid.uuid4())
    payload = {
        "task_id": task_id,
        "candidate_id": str(candidate_id),
        "user_id": str(user_id),
    }

    try:
        client = _build_redis_client()
        try:
            key = _task_key(task_id)
            await client.hset(
                key,
                mapping={
                    "task_id": task_id,
                    "status": "queued",
                    "candidate_id": str(candidate_id),
                    "user_id": str(user_id),
                    "total_jobs": "0",
                    "error": "",
                },
            )
            await client.expire(key, TASK_TTL_SECONDS)
            await client.rpush(MATCH_QUEUE_KEY, json.dumps(payload))
            return task_id
        finally:
            await client.aclose()
    except Exception as exc:
        logger.warning(
            "Redis unavailable for batch match queue (%s); falling back to local async task.",
            exc,
        )

    _local_tasks[task_id] = {
        "task_id": task_id,
        "status": "queued",
        "candidate_id": str(candidate_id),
        "user_id": str(user_id),
        "total_jobs": 0,
        "error": None,
    }
    factory = session_factory or AsyncSessionLocal
    task = asyncio.create_task(_run_local_task(task_id, candidate_id, user_id, factory))
    _background_tasks.add(task)
    task.add_done_callback(_background_tasks.discard)
    return task_id


async def get_batch_task_status(task_id: str) -> Optional[Dict[str, Any]]:
    """Fetch batch match task status from Redis or local fallback registry."""
    try:
        client = _build_redis_client()
        try:
            data = await client.hgetall(_task_key(task_id))
            if data:
                return {
                    "task_id": data.get("task_id", task_id),
                    "status": data.get("status", "queued"),
                    "candidate_id": data.get("candidate_id"),
                    "user_id": data.get("user_id"),
                    "total_jobs": int(data.get("total_jobs") or 0),
                    "error": data.get("error") or None,
                }
        finally:
            await client.aclose()
    except Exception:
        pass

    return _local_tasks.get(task_id)


async def process_batch_match_payload(payload_json: str, redis_client: Optional[aioredis.Redis] = None) -> None:
    """Process one dequeued batch match task in the background worker."""
    payload = json.loads(payload_json)
    task_id = payload["task_id"]
    candidate_id = uuid.UUID(payload["candidate_id"])
    user_id = uuid.UUID(payload["user_id"])
    key = _task_key(task_id)

    if redis_client is not None:
        await redis_client.hset(key, "status", "processing")

    try:
        async with AsyncSessionLocal() as session:
            total = await job_match_service.batch_calculate_all(
                session, candidate_id=candidate_id, user_id=user_id
            )
        if redis_client is not None:
            await redis_client.hset(
                key,
                mapping={"status": "completed", "total_jobs": str(total), "error": ""},
            )
            await redis_client.expire(key, TASK_TTL_SECONDS)
        logger.info("Completed batch match task %s: processed %d jobs.", task_id, total)
    except Exception as exc:
        logger.error("Worker batch match task %s failed: %s", task_id, exc, exc_info=True)
        if redis_client is not None:
            await redis_client.hset(
                key,
                mapping={"status": "failed", "error": str(exc)},
            )
            await redis_client.expire(key, TASK_TTL_SECONDS)
