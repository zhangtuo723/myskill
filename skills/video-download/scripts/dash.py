"""Assemble clear, single-period DASH VOD tracks in a private work directory."""

import math
import re
import shutil
import xml.etree.ElementTree as ET
from pathlib import Path
from urllib.parse import urljoin


def _duration(value):
    if value is None:
        return None
    match = re.fullmatch(r"PT(?:(\d+)H)?(?:(\d+)M)?(?:(\d+(?:\.\d+)?)S)?", value)
    if not match:
        raise ValueError
    hours, minutes, seconds = map(float, match.groups("0"))
    duration = hours * 3600 + minutes * 60 + seconds
    if not math.isfinite(duration) or duration <= 0:
        raise ValueError
    return duration


def _times(attrs, timeline, seconds):
    scale = int(attrs.get("timescale", "1"))
    offset = int(attrs.get("presentationTimeOffset", "0"))
    if scale <= 0:
        raise ValueError
    if timeline is None:
        timeline = [ET.Element("S", d=attrs["duration"], r="-1")]
        offset = 0
    if len(timeline) == 0:
        raise ValueError
    current = total = 0
    for index, item in enumerate(timeline):
        current = int(item.get("t", current))
        length = int(item.attrib["d"])
        repeat = int(item.get("r", "0"))
        if length <= 0 or repeat < -1 or item.tag != "S":
            raise ValueError
        if repeat == -1:
            if index + 1 < len(timeline):
                end = int(timeline[index + 1].attrib["t"])
            elif seconds is not None:
                end = offset + math.ceil(seconds * scale - 1e-8)
            else:
                raise ValueError
            count = (end - current + length - 1) // length
        else:
            count = repeat + 1
        total += count
        if count <= 0 or total > 100_000:
            raise ValueError
        for _ in range(count):
            yield current
            current += length


def _track(fetch, url, path, parents, seconds):
    attrs = {}
    timeline = None
    for node in parents:
        if node.find("SegmentList") is not None:
            raise RuntimeError("暂不支持 DASH SegmentList。")
        url = urljoin(url, node.findtext("BaseURL", "").strip())
        template = node.find("SegmentTemplate")
        if template is not None:
            attrs.update(template.attrib)
            if template.find("SegmentTimeline") is not None:
                timeline = template.find("SegmentTimeline")

    rep = parents[-1]
    if not attrs:
        if not rep.findtext("BaseURL", "").strip():
            raise ValueError
        fetch.save(url, path)
        return

    values = {"RepresentationID": rep.get("id"), "Bandwidth": rep.get("bandwidth")}

    def replace(match):
        if match[0] == "$$":
            return "$"
        key, width = match.groups()
        if not key or values[key] is None:
            raise ValueError
        return str(values[key]).zfill(int(width or 0))

    def expand(pattern):
        token = r"\$\$|\$(RepresentationID|Bandwidth|Time|Number)(?:%0(\d{1,2})d)?\$|\$"
        name = re.sub(token, replace, pattern)
        return urljoin(url, name)

    # Each media fragment continues the same fragmented MP4 initialization segment.
    start = int(attrs.get("startNumber", "1"))
    times = _times(attrs, timeline, seconds)
    fetch.save(expand(attrs["initialization"]), path)
    part = path.with_suffix(".part")
    with path.open("ab") as output:
        for number, time in enumerate(times, start):
            values.update(Number=number, Time=time)
            fetch.save(expand(attrs["media"]), part)
            with part.open("rb") as chunk:
                shutil.copyfileobj(chunk, output)
            part.unlink()


def download_dash(fetch, url: str, folder: Path) -> tuple[list[Path], float | None]:
    url, text = fetch.text(url)
    if any(marker in text for marker in ("<!DOCTYPE", "<!ENTITY", "\x00")):
        raise RuntimeError("拒绝包含 DTD、实体声明或空字节的 DASH 清单。")
    try:
        root = ET.fromstring(text)
        for node in root.iter():
            node.tag = node.tag.rsplit("}", 1)[-1]
            if node.tag in {"ContentProtection", "pssh", "pro"}:
                raise RuntimeError("拒绝受保护的 DASH 流。")
        periods = root.findall("Period")
        if root.tag != "MPD" or root.get("type", "static") != "static" or len(periods) != 1:
            raise RuntimeError("仅支持单 Period 的静态 DASH 点播。")
        period = periods[0]
        seconds = _duration(period.get("duration", root.get("mediaPresentationDuration")))
        best = {}
        for group in period.findall("AdaptationSet"):
            for rep in group.findall("Representation"):
                meta = {**group.attrib, **rep.attrib}
                kind = meta.get("contentType") or meta.get("mimeType", "").split("/")[0]
                if kind not in {"video", "audio"}:
                    continue
                score = (int(meta.get("height", 0)), int(meta.get("bandwidth", 0)))
                if kind not in best or score > best[kind][0]:
                    best[kind] = (score, group, rep)
        if "video" not in best:
            raise RuntimeError("DASH 清单缺少可用的视频轨道。")
        paths = []
        for kind in ("video", "audio"):
            if kind in best:
                _, group, rep = best[kind]
                path = folder / f"dash-{kind}.mp4"
                _track(fetch, url, path, (root, period, group, rep), seconds)
                paths.append(path)
        return paths, seconds
    except (ET.ParseError, ValueError, KeyError, OverflowError):
        raise RuntimeError("DASH 清单格式错误或分片模板不受支持。") from None
