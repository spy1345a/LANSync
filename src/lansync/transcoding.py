from .process import FF, LOCAL


def command(m, mode, audio, burn, start, end, plan):
    info = m.meta
    before, after = plan.args(info["codec"])
    args = [*FF, "-progress", "pipe:2", "-nostats", "-threads", "3"]
    if mode == "encode":
        args += before
    # MPEG-TS uses one common presentation clock across independent invocations.
    # Leave headroom for reordered frames and AAC encoder delay.
    offset = start + 1
    seek = start
    if mode == "audio":
        seek = max(0, start - 1)
    args += ["-ss", f"{seek:.6f}", *LOCAL, "-i", m.path]
    if mode == "audio":
        track = info["audio"][audio]
        args += ["-ss", str(start - seek), "-map", f"0:{track['index']}", "-vn"]
        if track["codec"] == "aac" and track["channels"] <= 2:
            args += ["-c:a", "copy"]
        else:
            args += ["-ac", "2", "-c:a", "aac", "-b:a", "160k"]
    else:
        stream = f"0:{info['video']}"
        if burn >= 0:
            sub = info["subtitles"][burn]
            idx = f"0:{sub['index']}"
            if "external" in sub:
                path = m.sidecars[sub["external"]]
                # Seeking a raw PGS stream can discard the palette and object
                # packets at the seek point. Shift its clock instead. FFmpeg
                # otherwise treats the first presentation timestamp as zero.
                first = 0
                if path.suffix.lower() == ".sup":
                    with path.open("rb") as stream_file:
                        header = stream_file.read(6)
                    if header.startswith(b"PG"):
                        first = int.from_bytes(header[2:6], "big") / 90000
                args += ["-itsoffset", str(first - start), *LOCAL, "-i", path]
                idx = "1:0"
            graph = f"[{stream}][{idx}]overlay=eof_action=pass"
            if "-vf" in after:
                i = after.index("-vf")
                graph += "," + after[i + 1]
                del after[i : i + 2]
            args += ["-filter_complex", graph + "[out]"]
            stream = "[out]"
        args += ["-map", stream, "-an"]
        if mode == "copy":
            # Demuxers can seek to the preceding GOP. Drop preroll and reordered
            # packets outside the presentation interval without decoding frames.
            window = (
                f"noise=drop='lt(pts*tb,-0.001)+gte(pts*tb,{end - start - 0.001:.6f})'"
            )
            args += [
                "-c:v",
                "copy",
                "-bsf:v",
                window + "," + info["codec"] + "_mp4toannexb",
            ]
        else:
            args += after
    return [
        *args,
        "-t",
        f"{end - start:.6f}",
        "-muxdelay",
        "0",
        "-output_ts_offset",
        str(offset),
        "-f",
        "mpegts",
        "-",
    ]
