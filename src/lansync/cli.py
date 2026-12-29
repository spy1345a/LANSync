import argparse
import shutil
import socket
import ssl
from pathlib import Path

import uvicorn

from . import __version__
from .network import addresses, endpoints


def options(args=None):
    p = argparse.ArgumentParser(
        prog="lansync", description="Share local videos on a trusted private network."
    )
    paths = p.add_mutually_exclusive_group()
    paths.add_argument(
        "--dir",
        type=Path,
        default=Path.cwd(),
        help="video directory (default: current)",
    )
    paths.add_argument("--file", type=Path, help="serve a single video")
    p.add_argument(
        "--port", type=int, default=8000, help="web and WebSocket port (8000)"
    )
    p.add_argument(
        "--https",
        type=str.lower,
        choices=("true", "false"),
        default="true",
        help="use self-signed HTTPS and secure WebSockets (default: true)",
    )
    p.add_argument(
        "--host", default="0.0.0.0", help="bind address (all IPv4 interfaces)"
    )
    p.add_argument(
        "--hwaccel",
        choices=[
            "auto",
            "cpu",
            "vaapi",
            "qsv",
            "nvenc",
            "amf",
            "videotoolbox",
            "d3d11va",
            "dxva2",
            "v4l2m2m",
        ],
        default="auto",
        help="probe a specific backend, auto-detect (default), or force cpu",
    )
    p.add_argument("--gpu-device", help="DRM render path or NVIDIA GPU index")
    p.add_argument(
        "--max-transcodes", type=int, default=2, help="simultaneous segment workers (2)"
    )
    p.add_argument(
        "--list-hwaccel", action="store_true", help="run codec probes and exit"
    )
    p.add_argument("--version", action="version", version=f"LANSync {__version__}")
    o = p.parse_args(args)
    o.https = o.https == "true"
    if o.gpu_device == "auto":
        o.gpu_device = None
    if not 1 <= o.port <= 65535 or o.max_transcodes < 1:
        p.error("port must be 1–65535 and max-transcodes must be positive")
    o.root = (o.file or o.dir).expanduser().resolve()
    if not (o.root.is_file() if o.file else o.root.is_dir()):
        p.error(f"invalid media path: {o.root}")
    for exe in ("ffmpeg", "ffprobe"):
        if not shutil.which(exe):
            p.error(
                f"{exe} missing: install FFmpeg (apt install ffmpeg, pacman -S ffmpeg, brew install ffmpeg or winget install Gyan.FFmpeg) and add it to PATH"
            )
    return o


def main():
    o = options()
    from .hardware import detect
    from .server import create_app

    try:
        hw = detect(o.hwaccel, o.gpu_device)
    except KeyboardInterrupt:
        return
    print(f"LANSync v{__version__}\n{hw.report(o.list_hwaccel)}")
    if o.list_hwaccel:
        return
    try:
        with socket.create_server(
            (o.host, o.port),
            family=socket.AF_INET6 if ":" in o.host else socket.AF_INET,
        ) as sock:
            app = create_app(o.root, hw, o.max_transcodes)
            if o.file and not app.state.library.items:
                raise SystemExit("Unsupported video file or inaccessible path")
            print(
                f"Media: {o.root}\nVideos found: {len(app.state.library.items)}\nPort: {o.port}"
            )
            interfaces = list(endpoints(o.host))
            pem = None
            if o.https:
                from .tls import certificate

                hosts = [host for _, host in interfaces]
                hosts.append(sock.getsockname()[0])
                try:
                    pem, fingerprint = certificate(Path.home() / ".lansync", hosts)
                except (OSError, ValueError) as exc:
                    raise SystemExit(
                        f"Cannot prepare HTTPS certificate: {exc}"
                    ) from exc
                print(
                    "Self-signed HTTPS: verify the certificate in your browser.\n"
                    f"SHA-256 fingerprint: {fingerprint}"
                )
            else:
                print("HTTPS disabled: video and playback controls are unencrypted.")
            print(*addresses(interfaces, o.port, o.https), sep="\n")
            print(
                "Trusted networks only: all connected viewers have equal playback control.\nPress Ctrl+C to stop.",
                flush=True,
            )
            uvicorn.Server(
                uvicorn.Config(
                    app,
                    ssl_certfile=str(pem) if pem else None,
                    ws_max_size=2048,
                    ws_max_queue=16,
                    timeout_graceful_shutdown=4,
                    proxy_headers=False,
                    access_log=False,
                )
            ).run(sockets=[sock])
    except ssl.SSLError as exc:
        raise SystemExit(f"Cannot start HTTPS: {exc}") from exc
    except OSError as exc:
        raise SystemExit(
            f"Cannot serve {o.host}:{o.port}: {exc}. Try another --port."
        ) from exc
    except KeyboardInterrupt:
        return
