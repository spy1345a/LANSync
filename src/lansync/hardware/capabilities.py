from dataclasses import dataclass, field

CODECS = {
    "h264": "libx264",
    "hevc": "libx265",
    "vp9": "libvpx-vp9",
    "av1": "libaom-av1",
}
SURFACE = {
    "nvenc": "cuda",
    "vaapi": "vaapi",
    "qsv": "qsv",
    "videotoolbox": "videotoolbox_vld",
    "d3d11va": "d3d11",
    "dxva2": "dxva2_vld",
    "amf": "amf",
}


@dataclass
class Device:
    backend: str
    device: str = ""
    name: str = "unknown"
    decode: set = field(default_factory=set)
    encode: set = field(default_factory=set)
    failures: list = field(default_factory=list)
    filters: str = ""

    def init(self):
        if self.backend in ("qsv", "vaapi") and self.device:
            return ["-" + self.backend + "_device", self.device]
        return []

    def decoder(self, codec, surface=False):
        b = self.backend
        if b == "v4l2m2m":
            return ["-c:v", codec + "_v4l2m2m"]
        args = ["-hwaccel", {"nvenc": "cuda"}.get(b, b)]
        if self.device and not self.init():
            args += ["-hwaccel_device", self.device]
        if surface:
            args += ["-hwaccel_output_format", SURFACE[b]]
        if b == "qsv":
            args += ["-c:v", codec + "_qsv"]
        return args

    def encoder(self, codec, surface=False):
        b = self.backend
        args = ["-c:v", codec + "_" + b]
        if b == "vaapi":
            args += [
                "-vf",
                "scale_vaapi=format=nv12" if surface else "format=nv12,hwupload",
                "-qp",
                "23",
            ]
        elif b == "qsv":
            args += ["-global_quality", "23"]
            if surface:
                args += ["-vf", "vpp_qsv=format=nv12"]
            else:
                args += ["-pix_fmt", "nv12"]
        elif b == "nvenc":
            args += ["-cq", "22"]
            if self.device:
                args += ["-gpu", self.device]
            if surface and "scale_cuda" in self.filters:
                args += ["-vf", "scale_cuda=format=nv12"]
            elif not surface:
                args += ["-pix_fmt", "yuv420p"]
        else:
            args += ["-b:v", "6M", "-pix_fmt", "nv12"]
            if b == "videotoolbox":
                args += ["-allow_sw", "0"]
        return args


@dataclass
class Hardware:
    devices: list = field(default_factory=list)
    version: str = ""
    cpu: bool = True
    methods: str = ""

    def report(self, verbose=True):
        lines = [self.version, "Compiled accelerators: " + self.methods]
        for d in self.devices:
            if not verbose:
                if d.decode or d.encode:
                    lines.append(
                        f"{d.name} · {d.backend} {d.device}: decode {', '.join(sorted(d.decode)) or '—'}; encode {', '.join(sorted(d.encode)) or '—'}"
                    )
                elif d.failures:
                    lines.append(f"{d.backend} unavailable: {d.failures[0]}")
                continue
            lines.append(
                f"{d.name} · {d.device or 'default device'} · {d.backend}\nCodec  Decode  Encode"
            )
            for c in CODECS:
                lines.append(
                    f"{c:6} {'yes' if c in d.decode else '—':7} {'yes' if c in d.encode else '—'}"
                )
            lines.extend(d.failures)
        selected = next((d.backend for d in self.devices if "h264" in d.encode), "cpu")
        return "\n".join(
            lines
            + [
                f"Default H.264 encoder: {selected} · CPU fallback: {'available' if self.cpu else 'unavailable'}"
            ]
        )
