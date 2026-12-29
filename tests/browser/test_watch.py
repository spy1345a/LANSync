import socket
import subprocess
import threading
import time

import pytest
import uvicorn
from conftest import generate
from playwright.sync_api import sync_playwright

from lansync.hardware.capabilities import Device, Hardware
from lansync.server import create_app


@pytest.fixture
def party(tmp_path):
    generate(tmp_path / "Direct.mp4", duration=24)
    generate(tmp_path / "Remux.mkv", audio="ac3", duration=24, extra=["-map", "1:a"])
    generate(tmp_path / "Transcode.avi", codec="mpeg4", audio="mp3", duration=24)
    (tmp_path / "Remux.srt").write_text("1\n00:00:00,000 --> 00:00:20,000\nTest\n")
    (tmp_path / "Direct.ass").write_text("""[Script Info]
ScriptType: v4.00+
PlayResX: 320
PlayResY: 180
[V4+ Styles]
Format: Name, Fontname, Fontsize, PrimaryColour, SecondaryColour, OutlineColour, BackColour, Bold, Italic, Underline, StrikeOut, ScaleX, ScaleY, Spacing, Angle, BorderStyle, Outline, Shadow, Alignment, MarginL, MarginR, MarginV, Encoding
Style: Default,Roboto,22,&H00FFFFFF,&H000000FF,&H00000000,&H00000000,0,0,0,0,100,100,0,0,1,1,0,2,10,10,10,1
[Events]
Format: Layer, Start, End, Style, Name, MarginL, MarginR, MarginV, Effect, Text
Dialogue: 0,0:00:00.00,0:00:23.00,Default,,0,0,0,,Watch
""")
    hw = Hardware([Device("vaapi", "/missing", encode={"h264"})])
    app = create_app(tmp_path, hw)
    with socket.create_server(("127.0.0.1", 0)) as sock:
        server = uvicorn.Server(
            uvicorn.Config(app, access_log=False, log_level="error")
        )
        thread = threading.Thread(
            target=server.run, kwargs={"sockets": [sock]}, daemon=True
        )
        thread.start()
        with sync_playwright() as p:
            browser = p.chromium.launch(
                args=["--autoplay-policy=no-user-gesture-required"]
            )

            def join(**options):
                page = browser.new_context(**options).new_page()
                page.add_init_script(
                    "window.WebSocket=class extends WebSocket{constructor(...args){super(...args);window.socket=this}}"
                )
                page.on("pageerror", lambda e: print("JS error:", e))
                page.on(
                    "console",
                    lambda m: print(m.text[:300]) if m.type == "error" else None,
                )
                page.on(
                    "response",
                    lambda r: print(r.url, r.status) if r.status >= 400 else None,
                )
                page.goto("http://127.0.0.1:" + str(sock.getsockname()[1]))
                page.wait_for_selector(".online")
                return page

            try:
                yield join, app
            finally:
                browser.close()
                server.should_exit = True
                thread.join(6)
                assert not thread.is_alive()


def position(p):
    return p.locator("video").evaluate("v=>v.currentTime")


def playing(page, after):
    try:
        page.wait_for_function(
            "n=>{const v=document.querySelector('video');return !v.paused&&v.readyState>=3&&v.currentTime>n&&v.getVideoPlaybackQuality().totalVideoFrames>0}",
            arg=after,
            timeout=18000,
        )
    except Exception:
        print(
            page.locator("body").inner_text(),
            page.locator("#info").text_content(),
            page.locator("video").evaluate(
                "v=>[v.currentTime,v.readyState,v.error?.message,v.buffered.length]"
            ),
        )
        raise


def setting(page, selector, value):
    page.hover("video")
    page.click("#gear")
    page.select_option(selector, value)
    page.keyboard.press("Escape")
    page.wait_for_selector("#settings", state="hidden")


def test_edge_taps_do_not_seek(party):
    join, _ = party
    page, peer = join(has_touch=True), join()
    page.get_by_text("Direct", exact=True).click()
    playing(peer, 0.5)
    page.click("#play")
    peer.wait_for_function("document.querySelector('video').paused")
    start = position(peer)
    box = page.locator("video").bounding_box()
    for side in (0.9, 0.1):
        for _ in range(2):
            page.touchscreen.tap(
                box["x"] + box["width"] * side, box["y"] + box["height"] / 2
            )
    page.wait_for_timeout(400)
    assert position(peer) == pytest.approx(start, abs=0.4)
    assert peer.locator("video").evaluate("v => v.paused")
    assert not page.locator("#screen.expanded").count()


def test_touch_playback_overlay(party):
    join, _ = party
    page = join(has_touch=True, viewport={"width": 390, "height": 844})
    peer = join()
    page.get_by_text("Direct", exact=True).click()
    playing(peer, 0.5)
    page.tap("video")
    page.tap("#touch-play")
    peer.wait_for_function("document.querySelector('video').paused")
    start = position(peer)
    for button, delta in [("#forward", 10), ("#rewind", 0)]:
        page.tap(button)
        peer.wait_for_function(
            "t => Math.abs(document.querySelector('video').currentTime - t) < 0.4",
            arg=start + delta,
            timeout=3000,
        )
    page.tap("#touch-play")
    playing(peer, start + 0.3)
    page.wait_for_selector("#screen.idle", timeout=5000)
    page.tap("video")
    page.tap("#touch-play")
    peer.wait_for_function("document.querySelector('video').paused")
    page.tap("video", position={"x": 15, "y": 70})
    assert page.locator("#touch-controls").is_hidden()


def test_viewer_lifecycle(party, monkeypatch):
    monkeypatch.setattr("lansync.sync.EMPTY_ROOM_GRACE", 1)
    join, _ = party
    a, b = join(), join()
    a.get_by_text("Direct", exact=True).click()
    playing(b, 0.5)
    b.evaluate("window.dispatchEvent(new PageTransitionEvent('pagehide'))")
    a.wait_for_function(
        "document.querySelector('#connection').textContent === 'Online · 1 viewer'"
    )
    b.wait_for_function(
        """() => {
            const v = document.querySelector('video');
            return v.paused && !v.hasAttribute('src') && v.networkState === v.NETWORK_EMPTY;
        }""",
        timeout=2000,
    )
    b.evaluate(
        "window.dispatchEvent(new PageTransitionEvent('pageshow', {persisted:true}))"
    )
    playing(b, 1)
    a.wait_for_function(
        "document.querySelector('#connection').textContent === 'Online · 2 viewers'"
    )
    b.close()
    a.close()
    time.sleep(2)
    c = join()
    c.get_by_text("Direct", exact=True).wait_for(timeout=3000)
    assert c.locator("#player").is_hidden()


def test_fullscreen_fit(party):
    join, _ = party
    page = join()
    page.get_by_text("Direct", exact=True).click()
    playing(page, 0.5)
    video = page.locator("video")
    page.evaluate(
        """() => {
          window.rotations = [];
          screen.orientation.lock = async mode => rotations.push(mode);
          screen.orientation.unlock = () => rotations.push('unlock');
        }"""
    )
    for width, height in [(1920, 810), (390, 844), (800, 600), (844, 390)]:
        page.set_viewport_size({"width": width, "height": height})
        page.dblclick("video")
        page.wait_for_function("document.fullscreenElement?.id === 'screen'")
        page.wait_for_function(
            """() => {
              const r = document.querySelector('video').getBoundingClientRect();
              return r.x === 0 && r.y === 0 &&
                r.width === innerWidth && r.height === innerHeight;
            }""",
            timeout=3000,
        )
        for mode in ("contain", "cover", "fill"):
            assert video.evaluate("v => getComputedStyle(v).objectFit") == mode
            page.keyboard.press("a")
        page.keyboard.press("f")
        page.wait_for_function("!document.fullscreenElement")
        page.wait_for_function("rotations.at(-1) === 'unlock'")
        assert page.evaluate("rotations.splice(0)") == ["landscape", "unlock"]
    setting(page, "#fit", "cover")
    page.reload()
    playing(page, 0.5)
    assert video.evaluate("v => getComputedStyle(v).objectFit") == "cover"
    page.evaluate(
        """() => {
          document.querySelector('#screen').requestFullscreen =
            () => Promise.reject(new Error('Fullscreen unavailable'));
        }"""
    )
    page.click("#full")
    page.wait_for_selector("#screen.expanded")
    assert video.bounding_box() == {"x": 0, "y": 0, "width": 844, "height": 390}
    page.keyboard.press("Escape")
    page.wait_for_selector("#screen.expanded", state="detached")


def test_viewer_buffer(party, tmp_path):
    join, _ = party
    generate(tmp_path / "Buffered.mkv", duration=42)
    a, b = join(), join()
    a.click("#refresh")
    a.get_by_text("Buffered", exact=True).click()
    for page in (a, b):
        playing(page, 0.5)
        page.wait_for_function(
            """() => {
                const v = document.querySelector('video');
                for (let i = 0; i < v.buffered.length; i++) {
                    if (v.buffered.start(i) <= v.currentTime &&
                        v.buffered.end(i) - v.currentTime >= 24) return true;
                }
                return false;
            }""",
            timeout=15000,
        )
    # Block media refills, but leave the synchronization socket connected.
    blocked = []

    def block(route):
        blocked.append(route.request.url)
        route.abort("internetdisconnected")

    b.route("**/hls/**", block)
    a.keyboard.press("k")
    b.wait_for_function("document.querySelector('video').paused")
    start = position(b)
    a.keyboard.press("l")
    b.wait_for_function(
        "t => Math.abs(document.querySelector('video').currentTime-t)<0.2",
        arg=start + 10,
        timeout=3000,
    )
    a.keyboard.press("k")
    playing(b, start + 11)
    assert blocked
    assert abs(position(a) - position(b)) < 0.5


def test_hot_add(party, tmp_path):
    join, _ = party
    a, b = join(), join()
    a.get_by_text("Direct", exact=True).click()
    for page in (a, b):
        playing(page, 0.5)
    b.click("#back")
    b.fill("#search", "Incoming")
    folder = tmp_path / "New"
    folder.mkdir()
    (folder / "Incoming.mp4").write_bytes((tmp_path / "Direct.mp4").read_bytes())
    card = b.get_by_text("Incoming", exact=True)
    card.wait_for(timeout=8000)
    assert b.input_value("#search") == "Incoming"
    assert a.locator("#title").inner_text() == "Direct"
    assert position(a) > 2
    a.get_by_text("Incoming", exact=True).wait_for(state="attached", timeout=3000)
    card.click()
    for page in (a, b):
        page.locator("#title", has_text="Incoming").wait_for()
        playing(page, 0.5)


def test_embedded_ass(party, tmp_path):
    join, _ = party
    subprocess.run(
        [
            "ffmpeg",
            "-v",
            "error",
            "-i",
            tmp_path / "Direct.mp4",
            "-i",
            tmp_path / "Direct.ass",
            "-map",
            "0",
            "-map",
            "1",
            "-c",
            "copy",
            "-t",
            "23",
            tmp_path / "Styled.mkv",
        ],
        check=True,
    )
    page = join()
    page.click("#refresh")
    page.get_by_text("Styled", exact=True).click()
    playing(page, 1)
    page.keyboard.press("k")
    page.wait_for_function("document.querySelector('video').paused")
    setting(page, "#size", "150%")
    setting(page, "#subs", "0")
    page.wait_for_function(
        "document.querySelector('track')?.track.activeCues?.[0]?.text.includes('Watch')",
        timeout=7000,
    )
    assert page.evaluate("typeof window.SubtitlesOctopus") == "undefined"
    setting(page, "#styles", "styled")
    page.wait_for_function(
        """()=>{const c=document.querySelector('canvas');return c&&c.getContext('2d')?.getImageData(0,0,c.width,c.height).data.some(x=>x)}""",
        timeout=7000,
    )
    page.evaluate("window.dispatchEvent(new Event('resize'))")
    assert page.locator("canvas").evaluate(
        "c=>c.getContext('2d').getImageData(0,0,c.width,c.height).data.some(x=>x)"
    )
    assert (
        page.locator("canvas").bounding_box()["height"]
        <= page.locator("video").bounding_box()["height"]
    )
    page.click("#captions")
    page.evaluate("window.SubtitlesOctopus = undefined")
    page.click("#captions")
    page.wait_for_function(
        "document.querySelector('track')?.track.activeCues?.[0]?.text.includes('Watch')",
        timeout=7000,
    )
    assert page.input_value("#styles") == "plain"


def test_party(party):
    join, app = party
    a, b = join(), join()
    a.get_by_text("Direct", exact=True).click()
    for page in (a, b):
        playing(page, 1)
    setting(a, "#subs", "0")
    a.wait_for_function(
        "document.querySelector('track')?.track.activeCues?.[0]?.text.includes('Watch')",
        timeout=7000,
    )
    assert a.input_value("#styles") == "plain"
    a.click("#captions")
    assert a.input_value("#subs") == "-1"
    b.hover("video")
    b.click("#play")
    for page in (a, b):
        page.wait_for_function("document.querySelector('video').paused")
    a.locator("#seek").evaluate("s=>{s.value=9;s.dispatchEvent(new Event('change'))}")
    b.wait_for_function("Math.abs(document.querySelector('video').currentTime-9)<0.2")
    a.click("#play")
    c = join()
    playing(c, 9.2)
    time.sleep(0.6)
    assert abs(position(a) - position(c)) < 0.4
    setting(b, "#speed", "1.25")
    a.wait_for_function("document.querySelector('#speed').value==='1.25'")
    c.evaluate("window.socket.close()")
    c.wait_for_function(
        "document.querySelector('#connection').textContent.includes('Offline')"
    )
    c.wait_for_selector(".online")
    c.evaluate("document.querySelector('video').currentTime=1")
    c.wait_for_function("document.querySelector('video').currentTime>9")
    b.click("#back")
    b.get_by_text("Remux", exact=True).click()
    for page in (a, b, c):
        page.wait_for_function("document.querySelector('#title').textContent==='Remux'")
        playing(page, 1)
        assert "Video remux" in page.locator("#info").text_content()
    setting(b, "#audio", "1")
    setting(b, "#subs", "0")
    b.wait_for_function("document.querySelector('track')?.readyState===2")
    assert a.input_value("#audio") == "0" and a.input_value("#subs") == "-1"
    playing(b, 5)
    assert {k[2] for k in app.state.manager.cache if k[1] == "audio"} == {0, 1}
    for page in (a, b):
        assert page.locator("video").evaluate("v=>v.webkitAudioDecodedByteCount>0")
    a.click("#back")
    a.get_by_text("Transcode", exact=True).click()
    b.wait_for_function("document.querySelector('#title').textContent==='Transcode'")
    playing(b, 1)
    a.locator("#seek").evaluate("s=>{s.value=13;s.dispatchEvent(new Event('change'))}")
    playing(c, 14)
    playing(b, 14)
    assert abs(position(c) - position(b)) < 0.5
    assert app.state.manager.failed
