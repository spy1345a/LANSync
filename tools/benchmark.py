"""Run against a short H.264/AAC MP4. Requires the test extras and Chromium."""

import argparse
import copy
import json
import platform
import socket
import subprocess
import threading
import time
from pathlib import Path

import psutil
import uvicorn
from playwright.sync_api import sync_playwright

from lansync.hardware import detect
from lansync.hardware.capabilities import Hardware
from lansync.server import create_app


def bench(browser, source, hw, mode, count, seconds):
    app = create_app(source, hw)
    with socket.create_server(("127.0.0.1", 0)) as sock:
        server = uvicorn.Server(
            uvicorn.Config(app, access_log=False, log_level="error")
        )
        thread = threading.Thread(target=server.run, kwargs={"sockets": [sock]})
        thread.start()
        pages = []
        try:
            for _ in range(count):
                page = browser.new_page()
                pages.append(page)
                # Change only the browser's pipeline decision for comparisons.
                if mode != "direct":
                    chosen = "copy" if mode == "remux" else "encode"
                    page.route(
                        "**/js/stream.js",
                        lambda route, chosen=chosen: route.fulfill(
                            content_type="text/javascript",
                            body=f"export async function choose(){{return '{chosen}'}}",
                        ),
                    )
                page.goto(f"http://127.0.0.1:{sock.getsockname()[1]}")
                page.wait_for_selector(".online")
                page.evaluate(
                    "document.querySelector('video').requestVideoFrameCallback(()=>window.first=Date.now())"
                )
            parent = psutil.Process()
            peak_jobs = peak_bytes = 0
            cpu = {}
            drift = []
            start = time.time()
            pages[0].locator("#grid button").first.click()
            while time.time() - start < seconds:
                workers = []
                for p in parent.children():
                    try:
                        if p.name().lower().startswith("ffmpeg"):
                            workers.append(p)
                    except psutil.NoSuchProcess:
                        continue
                peak_jobs = max(peak_jobs, len(workers))
                rss = 0
                for p in [parent, *workers]:
                    try:
                        rss += p.memory_info().rss
                        usage = p.cpu_times()
                        cpu[p.pid] = usage.user + usage.system
                    except psutil.NoSuchProcess:
                        continue
                peak_bytes = max(peak_bytes, rss)
                values = [
                    p.evaluate(
                        "()=>{const v=document.querySelector('video');return v.readyState>=3&&!v.paused?v.currentTime-Date.now()/1000:null}"
                    )
                    for p in pages
                ]
                if count > 1 and None not in values:
                    drift.append(1000 * (max(values) - min(values)))
                time.sleep(0.15)
            first = [p.evaluate("window.first") for p in pages]
            metrics = next(iter(app.state.manager.stats.values()), {})
            return {
                "mode": mode,
                "viewers": count,
                "first_frame_ms": [
                    round(t - start * 1000) if t else None for t in first
                ],
                "peak_ffmpeg": peak_jobs,
                "peak_rss_mib": round(peak_bytes / 2**20, 1),
                "sampled_ffmpeg_cpu_seconds": round(
                    sum(v for pid, v in cpu.items() if pid != parent.pid), 2
                ),
                "peak_spread_ms": round(max(drift)) if drift else None,
                "last_segment": metrics,
                "player": pages[0].locator("#info").text_content(),
                "gpu_utilization": None,
                "segment_disk_bytes": 0,
            }
        finally:
            for page in pages:
                page.close()
            server.should_exit = True
            thread.join()


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("file", type=Path)
    parser.add_argument("--seconds", type=int, default=15)
    parser.add_argument("--viewers", nargs="+", type=int, default=[1, 2, 4])
    parser.add_argument(
        "--modes", nargs="+", default=["direct", "remux", "cpu", "gpu-encode", "gpu"]
    )
    args = parser.parse_args()
    hardware = detect()
    print(platform.platform(), hardware.report(), flush=True)
    subprocess.run(["ffprobe", "-hide_banner", args.file.resolve()], check=True)
    with sync_playwright() as playwright:
        browser = playwright.chromium.launch(
            args=["--autoplay-policy=no-user-gesture-required"]
        )
        for mode in args.modes:
            hw = Hardware()
            if mode.startswith("gpu"):
                hw = copy.deepcopy(hardware)
                hw.devices = [
                    d
                    for d in hw.devices
                    if "h264" in d.encode
                    and (mode == "gpu-encode" or "h264" in d.decode)
                ]
                if not hw.devices:
                    print(mode, "unavailable")
                    continue
                if mode == "gpu-encode":
                    for d in hw.devices:
                        d.decode.clear()
            for count in args.viewers:
                print(
                    json.dumps(
                        bench(browser, args.file, hw, mode, count, args.seconds)
                    ),
                    flush=True,
                )
        browser.close()
