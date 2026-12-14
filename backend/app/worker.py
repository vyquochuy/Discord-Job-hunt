import argparse
import asyncio
import logging
import sys

import redis.asyncio as aioredis

from app.core.config import settings
from app.core.database import AsyncSessionLocal
from app.services.collectors.careerlink_adapter import CareerLinkJobCollector
from app.services.collectors.growupwork_adapter import GrowUpWorkJobCollector
from app.services.collectors.itnavi_adapter import ITNaviJobCollector
from app.services.collectors.itviec_adapter import ITViecJobCollector
from app.services.collectors.remotive_adapter import RemotiveJobCollector
from app.services.collectors.saramin_adapter import SaraminJobCollector
from app.services.collectors.topcv_adapter import TopCVJobCollector
from app.services.collectors.upwork_adapter import UpworkJobCollector
from app.services.collectors.vietnamworks_adapter import VietnamWorksJobCollector
from app.services.daily_batch_queue import run_daily_batch_queue_consumer
from app.services.daily_runner import daily_batch_runner
from app.services.ingestion_pipeline import ingestion_pipeline
from app.services.matching.match_queue import MATCH_QUEUE_KEY, process_batch_match_payload
from app.services.normalization.skill_normalizer import skill_normalizer

logging.basicConfig(
    level=getattr(logging, settings.LOG_LEVEL.upper(), logging.INFO),
    format="%(asctime)s [%(levelname)s] %(name)s: %(message)s",
    handlers=[logging.StreamHandler(sys.stdout)],
)
logger = logging.getLogger("worker")


async def run_collection_cycle(limit: int = 15):
    """Thực hiện một chu kỳ cào tin từ tất cả các adapters được kích hoạt."""
    logger.info("==================================================")
    logger.info("Starting Scheduled Job Collection Cycle...")
    logger.info("==================================================")

    collectors = [
        RemotiveJobCollector(),
        ITViecJobCollector(),
        CareerLinkJobCollector(),
        TopCVJobCollector(),
        ITNaviJobCollector(),
        GrowUpWorkJobCollector(),
        VietnamWorksJobCollector(),
        UpworkJobCollector(),
        SaraminJobCollector(),
    ]


    async with AsyncSessionLocal() as session:
        # Seed / Sync taxonomy
        try:
            await skill_normalizer.seed_or_sync_db(session)
        except Exception as e:
            logger.warning(f"Could not sync skill taxonomy: {e}")

        for collector in collectors:
            try:
                stats = await ingestion_pipeline.run(collector, session, limit=limit)
                logger.info(
                    f"[{collector.source_name}] Ingestion Report: "
                    f"Fetched: {stats.total_fetched}, Created: {stats.created}, "
                    f"Unchanged: {stats.unchanged}, Duplicates: {stats.duplicates_detected}, Errors: {stats.errors}"
                )
            except Exception as e:
                logger.error(f"Error running collection for {collector.source_name}: {e}", exc_info=True)

    logger.info("Job Collection Cycle Completed successfully.")


async def run_match_queue_consumer() -> None:
    """Consume batch match tasks from Redis queue concurrently with scheduled scraping."""
    while True:
        client = None
        try:
            client = aioredis.from_url(settings.REDIS_URL, decode_responses=True)
            await client.ping()
            logger.info("Match queue consumer listening on Redis key '%s'.", MATCH_QUEUE_KEY)
            while True:
                item = await client.blpop(MATCH_QUEUE_KEY, timeout=5)
                if item:
                    _, payload_json = item
                    await process_batch_match_payload(payload_json, redis_client=client)
        except asyncio.CancelledError:
            raise
        except Exception as exc:
            logger.warning("Match queue consumer lost Redis connection (%s); retrying in 5s...", exc)
            await asyncio.sleep(5)
        finally:
            if client is not None:
                try:
                    await client.aclose()
                except Exception:
                    pass


async def main(run_once: bool = False, daily_batch: bool = False, interval_seconds: int = 3600):
    logger.info(f"Starting Job Hunter Background Worker in {settings.ENVIRONMENT} mode...")
    
    if daily_batch:
        logger.info("Executing Autonomous Daily Batch Run (--daily-batch)...")
        summary = await daily_batch_runner.run_daily_batch(limit_per_source=15)
        logger.info(f"Daily batch run completed with status: {summary.status}. Exiting.")
        return

    try:
        r = aioredis.from_url(settings.REDIS_URL)
        pong = await r.ping()
        logger.info(f"Redis connection successful: {pong}")
        await r.aclose()
    except Exception as e:
        logger.warning(f"Could not connect to Redis during startup check (running in standalone mode): {e}")

    if run_once:
        logger.info("Executing single collection run (--run-once)...")
        await run_collection_cycle(limit=10)
        logger.info("Run-once completed. Exiting worker.")
        return

    logger.info(f"Worker is active. Job Collection scheduled every {interval_seconds} seconds.")

    async def _collection_loop() -> None:
        while True:
            try:
                await run_collection_cycle(limit=20)
            except Exception as e:
                logger.error(f"Error in background worker collection loop: {e}", exc_info=True)

            logger.info(f"Sleeping for {interval_seconds} seconds until next cycle...")
            await asyncio.sleep(interval_seconds)

    await asyncio.gather(
        _collection_loop(),
        run_match_queue_consumer(),
        run_daily_batch_queue_consumer(),
    )


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description="Job Hunter Background Worker")
    parser.add_argument(
        "--daily-batch",
        action="store_true",
        help="Run full autonomous daily batch (Sync Context -> Ingest Jobs -> Match & Rank -> Summary Report) and exit",
    )
    parser.add_argument(
        "--run-once",
        action="store_true",
        help="Run one job collection cycle immediately and exit",
    )
    parser.add_argument(
        "--interval",
        type=int,
        default=3600,
        help="Interval between collection cycles in seconds (default: 3600s)",
    )
    args = parser.parse_args()

    try:
        asyncio.run(main(run_once=args.run_once, daily_batch=args.daily_batch, interval_seconds=args.interval))
    except (KeyboardInterrupt, SystemExit):
        logger.info("Worker stopped gracefully.")
