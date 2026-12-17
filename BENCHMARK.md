# Playback benchmark

Install the development dependencies from README. Create one synthetic input:

```sh
ffmpeg -f lavfi -i testsrc2=size=1920x1080:rate=24 -f lavfi -i sine \
  -t 45 -c:v libx264 -g 48 -pix_fmt yuv420p -c:a aac sample.mp4
python tools/benchmark.py sample.mp4 --seconds 20
```

The utility launches a fresh loopback server per case and opens one, two
and four Chromium contexts. It overrides only the browser's format decision
to compare the same source in direct, remux, CPU, CPU decode + GPU encode,
and GPU decode + GPU encode modes. Inspect `last_segment.pipeline` to detect
any fallback. `--modes cpu gpu --viewers 2` restricts the matrix.

Record the printed platform, FFmpeg probe report, source stream metadata,
browser version and driver versions (`vainfo`, distro package manager or
`nvidia-smi`). Compare the same machine, sample, power mode and worker count.
Output preserves resolution/rate. CPU uses libx264 veryfast CRF 21, VAAPI
QP 23, QSV global quality 23, NVENC CQ 22; these are not equal-quality metrics.
Other encoders target 6 Mb/s. Repeat runs and use the median.

First-frame times include the click and network startup, via
`requestVideoFrameCallback`. Spread samples compensate for sequential reads
at 1× speed. RSS includes the Python server/runner and observed FFmpeg
children, excluding Chromium. CPU seconds and process peaks are sampled
approximately every 150 ms and can miss short jobs. Divide sampled CPU
seconds by elapsed seconds and multiply by 100 for approximate single-core
percentage. FFmpeg's last segment reports speed, fps and estimated bitrate
where available (short jobs may report zero fps). The segment cache uses
RAM. `null` indicates unavailable data. For GPU engine utilization record
`intel_gpu_top`, `amdgpu_top` or `nvidia-smi dmon -s u` separately when
available; the utility does not infer it from encoder selection.

## Local smoke measurements

One six-second run per case, Linux 7.3.8 CachyOS, i5-10310U / Comet Lake
UHD, Intel media driver 26.3.5, libva 2.24.1, FFmpeg 9.1, headless Chromium
160.0.8195.19. The generator above used 640×360, 25 seconds and `-threads 3`
for x264. H.264 High 8-bit 24 fps, AAC LC mono 44.1 kHz, 803 kb/s input.
GPU cases used VAAPI, with CPU decode for `gpu-encode` and GPU frames for
`gpu`. These brief local runs include startup and possible concurrent work,
not sustained performance over a physical network.

| Mode | Viewers | Last viewer first frame ms | Peak spread ms | Peak MiB | Peak FFmpeg | CPU s | Last speed | Video kb/s |
|---|---:|---:|---:|---:|---:|---:|---:|---:|
| direct | 1 | 333 | — | 138.4 | 1 | 0.5 | — | — |
| direct | 2 | 270 | 50 | 67.0 | 0 | 0 | — | — |
| direct | 4 | 519 | 311 | 68.7 | 0 | 0 | — | — |
| remux | 1 | 1218 | — | 143.2 | 2 | 3.13 | — | — |
| remux | 2 | 1438 | 36 | 123.6 | 2 | 2.53 | — | — |
| remux | 4 | 1776 | 56 | 128.0 | 2 | 3.4 | — | — |
| cpu | 1 | 1595 | — | 182.6 | 3 | 13.77 | 5.39x | 816 |
| cpu | 2 | 1589 | 32 | 182.6 | 2 | 13.69 | 5.25x | 816 |
| cpu | 4 | 2088 | 62 | 169.4 | 2 | 12.48 | 4.83x | 807 |
| gpu-encode | 1 | 1096 | — | 175.8 | 3 | 6.37 | 10.6x | 932 |
| gpu-encode | 2 | 1084 | 36 | 185.4 | 2 | 6.33 | 9.83x | 932 |
| gpu-encode | 4 | 2310 | 28 | 205.5 | 2 | 6.2 | 8.45x | 921 |
| gpu | 1 | 1517 | — | 157.4 | 3 | 5.83 | 7.38x | 929 |
| gpu | 2 | 1301 | 36 | 184.3 | 2 | 5.38 | 10.2x | 929 |
| gpu | 4 | 2238 | 56 | 177.9 | 2 | 4.26 | 7.5x | 918 |

FFmpeg counts include the thumbnail worker. No segment files were written.
GPU utilization and usable FFmpeg fps measurements were unavailable.
Direct playback with four viewers exceeded the 250 ms target at peak.
