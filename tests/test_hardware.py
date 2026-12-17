from lansync.hardware import detect
from lansync.hardware.capabilities import Device, Hardware
from lansync.hardware.selector import plans


def test_partial():
    d = Device("vaapi", decode={"hevc"}, encode={"h264"})
    meta = {
        "codec": "hevc",
        "pixel": "yuv420p",
        "profile": "Main",
        "width": 1920,
        "height": 1080,
    }
    assert [(p.decode, p.encode) for p in plans(Hardware([d]), meta)] == [
        (True, True),
        (False, True),
        (True, False),
        (False, False),
    ]
    meta["codec"] = "av1"
    assert not next(plans(Hardware([d]), meta)).decode


def test_invalid():
    hw = detect("vaapi", "/missing-device")
    assert not hw.devices[0].encode and hw.devices[0].failures
