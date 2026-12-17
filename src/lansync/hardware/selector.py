from dataclasses import dataclass

from .capabilities import Device


@dataclass
class Plan:
    device: Device | None = None
    decode: bool = False
    encode: bool = False
    surface: bool = False

    @property
    def label(self):
        b = self.device.backend if self.device else "cpu"
        return (
            f"{b if self.decode else 'cpu'} → H.264 {b if self.encode else 'cpu'}"
            + (" (GPU frames)" if self.surface else "")
        )

    def args(self, codec):
        d = self.device
        before = d.init() if d else []
        if self.decode:
            before += d.decoder(codec, self.surface)
        after = (
            d.encoder("h264", self.surface)
            if self.encode
            else [
                "-c:v",
                "libx264",
                "-threads",
                "4",
                "-preset",
                "veryfast",
                "-crf",
                "21",
                "-pix_fmt",
                "yuv420p",
            ]
        )
        return before, after


def plans(hw, m, burn=False):
    compatible = (
        m["pixel"] in ("yuv420p", "nv12", "yuv420p10le", "p010le")
        and max(m["width"], m["height"]) <= 8192
        and "444" not in str(m["profile"])
    )
    decoders = [d for d in hw.devices if compatible and m["codec"] in d.decode]
    encoders = [d for d in hw.devices if "h264" in d.encode]
    for d in encoders:
        if d in decoders and not burn:
            zero = d.backend in ("vaapi", "qsv", "nvenc")
            yield Plan(d, True, True, zero)
    for d in encoders:
        yield Plan(d, False, True)
    for d in decoders:
        yield Plan(d, True)
    yield Plan()
