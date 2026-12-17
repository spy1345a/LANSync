# LANSync

LANSync serves a local directory to one shared watch party. The server serializes
commands against a monotonic clock. Browsers choose direct playback or seekable
HLS, with separate audio and video requests sharing a bounded segment cache.
Hardware decoding and encoding are probed independently; a failed segment can
be retried at the same timestamp with fewer hardware stages.

## Install

Use Python 3.11+ and an FFmpeg build with `ffprobe`, `libx264` and `aac` on
`PATH`. No Node, database, account, or internet connection is needed to run it.

| Platform | System packages |
|---|---|
| Arch / CachyOS | `sudo pacman -S python python-pipx ffmpeg` |
| Debian / Ubuntu | `sudo apt install python3 python3-venv pipx ffmpeg` |
| Fedora | `sudo dnf install python3 pipx ffmpeg-free`; if H.264 is missing, enable RPM Fusion and use its full `ffmpeg` package |
| macOS | `brew install python pipx ffmpeg` |
| Windows | `winget install Python.Python.3.12` and `winget install Gyan.FFmpeg`; reopen the terminal |

**Package name:** PyPI's `lansync` is an unrelated file-sharing tool. This
project builds `lansync-video` and installs the `lansync` command. Before a
release, install a built wheel (substitute its actual location) or use
`python -m pip install .` inside a virtual environment in this source tree.

```sh
pipx install ./dist/lansync_video-0.1.0-py3-none-any.whl
# Alternatively, in a virtual environment:
python -m pip install ./dist/lansync_video-0.1.0-py3-none-any.whl
```

After publication, use `pip install lansync-video`, `pipx install lansync-video`,
`uv tool install lansync-video`, or `uvx --from lansync-video lansync`.

## Watch

```sh
cd ~/Videos
lansync
# Other examples
lansync --dir "./Family movies" --port 9000
python -m lansync --file "./Episode 1.mkv"
lansync --host 127.0.0.1 --hwaccel cpu --max-transcodes 1
lansync --list-hwaccel
lansync --hwaccel vaapi --gpu-device /dev/dri/renderD128
lansync --help
```

Share the server address for the interface viewers can reach (Wi-Fi,
Ethernet, WireGuard, Tailscale, etc.). Port 8000 is the default for HTTP and
WebSockets. The list shows assigned addresses, not tested firewall routes.
`--host` limits the listening interface. Use only on a trusted private
network: there is **no login**, everyone can control playback and receive the
media, and HTTP itself is unencrypted. Use a private VPN across networks.
Stop with Ctrl+C. Media files are read only; viewers can save received data.

Choose a card to start for everyone. Some browsers require **Join Playback**
before allowing sound. **Library** keeps the current movie running. **Refresh**
rescans the server; refresh other open libraries to see newly added files.
The playlist follows natural filename order. Space toggles playback, arrows
seek five seconds or change local volume, F toggles fullscreen, M mutes,
and C toggles subtitles. Speed and seeking are shared; audio, subtitles,
volume and fullscreen are local.

Matching subtitle files such as `Film.en.srt`, `Film.ass` and `Film.vtt` are
included alongside `Film.mkv`, also in single-file mode. SRT and other
convertible text use WebVTT. ASS/SSA use the bundled libass worker with
attached TTF/OTF fonts and a Latin fallback. Missing glyphs need a suitable
attached font. Color is a WebVTT setting; ASS size scales the rendered canvas.
PGS and DVD subtitles use per-viewer FFmpeg overlay, including `.sup` and
paired `.idx`/`.sub` where the demuxer supports them. Bitmap timing and style
are fixed. Sparse bitmap tracks or seeks into an active cue may miss that
cue until the next subtitle packet. Unsupported conversions show an error.

## Acceleration and troubleshooting

`auto` checks devices and runs short synthetic H.264, HEVC, VP9 and AV1
tests, independently verifying encode and decode. `--list-hwaccel` shows
diagnostics; a dash means unverified or unavailable. A small 8-bit test
doesn't certify every resolution, profile, filter or session count. Open
**Stream information** to see the browser decision and the most recent
successful video pipeline. Direct playback and stream copy need no server
video encoder. The browser controls its own hardware decoding.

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

Check read/write access to the render device as your ordinary account
(often the `render` group). `--hwaccel cpu` bypasses GPU probes. If playback
is slow, try a compatible source or lower `--max-transcodes` (default 2).
If startup fails, verify `ffmpeg -version`, `ffprobe -version`, paths, and
whether another server owns the port. Network access rules are never changed.

## Streaming and limits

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
* Segments are held in a 96 MiB memory LRU (48 MiB per output, 45-second
  job timeout); thumbnails have a separate 24 MiB cache. No segment files
  are written. There are 16 queue slots beyond active jobs. Abandoned jobs
  have two seconds of grace. Metadata, cue extraction and indexing have
  separate worker limits. Probes use a temporary directory during startup.
* WebSocket revisions and monotonic timestamps define playback. The client
  samples round trips every 2.5 seconds; drift thresholds in `player.js`
  default to 100 ms for gradual adjustment and 500 ms for seeking.
  Buffering over 1.2 seconds can pause the group for up to 12 seconds,
  with a 10-second cooldown. Tab suspension, autoplay restrictions and
  unstable connections can increase drift. This is not frame-locked playback.

## Development and release

```sh
python -m pip install -e '.[test]' build
playwright install chromium --only-shell
pytest -rs
ruff check src tests tools
python -m build
```

Tests create synthetic media only. Hardware integration tests skip when
runtime probes fail. See [BENCHMARK.md](BENCHMARK.md) for measurements.
The wheel includes all frontend assets and notices; see `THIRD_PARTY_LICENSES`.
LANSync is licensed under the [BSD 3-Clause License](LICENSE). Bundled
third-party assets retain their respective licenses.

Before releasing, verify PyPI ownership or availability of **lansync-video**.
In GitHub **Settings → Environments → pypi**, add an environment secret
named `PYPI_API_TOKEN` containing the full PyPI API token (including `pypi-`).
For unattended releases, the `pypi` environment must allow version tags and
have no required reviewers.

Only pushes to `main` run branch CI. To publish, tag a commit on `main`
with `vMAJOR.MINOR.PATCH` matching the version in `pyproject.toml`:

```sh
git switch main
git tag v0.1.0
git push --atomic origin main refs/tags/v0.1.0
```

A new version tag automatically runs tests, builds and checks the wheel and
sdist, then publishes both to PyPI. Only the publish job receives the token.
Tags on commits outside `main` stop at the branch check. Ordinary branch
pushes never publish.
