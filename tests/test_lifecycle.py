import asyncio
import sys

import psutil
import pytest
from fastapi import HTTPException

from lansync.hardware.capabilities import Hardware
from lansync.pipeline import Manager
from lansync.process import run


def test_queue_and_cleanup():
    async def exercise():
        manager = Manager(Hardware(), 1)

        class Source:
            def valid(self):
                return True

        async def generate(*args):
            return await run([sys.executable, "-c", "import time; time.sleep(30)"])

        manager.generate = generate
        parent = psutil.Process()
        before = set(parent.children())
        tasks = [asyncio.create_task(manager.get(i, Source(), 0, 4)) for i in range(17)]
        await asyncio.sleep(0.2)
        with pytest.raises(HTTPException) as exc:
            await manager.get(18, Source(), 0, 4)
        assert exc.value.status_code == 503
        assert len(set(parent.children()) - before) == 1
        await manager.close()
        await asyncio.gather(*tasks, return_exceptions=True)
        assert not set(parent.children()) - before and not manager.jobs

    asyncio.run(exercise())
