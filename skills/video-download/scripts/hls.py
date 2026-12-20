"""Resolve a clear VOD variant and rebuild playlists using only our local filenames."""

import math
import re
from pathlib import Path
from urllib.parse import urljoin, urlsplit


def attributes(line):
    raw = line.partition(":")[2]
    pairs = re.findall(r'([A-Z0-9-]+)=("[^"]*"|[^,]*)', raw)
    return {key: value.strip('"') for key, value in pairs}


def read(fetch, url):
    base, text = fetch.text(url)
    lines = [line.strip() for line in text.splitlines() if line.strip()]
    if not lines or lines[0] != "#EXTM3U":
        raise RuntimeError("页面返回的内容不是 HLS 清单。")
    for line in lines:
        if line.startswith(("#EXT-X-KEY:", "#EXT-X-SESSION-KEY:")):
            if attributes(line).get("METHOD") != "NONE":
                raise RuntimeError("不下载加密的 HLS，不请求密钥。")
        if line.startswith(("#EXT-X-GAP", "#EXT-X-SKIP", "#EXT-X-I-FRAMES-ONLY")):
            raise RuntimeError("清单有缺片或只包含关键帧。")
    return base, lines


def byte_range(value, previous, url):
    if not value:
        return None
    length, _, start = value.partition("@")
    if not start:
        if not previous or previous[0] != url:
            raise RuntimeError("无法确定 HLS 分片的起始位置。")
        start = previous[1] + 1
    if int(start) < 0 or int(length) <= 0:
        raise RuntimeError("HLS 字节范围无效。")
    return int(start), int(start) + int(length) - 1


def track(fetch, folder, prefix, base, lines):
    if "#EXT-X-ENDLIST" not in lines:
        raise RuntimeError("仅支持已结束的 HLS 点播，未找到 ENDLIST。")
    plan, local = [], []
    previous = pending_range = duration = None
    fragmented = False
    seconds = longest = 0.0
    for line in lines:
        if line.startswith("#EXTINF:"):
            if duration is not None:
                raise RuntimeError("HLS 有缺失分片。")
            duration = float(line.split(":", 1)[1].split(",")[0])
            if not math.isfinite(duration) or duration <= 0:
                raise RuntimeError("分片时长无效。")
        elif line.startswith("#EXT-X-BYTERANGE:"):
            pending_range = line.partition(":")[2]
        elif line == "#EXT-X-DISCONTINUITY":
            local.append(line)
        elif line.startswith("#EXT-X-MAP:"):
            attrs = attributes(line)
            url = urljoin(base, attrs["URI"])
            name = f"{prefix}-{len(plan)}.mp4"
            plan.append((url, name, byte_range(attrs.get("BYTERANGE"), None, url)))
            local.append(f'#EXT-X-MAP:URI="{name}"')
            fragmented = True
        elif not line.startswith("#"):
            if duration is None:
                raise RuntimeError("分片缺少时长信息。")
            url = urljoin(base, line)
            span = byte_range(pending_range, previous, url)
            previous = (url, span[1]) if span else None
            suffix = ".m4s" if fragmented else ".ts"
            if not fragmented and urlsplit(url).path.lower().endswith(".aac"):
                suffix = ".aac"
            name = f"{prefix}-{len(plan)}{suffix}"
            plan.append((url, name, span))
            local.extend([f"#EXTINF:{duration:.6f},", name])
            seconds += duration
            longest = max(duration, longest)
            pending_range = duration = None
    if not seconds or duration is not None or pending_range is not None:
        raise RuntimeError("HLS 清单为空或不完整。")
    for index, (url, name, span) in enumerate(plan, 1):
        try:
            fetch.save(url, folder / name, span)
        except RuntimeError as error:
            raise RuntimeError(f"HLS {prefix} 第 {index}/{len(plan)} 个文件失败。{error}") from None
    playlist = folder / f"{prefix}.m3u8"
    header = ["#EXTM3U", "#EXT-X-VERSION:7", f"#EXT-X-TARGETDURATION:{math.ceil(longest)}"]
    playlist.write_text("\n".join([*header, *local, "#EXT-X-ENDLIST", ""]), encoding="utf-8")
    return playlist, seconds


def download_hls(fetch, url: str, folder: Path):
    base, lines = read(fetch, url)
    audio = None
    variants = [
        (attributes(line), lines[i + 1])
        for i, line in enumerate(lines[:-1])
        if line.startswith("#EXT-X-STREAM-INF:") and not lines[i + 1].startswith("#")
    ]
    if variants:
        best, uri = max(variants, key=lambda pair: int(pair[0].get("BANDWIDTH", 0)))
        if "AUDIO" in best:
            tracks = [attributes(s) for s in lines if s.startswith("#EXT-X-MEDIA:")]
            matching = [
                t for t in tracks if t.get("TYPE") == "AUDIO" and t.get("GROUP-ID") == best["AUDIO"]
            ]
            if not matching:
                raise RuntimeError("主清单引用的音频组不存在。")
            selected = max(matching, key=lambda t: t.get("DEFAULT") == "YES")
            if selected.get("URI"):
                audio = read(fetch, urljoin(base, selected["URI"]))
        base, lines = read(fetch, urljoin(base, uri))
    video, seconds = track(fetch, folder, "video", base, lines)
    paths = [video]
    if audio:
        paths.append(track(fetch, folder, "audio", *audio)[0])
    return paths, seconds
