import asyncio
import logging
from collections import OrderedDict
from time import monotonic

from fastapi import HTTPException

from .hardware.selector import Plan, plans
from .process import DiskSegment, MediaError, run
from .transcoding import command


class Manager:
    """Fixed output profiles and hardware policy per session, one job per segment."""

    def __init__(self, hw, limit, capacity=96 << 20, disk_capacity=512 << 20):
        self.hw = hw
        self.limit = limit
        self.workers = asyncio.Semaphore(limit)
        self.indexing = asyncio.Semaphore(2)
        self.cache = OrderedDict()
        self.capacity = capacity
        self.disk_cache = OrderedDict()
        self.disk_capacity = disk_capacity
        self.jobs = {}
        self.refs = {}
        self.stats = {}
        self.failed = {}

    async def close(self):
        tasks = list(self.jobs.values())
        for job in tasks:
            job.cancel()
        await asyncio.gather(*tasks, return_exceptions=True)
        self.cache.clear()
        self.disk_cache.clear()

    def expire(self, key, task):
        if self.jobs.get(key) is task and not self.refs.get(key):
            task.cancel()

    async def get(self, key, m, start, end, request=None):
        for cache in (self.cache, self.disk_cache):
            if key in cache:
                cache.move_to_end(key)
                return cache[key]
        if key not in self.jobs:
            if len(self.jobs) >= self.limit + 16:
                raise HTTPException(503, "Transcode queue full; retry shortly")
            self.jobs[key] = asyncio.create_task(self.produce(key, m, start, end))
        job = self.jobs[key]
        self.refs[key] = self.refs.get(key, 0) + 1
        try:
            while not job.done():
                await asyncio.wait([job], timeout=0.5)
                if request and await request.is_disconnected():
                    raise HTTPException(499)
            return job.result()
        finally:
            self.refs[key] -= 1
            if not self.refs[key]:
                del self.refs[key]
                if not job.done():
                    asyncio.get_running_loop().call_later(2, self.expire, key, job)

    async def produce(self, key, m, start, end):
        try:
            async with self.workers:
                if not m.valid():
                    raise MediaError("Source changed")
                data = await self.generate(key, m, start, end)
                if isinstance(data, DiskSegment):
                    cache, capacity = self.disk_cache, self.disk_capacity
                else:
                    cache, capacity = self.cache, self.capacity
                if len(data) > capacity:
                    return data
                cache[key] = data
                while sum(map(len, cache.values())) > capacity:
                    cache.popitem(last=False)
                return data
        finally:
            self.jobs.pop(key, None)

    async def generate(self, key, m, start, end):
        source, mode, audio, burn, _ = key
        choices = plans(self.hw, m.meta, burn >= 0) if mode == "encode" else [Plan()]
        attempts = 0
        for plan in choices:
            token = (
                source,
                burn,
                plan.label,
                plan.device.device if plan.device else "",
            )
            if plan.device and (
                self.failed.get(token, 0) > monotonic() or attempts >= 5
            ):
                continue
            attempts += 1
            metrics = {"pipeline": plan.label}

            def progress(text, metrics=metrics):
                for line in text.splitlines():
                    k, _, v = line.partition("=")
                    if k in ("fps", "speed", "bitrate"):
                        metrics[k] = v.strip()

            if attempts > 1:
                logging.getLogger(__name__).warning(
                    "Retrying %.3fs via %s", start, plan.label
                )
            try:
                data = await run(
                    command(m, mode, audio, burn, start, end, plan),
                    spill=16 << 20,
                    cap=48 << 20 if mode == "audio" else 1 << 30,
                    timeout=45,
                    progress=progress,
                )
                if not data:
                    raise MediaError("Empty segment")
                if mode == "encode":
                    metrics["kbps"] = round(len(data) * 0.008 / (end - start))
                    self.stats[source, burn] = metrics
                return data
            except MediaError as exc:
                if not plan.device:
                    raise
                self.failed[token] = monotonic() + 300
                logging.getLogger(__name__).warning(
                    "%s failed at %.3fs: %s", plan.label, start, exc
                )
