# LANSync

[![PyPI](https://img.shields.io/pypi/v/lansync-video?label=PyPI)](https://pypi.org/project/lansync-video/)
[![Python 3.11+](https://img.shields.io/badge/Python-3.11%2B-3776AB)](https://www.python.org/downloads/)
[![CI](https://github.com/spy1345a/LANSync/actions/workflows/ci.yml/badge.svg?branch=main)](https://github.com/spy1345a/LANSync/actions/workflows/ci.yml)
[![License: BSD 3-Clause](https://img.shields.io/badge/license-BSD--3--Clause-blue.svg)](https://github.com/spy1345a/LANSync/blob/main/LICENSE)

**Watch local videos together in your browser.** Run one command in your video
folder and share a link over Wi-Fi, Ethernet, or a private VPN. Everyone can
pause, seek, or pick the next video. Each viewer chooses their own audio and
subtitles.

> [!IMPORTANT]
> **Use LANSync only on your own device or on trusted private networks.**
> HTTPS encrypts video and playback commands by default, but LANSync has no
> login. Anyone who can reach the server can control playback and save the
> media they receive. Do not expose the server directly to the public internet.
> For remote viewing, use a private VPN such as WireGuard or Tailscale.

[Quick start](#quick-start) · [Installation](#installation) · [Playback](#playback) · [Hardware acceleration](#hardware-acceleration) · [CLI options](#cli-options)

## Quick start

On the computer with the videos, install [Python 3.11+ and FFmpeg](#installation), then run:

```sh
pipx install lansync-video
cd ~/Videos
lansync
```

1. **Open the library.** Visit [https://localhost:8000](https://localhost:8000) on the server. Expect a [self-signed certificate warning](#https-and-certificates).
2. **Invite viewers.** Share the LAN or VPN URL printed in the terminal. Other viewers only need a browser.
3. **Pick a video.** Select a thumbnail to start playback for everyone. If the browser blocks autoplay, click **Join Playback**.

Press <kbd>Ctrl</kbd> + <kbd>C</kbd> in the terminal to stop the server.

## HTTPS and certificates

`lansync` starts HTTPS and secure WebSockets (`wss://`) on the same port.
It generates a self-signed certificate locally, with no separate setup or
internet connection. Use the exact `https://` URL printed for your network.

**On first connection**, browsers normally warn that the certificate is
not trusted. Open the certificate details and compare its SHA-256 fingerprint
with the one printed in the server terminal. Only accept an exception for
this site if they match. Each viewer may need to do this separately.

The certificate covers `localhost`, both loopback addresses, and the IPs
listed at startup for the selected interface family. The default bind covers
IPv4 LAN and VPN addresses. Use `--host ::` for IPv6 or `--host ADDRESS` for
a specific address. Restart LANSync after joining a new network or changing
IP addresses so it can detect them.

LANSync reuses `~/.lansync/server.pem` in your home directory. **Keep this
file private**: it contains the private key as well as the certificate.
At startup, LANSync replaces the certificate if a required address is missing
or it expires within seven days. Verify the new fingerprint after renewal.

To explicitly disable encryption for this run, use:

```sh
lansync --https false
```

This serves plain HTTP and WebSockets (`ws://`) instead. Use the printed
`http://` links. LANSync never falls back to HTTP automatically.

## Installation

LANSync runs offline after installation. The dark-mode player, HLS.js, subtitle
renderer, and fallback font ship with the package. No account, database,
Node.js runtime, or external media service is required.

### 1. Install the system dependencies

Use Python 3.11 or later. Choose an FFmpeg build with `libx264` and `aac`,
and make sure both `ffmpeg` and `ffprobe` are on your `PATH`.

| Platform | System packages |
|---|---|
| Arch / CachyOS | `sudo pacman -S python python-pipx ffmpeg` |
| Debian / Ubuntu | `sudo apt install python3 python3-venv pipx ffmpeg` |
| Fedora | `sudo dnf install python3 pipx ffmpeg-free`; if H.264 is missing, enable RPM Fusion and use its full `ffmpeg` package |
| macOS | `brew install python pipx ffmpeg` |
| Windows | `winget install Python.Python.3.12` and `winget install Gyan.FFmpeg`; reopen the terminal and use the pip command below |

### 2. Choose an installation method

The [PyPI package](https://pypi.org/project/lansync-video/) is **`lansync-video`**.
The command it installs is **`lansync`**. The package named `lansync` on PyPI
belongs to a different project.

| Method | Command |
|---|---|
| pipx · isolated CLI install | `pipx install lansync-video` |
| pip · current Python environment | `python -m pip install lansync-video` |
| uv · isolated CLI install | `uv tool install lansync-video` |
| uvx · run without a permanent install | `uvx --from lansync-video lansync` |

If your shell can’t find the command after a pipx install, run `pipx ensurepath`
and reopen the terminal. With pip, you can also run `python -m lansync`.

## Playback

### Choose what to share

By default, LANSync scans the current folder and its subfolders. It generates
thumbnails and reads media metadata without changing the original files.

```sh
# Share a folder on a different port
lansync --dir "./Family movies" --port 9000

# Share just one video
lansync --file "./Episode 1.mkv"

# Test on this computer only, using the CPU
lansync --host 127.0.0.1 --hwaccel cpu --max-transcodes 1
```

Use **Library** to browse while the video keeps playing. Drop a video into
the shared folder or a subfolder and it appears for everyone after a few
seconds, without restarting LANSync or interrupting playback. LANSync checks
every two seconds and waits for new files to stay unchanged across two scans.
**Refresh** rescans immediately. `--file` still shares only the selected file.
Previous and next follow natural filename
order, so `Episode 2` comes before `Episode 10`.

### Shared and personal controls

| Everyone shares | Each viewer controls |
|---|---|
| Current video, previous and next | Audio language and track |
| Play, pause and seek position | Subtitle track, timing and appearance |
| Playback speed | Volume, mute and fullscreen |

Late arrivals join at the current position. If a viewer starts buffering,
LANSync can briefly pause the group and resume when everyone is ready.
Background tabs do not request group pauses. Leaving the page releases
that viewer's buffering hold. If everyone leaves, LANSync keeps the session
for 15 seconds for quick reconnects, then clears the selected video.

Each HLS.js player aims to keep **24 seconds of video ahead** on the viewer's
device. Playback starts without waiting for the buffer to fill. The browser
fetches more segments as you watch, while WebSocket messages keep playback
in sync. Direct files and native HLS use the browser's own buffering policy.
Check **Stream information → Buffered ahead** for the actual amount available.
High bitrates, device memory limits and network speed can reduce it.

Move the pointer or tap the video to reveal the controls. Double-click the
video for fullscreen. If the browser blocks fullscreen, the player fills
the browser window instead. Use **Settings** (gear) to change playback speed,
choose audio and subtitle tracks, or adjust subtitle timing and appearance.

**Settings → Video fit** is saved on your device. **Fit** shows the whole
frame at its original proportions, with black bars if needed. **Fill** crops
the edges to cover the display. **Stretch** covers the display without
cropping but can distort the picture.

### Keyboard shortcuts

| Key | Action | Applies to |
|---|---|---|
| <kbd>Space</kbd> / <kbd>K</kbd> | Play or pause | Everyone |
| <kbd>J</kbd> / <kbd>L</kbd> | Seek backward or forward 10 seconds | Everyone |
| <kbd>←</kbd> / <kbd>→</kbd> | Seek backward or forward 5 seconds | Everyone |
| <kbd>↑</kbd> / <kbd>↓</kbd> | Raise or lower volume | You |
| <kbd>M</kbd> | Mute or unmute | You |
| <kbd>F</kbd> | Toggle fullscreen | You |
| <kbd>A</kbd> | Cycle Fit, Fill and Stretch | You |
| <kbd>C</kbd> | Toggle subtitles | You |

### Subtitles

Select an embedded track in the player, or place matching subtitle files
next to the video. This works with `--file` too.

```text
Videos/
├── Film.mkv
├── Film.en.srt
├── Film.ja.ass
└── Film.vtt
```

| Format | How it appears |
|---|---|
| SRT and WebVTT | Browser-rendered text with adjustable size, color, and timing. |
| ASS and SSA | LANSync converts the selected track to temporary WebVTT captions by default. The original files stay untouched. Choose **Settings → ASS styles → Original** for libass styling and attached fonts. If that renderer fails, LANSync switches back to plain text. |
| PGS and VobSub | FFmpeg overlays bitmaps for the viewer who selected them. Supports `.sup` and paired `.idx`/`.sub` where FFmpeg can read them. |

Original ASS styling detects embedded TTF, OTF, TTC, OTC, WOFF and WOFF2
fonts by codec, MIME type or filename. Large fonts use temporary storage.
If a font cannot be extracted, LANSync substitutes its bundled Latin font.
For missing glyphs, try **Plain text** to use your browser's system fonts.
Bitmap timing and styling are fixed, and seeking into a
bitmap cue can leave it hidden until the next subtitle packet.

## Hardware acceleration

Leave `--hwaccel` on `auto` for normal use. LANSync prefers direct playback,
then repackages compatible video without re-encoding it. If conversion is
necessary, it tries verified GPU capabilities and falls back to the CPU.

```sh
# See which codecs the server can decode and encode
lansync --list-hwaccel

# Select a specific Linux render device
lansync --hwaccel vaapi --gpu-device /dev/dri/renderD128
```

`auto` checks devices and runs short synthetic H.264, HEVC, VP9 and AV1
tests, independently verifying encode and decode. `--list-hwaccel` shows
diagnostics; a dash means unverified or unavailable. A small 8-bit test
doesn't certify every resolution, profile, filter or session count. Open
**Stream information** to see the browser decision and the most recent
successful video pipeline. Direct playback and stream copy need no server
video encoder. The browser controls its own hardware decoding.

<details>
<summary><strong>GPU setup by platform</strong></summary>

* **Intel Linux:** use `intel-media-driver` (Debian: `intel-media-va-driver`)
  or the legacy i965 driver for older chips. Check `vainfo` and access to
  `/dev/dri/renderD*`. Try `--hwaccel vaapi` or install the appropriate
  oneVPL/Media SDK runtime and try `--hwaccel qsv`.
* **AMD Linux:** install Mesa VA-API support (`mesa-va-drivers` on Debian)
  and use VAAPI. Distro codec restrictions can disable H.264. AMF needs an
  FFmpeg build and driver with AMF support.
* **NVIDIA:** use a compatible driver and CUDA/NVENC-enabled FFmpeg build.
  Check `nvidia-smi`, then `--hwaccel nvenc --gpu-device 0` for the first
  GPU. No CUDA toolkit is needed for VAAPI or QSV.
* **Windows:** install the vendor's current graphics driver. QSV, NVENC,
  AMF, D3D11VA and DXVA2 depend on the FFmpeg build. **macOS:** use
  `--hwaccel videotoolbox`. ARM Linux can try `--hwaccel v4l2m2m`.
  Explicit device routing is supported for VAAPI/QSV and NVIDIA; other
  backends use driver defaults. Non-Intel platforms require local validation.

</details>

<details>
<summary><strong>Troubleshooting</strong></summary>

| Problem | What to check |
|---|---|
| The server won’t start | Run `ffmpeg -version` and `ffprobe -version`. Check the media path and try `--port 9000` if the default port is busy. |
| Browser shows a certificate warning | [Verify the fingerprint](#https-and-certificates) against the server terminal. If it differs, check the URL and do not proceed. |
| Other viewers can’t connect | Share the LAN or VPN address, not `localhost`. Check the route and firewall. LANSync lists interface addresses but doesn’t change network rules. |
| The GPU isn’t detected | Run `lansync --list-hwaccel`. On Linux, check your account’s read/write access to the render device, often through the `render` group. |
| Playback stutters | Open **Stream information** to check the active pipeline. Try `--max-transcodes 1` to reduce contention or `--hwaccel cpu` to isolate driver issues. |

</details>

<details>
<summary><strong>How streaming, caching, and synchronization work</strong></summary>

* Direct files use HTTP Range. Browser type tests and MediaCapabilities guide
  selection. HLS uses local HLS.js or native HLS. H.264/HEVC can be remuxed
  at source keyframes; first remux may require a full packet-index scan
  (60-second limit). Other non-direct combinations use H.264. Multiple
  tracks use separate audio playlists, copying stereo AAC or converting to
  AAC stereo. This is a single-quality VOD stream, not adaptive bitrate.
* Four-second on-demand transcodes share jobs by revision, stream kind,
  track, bitmap overlay and timeline index. Resolution, profile policy and
  hardware selection are fixed per server. Retries use the same presentation
  interval, preferring mixed hardware/software before CPU. Failed plans are
  suppressed for five minutes. A failed direct or remux session can retry
  as H.264. Browser/driver support, unusual timestamps, HDR, extremely long
  GOPs and files without a usable duration can limit playback.
* High-bitrate remuxes target shorter segments at available keyframes.
  Small segments share a 96 MiB memory cache. At 16 MiB, a segment spills
  to a temporary file and is served in 256 KiB chunks. The file cache holds
  up to 512 MiB; larger segments bypass it. Active transfers keep their files
  until the last reader finishes. LANSync uses Python's system temporary
  directory on all platforms. To choose a disk-backed folder, set `TEMP` on
  Windows or `TMPDIR` on Linux/macOS before starting LANSync.
  Each job has a 45-second timeout and a safety limit of 1 GiB for video or
  48 MiB for audio. Thumbnails have a separate 24 MiB cache.
  There are 16 queue slots beyond active jobs. Abandoned jobs
  have two seconds of grace. Metadata, cue extraction and indexing have
  separate worker limits. Probes use a temporary directory during startup.
* WebSocket revisions and monotonic timestamps define playback. The client
  samples round trips every 2.5 seconds; drift thresholds in `player.js`
  default to 100 ms for gradual adjustment and 500 ms for seeking.
  After playback starts, buffering over 1.2 seconds can pause the group for
  up to four seconds, with a shared 10-second cooldown. Reconnecting the same
  page replaces its previous socket. Tab suspension, autoplay restrictions and
  unstable connections can increase drift. This is not frame-locked playback.

</details>

## Development

```sh
python -m pip install -e '.[test]' build
playwright install chromium --only-shell
pytest -rs
ruff check src tests tools
python -m build
```

Tests create synthetic media only. Hardware integration tests skip when
runtime probes fail. See the [benchmarks](https://github.com/spy1345a/LANSync/blob/main/BENCHMARK.md) for measurements.
The wheel includes all frontend assets and [third-party notices](https://github.com/spy1345a/LANSync/blob/main/THIRD_PARTY_LICENSES).
LANSync is licensed under the [BSD 3-Clause License](https://github.com/spy1345a/LANSync/blob/main/LICENSE). Bundled
third-party assets retain their respective licenses.

<details>
<summary><strong>Publishing a release</strong></summary>

In GitHub **Settings → Secrets and variables → Actions**, add a repository
secret named `PYPI_API_TOKEN` containing the full PyPI API token (including
`pypi-`). Publishing runs without a GitHub environment or manual approval.

Only pushes to `main` run branch CI. To publish, tag a commit on `main`
with `vMAJOR.MINOR.PATCH` matching the version in `pyproject.toml`:

```sh
git switch main
version=$(python -c 'import tomllib; print(tomllib.load(open("pyproject.toml", "rb"))["project"]["version"])')
git tag "v$version"
git push --atomic origin main "refs/tags/v$version"
```

Push `main` and the tag together as shown above. GitHub creates two runs,
but the branch run detects the tag and skips the duplicate tests. The tag
run tests Python 3.11 and 3.13 one at a time. Both must pass before
**Publish to PyPI** checks the commit is on `main`, builds the distributions,
and verifies the installed CLI version matches the tag. Only the upload job
uses the token. Untagged pushes to `main` run tests without publishing.

</details>

## CLI options

Run `lansync` without arguments to share the current folder on port `8000`.
Use either `--dir` or `--file`, never both. Paths can be relative or absolute.

| Option | Default | What it does |
|---|---|---|
| `--dir PATH` | Current directory | Scan a folder and its subfolders for videos. |
| `--file PATH` | — | Share one video and its matching subtitles. |
| `--host ADDRESS` | `0.0.0.0` | Choose the address to listen on. The default listens on all IPv4 interfaces. Use `127.0.0.1` for local access only. |
| `--port PORT` | `8000` | Set the shared web and WebSocket port, from `1` to `65535`. |
| `--https true\|false` | `true` | Use automatic self-signed HTTPS and WSS. Set `--https false` for unencrypted HTTP and WS. |
| `--hwaccel BACKEND` | `auto` | Detect hardware automatically, force `cpu`, or request `vaapi`, `qsv`, `nvenc`, `amf`, `videotoolbox`, `d3d11va`, `dxva2`, or `v4l2m2m`. |
| `--gpu-device DEVICE` | `auto` | Select a GPU by DRM render path for VAAPI/QSV or by index for NVIDIA, such as `/dev/dri/renderD128` or `0`. |
| `--max-transcodes N` | `2` | Limit concurrent streaming segment jobs. Set a positive integer. |
| `--list-hwaccel` | — | Test hardware decoding and encoding, print the results, and exit. |
| `--version` | — | Print the installed LANSync version and exit. |
| `-h`, `--help` | — | Show usage instructions and all available options, then exit. |

## AI disclosure

LANSync was built entirely with AI. The code and documentation may contain
errors, and automated tests may miss security issues. Use LANSync only on
trusted networks and share only files you want others on that network to see.
