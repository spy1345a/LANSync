import platform
import shutil
import subprocess
import tempfile
from pathlib import Path

from .capabilities import CODECS, Device, Hardware

SOURCE = ["-f", "lavfi", "-i", "testsrc2=s=320x240:r=24", "-frames:v", "3"]
NULL = ["-f", "null", "-"]


def output(*args):
    try:
        return subprocess.check_output(
            args, stderr=subprocess.DEVNULL, timeout=6, text=True, errors="replace"
        )
    except (OSError, subprocess.SubprocessError):
        return ""


def test(args):
    try:
        p = subprocess.run(
            [
                "ffmpeg",
                "-nostdin",
                "-v",
                "error",
                "-xerror",
                "-abort_on",
                "empty_output",
                *args,
            ],
            capture_output=True,
            check=False,
            timeout=8,
        )
        if p.returncode:
            return (
                p.stderr.decode(errors="replace").strip() or f"exit {p.returncode}"
            ).splitlines()[0][:220]
    except subprocess.TimeoutExpired:
        return "timeout"


def devices(request, device):
    system = platform.system()
    names = {
        "Linux": ["vaapi", "qsv", "nvenc", "amf", "v4l2m2m"],
        "Windows": ["qsv", "nvenc", "amf", "d3d11va", "dxva2"],
        "Darwin": ["videotoolbox"],
    }
    for b in names.get(system, []) if request == "auto" else [request]:
        if b == "cpu":
            continue
        if b in ("vaapi", "qsv", "amf") and system == "Linux":
            paths = (
                [Path(device)] if device else sorted(Path("/dev/dri").glob("renderD*"))
            )
            for path in paths:
                pci = (Path("/sys/class/drm") / path.name / "device").resolve().name
                name = output("lspci", "-s", pci).strip() or "Unknown GPU"
                if (
                    b == "amf"
                    and request == "auto"
                    and "AMD" not in name
                    and "ATI" not in name
                ):
                    continue
                yield Device(b, str(path), name)
            if not paths and request != "auto":
                yield Device(b, failures=["No DRM render device"])
        elif b == "nvenc":
            cards = output(
                "nvidia-smi", "--query-gpu=name", "--format=csv,noheader"
            ).splitlines()
            if (
                not cards
                and not Path("/dev/nvidiactl").exists()
                and system == "Linux"
                and request == "auto"
            ):
                continue
            for i in [device] if device else map(str, range(max(1, len(cards)))):
                yield Device(
                    b,
                    i,
                    cards[int(i)] if i.isdigit() and int(i) < len(cards) else "NVIDIA",
                )
        elif (
            b == "v4l2m2m"
            and request == "auto"
            and (
                not platform.machine().startswith(("arm", "aarch"))
                or not list(Path("/dev").glob("video*"))
            )
        ):
            continue
        else:
            name = platform.processor()
            if system == "Darwin":
                name = output("sysctl", "-n", "machdep.cpu.brand_string").strip()
            if system == "Windows":
                name = output(
                    "powershell",
                    "-NoProfile",
                    "-Command",
                    "(Get-CimInstance Win32_VideoController).Name",
                ).strip()
            yield Device(b, device or "", name or system)


def detect(request="auto", device=None):
    if not shutil.which("ffmpeg"):
        raise RuntimeError("FFmpeg required")
    methods, enc, dec, filters, version = [
        output("ffmpeg", "-hide_banner", "-" + x)
        for x in ("hwaccels", "encoders", "decoders", "filters", "version")
    ]
    hw = Hardware(
        list(devices(request, device)),
        version.splitlines()[0] if version else "FFmpeg version unknown",
        "libx264" in enc and " aac " in enc,
        " ".join(methods.splitlines()[1:]),
    )
    with tempfile.TemporaryDirectory(prefix="lansync-") as tmp:
        for d in hw.devices:
            d.filters = filters
            if d.failures:
                continue
            if d.device and d.backend in ("amf", "videotoolbox", "v4l2m2m") and device:
                d.failures.append(
                    "Explicit encoder device selection unsupported; using CPU"
                )
                continue
            for c, software in CODECS.items():
                if c + "_" + d.backend in enc:
                    error = test([*d.init(), *SOURCE, *d.encoder(c), *NULL])
                    if error:
                        d.failures.append(f"{c} encode: {error}")
                    else:
                        d.encode.add(c)
                method = {"nvenc": "cuda"}.get(d.backend, d.backend)
                if (method not in methods and method != "v4l2m2m") or c not in dec:
                    continue
                sample = Path(tmp) / (c + ".mkv")
                extra = {
                    "hevc": ["-x265-params", "pools=none"],
                    "av1": ["-cpu-used", "8"],
                    "vp9": ["-deadline", "realtime"],
                }.get(c, [])
                if not sample.exists():
                    error = test(
                        [*SOURCE, "-c:v", software, "-threads", "2", *extra, sample]
                    )
                    if error:
                        d.failures.append(f"{c} sample unavailable: {error}")
                        continue
                # Requiring hwdownload prevents a silent software decode from passing.
                download = (
                    [] if method == "v4l2m2m" else ["-vf", "hwdownload,format=nv12"]
                )
                error = test(
                    [*d.init(), *d.decoder(c, True), "-i", sample, *download, *NULL]
                )
                if error:
                    d.failures.append(f"{c} decode: {error}")
                else:
                    d.decode.add(c)
            if not d.encode and not d.decode:
                d.failures.append(f"No verified {d.backend} pipeline; falling back")
    return hw
