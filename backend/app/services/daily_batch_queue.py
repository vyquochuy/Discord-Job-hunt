"""Redis-backed queue and run registry for background Daily Batch scans.

Daily batch runs used to live in a per-process dict and an ``asyncio`` task inside
the web server, so a restart or a second worker lost them. This module stores run
state in Redis hashes with a TTL and lets the background worker consume the queue.

When Redis is unavailable (local dev / unit tests) the API falls back to an
in-process registry and a local task, preserving previous behaviour.
"""

import asyncio
import json
import logging
from datetime import datetime, timezone
from typing import Any, Dict, Optional

import redis.asyncio as aioredis

from app.core.config import settings

logger = logging.getLogger("daily_batch_queue")

DAILY_BATCH_QUEUE_KEY = "daily-batch:queue"
DAILY_BATCH_RUN_KEY_PREFIX = "daily-batch:run:"
DAILY_BATCH_RUN_TTL_SECONDS = 7 * 24 * 3600

# Bounded fallback registry so a long-lived dev process cannot grow forever.
_LOCAL_RUNS: Dict[str, Dict[str, Any]] = {}
_LOCAL_RUN_LIMIT = 50


def _run_key(run_id: str) -> str:
    return f"{DAILY_BATCH_RUN_KEY_PREFIX}{run_id}"


def _build_redis_client() -> aioredis.Redis:
    return aioredis.from_url(
        settings.REDIS_URL,
        decode_responses=True,
        socket_connect_timeout=1.0,
        socket_timeout=1.0,
    )


def _now_iso() -> str:
    return datetime.now(timezone.utc).isoformat()


def build_run_record(run_id: str, scan_mode: Optional[str]) -> Dict[str, Any]:
    """Public run record returned by the POST endpoint before work starts."""
    return {
        "run_id": run_id,
        "status": "QUEUED",
        "scan_mode": scan_mode or "legacy",
        "started_at": _now_iso(),
        "finished_at": None,
        "summary": None,
        "error": None,
    }


def register_local_run(record: Dict[str, Any]) -> None:
    """Store a run in the bounded in-process fallback registry."""
    run_id = str(record["run_id"])
    _LOCAL_RUNS[run_id] = record
    while len(_LOCAL_RUNS) > _LOCAL_RUN_LIMIT:
        oldest = next(iter(_LOCAL_RUNS))
        _LOCAL_RUNS.pop(oldest, None)


async def _close(client: Optional[aioredis.Redis]) -> None:
    if client is None:
        return
    try:
        await client.aclose()
    except Exception:  # pragma: no cover - best effort cleanup
        pass


async def enqueue_daily_batch(
    run_id: str,
    limit_per_source: int,
    scan_mode: Optional[str],
    redis_client: Optional[aioredis.Redis] = None,
) -> bool:
    """Push a daily batch run to Redis. Returns False when Redis is unavailable."""
    record = build_run_record(run_id, scan_mode)
    payload = {
        "run_id": run_id,
        "limit_per_source": limit_per_source,
        "scan_mode": scan_mode,
    }
    own_client = redis_client is None
    client = redis_client
    try:
        client = client or _build_redis_client()
        key = _run_key(run_id)
        await client.hset(
            key,
            mapping={
                "run_id": run_id,
                "status": record["status"],
                "scan_mode": record["scan_mode"],
                "started_at": record["started_at"],
                "finished_at": "",
                "summary": "",
                "error": "",
            },
        )
        await client.expire(key, DAILY_BATCH_RUN_TTL_SECONDS)
        await client.rpush(DAILY_BATCH_QUEUE_KEY, json.dumps(payload))
        return True
    except Exception as exc:
        logger.warning("Redis unavailable for daily batch queue (%s); using local fallback.", exc)
        return False
    finally:
        if own_client:
            await _close(client)


async def get_daily_batch_run(
    run_id: str,
    redis_client: Optional[aioredis.Redis] = None,
) -> Optional[Dict[str, Any]]:
    """Read run state from Redis first, then the local fallback registry."""
    own_client = redis_client is None
    client = redis_client
    try:
        client = client or _build_redis_client()
        data = await client.hgetall(_run_key(run_id))
        if data:
            summary_raw = data.get("summary") or ""
            summary: Any = None
            if summary_raw:
                try:
                    summary = json.loads(summary_raw)
                except json.JSONDecodeError:
                    summary = summary_raw
            return {
                "run_id": data.get("run_id", run_id),
                "status": data.get("status", "QUEUED"),
                "scan_mode": data.get("scan_mode", "legacy"),
                "started_at": data.get("started_at") or None,
                "finished_at": data.get("finished_at") or None,
                "summary": summary,
                "error": data.get("error") or None,
            }
    except Exception as exc:
        logger.warning("Redis unavailable while reading daily batch run %s (%s).", run_id, exc)
    finally:
        if own_client:
            await _close(client)

    return _LOCAL_RUNS.get(run_id)


async def process_daily_batch_payload(
    payload_json: str,
    redis_client: Optional[aioredis.Redis] = None,
) -> None:
    """Execute one dequeued daily batch run and persist its final state."""
    from app.services.daily_runner import daily_batch_runner

    payload = json.loads(payload_json)
    run_id = str(payload["run_id"])
    limit_per_source = int(payload.get("limit_per_source") or 50)
    scan_mode = payload.get("scan_mode")

    own_client = redis_client is None
    client = redis_client
    key = _run_key(run_id)
    try:
        client = client or _build_redis_client()
        await client.hset(key, mapping={"status": "RUNNING"})
        summary = await daily_batch_runner.run_daily_batch(
            session=None,
            limit_per_source=limit_per_source,
            scan_mode=scan_mode,
        )
        await client.hset(
            key,
            mapping={
                "status": "COMPLETED",
                "finished_at": _now_iso(),
                "summary": json.dumps(summary.model_dump(mode="json")),
                "error": "",
            },
        )
    except Exception as exc:
        logger.error("Daily batch run %s failed: %s", run_id, exc, exc_info=True)
        if client is not None:
            try:
                await client.hset(
                    key,
                    mapping={
                        "status": "FAILED",
                        "finished_at": _now_iso(),
                        "error": str(exc),
                    },
                )
            except Exception:  # pragma: no cover - best effort
                pass
    finally:
        if client is not None:
            try:
                await client.expire(key, DAILY_BATCH_RUN_TTL_SECONDS)
            except Exception:  # pragma: no cover - best effort
                pass
        if own_client:
            await _close(client)


async def run_local_daily_batch(
    run_id: str,
    limit_per_source: int,
    scan_mode: Optional[str],
) -> None:
    """In-process fallback used only when Redis is unavailable."""
    from app.services.daily_runner import daily_batch_runner

    record = _LOCAL_RUNS.get(run_id) or build_run_record(run_id, scan_mode)
    record["status"] = "RUNNING"
    register_local_run(record)
    try:
        summary = await daily_batch_runner.run_daily_batch(
            session=None,
            limit_per_source=limit_per_source,
            scan_mode=scan_mode,
        )
        record["status"] = "COMPLETED"
        record["finished_at"] = _now_iso()
        record["summary"] = summary.model_dump(mode="json")
    except Exception as exc:
        record["status"] = "FAILED"
        record["finished_at"] = _now_iso()
        record["error"] = str(exc)
        logger.error("Local daily batch run %s failed: %s", run_id, exc, exc_info=True)


async def run_daily_batch_queue_consumer() -> None:
    """Worker loop: consume daily batch runs from Redis and execute them."""
    while True:
        client = None
        try:
            client = _build_redis_client()
            await client.ping()
            logger.info("Daily batch queue consumer listening on '%s'.", DAILY_BATCH_QUEUE_KEY)
            while True:
                item = await client.blpop(DAILY_BATCH_QUEUE_KEY, timeout=5)
                if item:
                    _, payload_json = item
                    await process_daily_batch_payload(payload_json, redis_client=client)
        except asyncio.CancelledError:
            raise
        except Exception as exc:
            logger.warning("Daily batch queue consumer lost Redis (%s); retrying in 5s...", exc)
            await asyncio.sleep(5)
        finally:
            await _close(client)
