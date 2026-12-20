"""Discover video sources in Chrome, fetch a single VOD and verify the final file."""

import argparse
import json
import math
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
from urllib.parse import parse_qs, urlsplit

try:
    from playwright.sync_api import Error as BrowserError
except ImportError:
    sys.exit("需要 Playwright。请在当前 Python 环境运行 python -m pip install playwright")

from browser_probe import probe
from dash import download_dash
from hls import download_hls
from transfer import Fetch


def mux(inputs, output):
    cmd = ["ffmpeg", "-nostdin", "-hide_banner", "-loglevel", "error", "-xerror", "-n"]
    for path in inputs:
        cmd += ["-protocol_whitelist", "file"]
        if path.suffix == ".m3u8":
            cmd += ["-f", "hls"]
        else:
            cmd += ["-format_whitelist", "mov,mp4,m4a,3gp,3g2,mj2,matroska,webm,ogg,flv,mpegts"]
        cmd += ["-i", str(path)]
    cmd += [
        "-map",
        "0:V:0",
        "-map",
        "1:a:0" if len(inputs) > 1 else "0:a:0?",
        "-map_metadata",
        "-1",
        "-map_chapters",
        "-1",
        "-c",
        "copy",
    ]
    if output.suffix == ".mp4":
        cmd += ["-movflags", "+faststart"]
    result = subprocess.run([*cmd, str(output)], capture_output=True)
    if result.returncode or result.stderr.strip():
        raise RuntimeError("FFmpeg 合并失败。请检查分片完整性、轨道格式，或改用 .mkv 输出。")


def verify(path, expected, separate_audio):
    result = subprocess.run(
        [
            "ffprobe",
            "-v",
            "error",
            "-count_packets",
            "-show_entries",
            "format=duration:stream=codec_type,width,height,duration,nb_read_packets",
            "-of",
            "json",
            str(path),
        ],
        capture_output=True,
    )
    if result.returncode or result.stderr.strip():
        raise RuntimeError("ffprobe 无法完整读取合并文件。")
    info = json.loads(result.stdout)
    tracks = {s["codec_type"]: s for s in info["streams"] if int(s.get("nb_read_packets", 0)) > 0}
    video = tracks.get("video")
    if not video or not video.get("width") or not video.get("height"):
        raise RuntimeError("未找到有效视频轨。")
    if separate_audio and "audio" not in tracks:
        raise RuntimeError("合并后缺少清单指定的音轨。")
    duration = float(video.get("duration", info["format"].get("duration", 0)))
    if not math.isfinite(duration) or duration <= 0:
        raise RuntimeError("无法验证成片时长。")
    if separate_audio and "duration" in tracks["audio"]:
        audio_duration = float(tracks["audio"]["duration"])
        if abs(audio_duration - duration) > max(0.5, min(3, duration * 0.02)):
            raise RuntimeError("分离下载的音轨和视频时长不符。")
    for seconds in expected:
        if seconds and abs(duration - seconds) > max(0.5, min(3, seconds * 0.02)):
            raise RuntimeError(f"时长不符。成片 {duration:.2f} 秒，预期 {seconds:.2f} 秒。")
    return dict(
        duration_seconds=round(duration, 3),
        width=video["width"],
        height=video["height"],
        audio="audio" in tracks,
        bytes=path.stat().st_size,
    )


def summary(result):
    return dict(
        visible_videos=result.video_count,
        target_match=result.target_match,
        width=result.width,
        height=result.height,
        duration_seconds=result.duration,
        drm_detected=result.drm,
        sources=[
            dict(index=i, kind=s.kind, origin=s.origin, master=s.master)
            for i, s in enumerate(result.sources)
        ],
    )


def run(args):
    output = args.output
    if output:
        output = output.expanduser().absolute()
        if output.suffix.lower() not in (".mp4", ".mkv"):
            raise RuntimeError("输出文件名应以 .mp4 或 .mkv 结尾。")
        if output.exists() or output.is_symlink():
            raise RuntimeError("输出已存在，请另选文件名。")
        if not all(shutil.which(tool) for tool in ("ffmpeg", "ffprobe")):
            raise RuntimeError("找不到 ffmpeg 或 ffprobe，请检查 PATH。")
    with probe(
        args.url,
        video_index=args.video_index,
        manual=args.manual,
        headed=args.headed,
        wait=args.wait,
        timeout=args.timeout,
        inspect_only=args.inspect,
    ) as result:
        if args.inspect:
            return summary(result)
        if result.drm:
            raise RuntimeError("播放器报告了受保护的媒体，停止下载。")
        page = urlsplit(args.url)
        if result.target_match is False or (
            (page.hostname or "").endswith(".douyin.com")
            and "modal_id" in parse_qs(page.query)
            and result.target_match is not True
        ):
            raise RuntimeError("无法确认播放器与目标弹窗一致，已停止以免下载背景视频。")
        index = args.source_index or 0
        if not 0 <= index < len(result.sources):
            raise RuntimeError("未找到对应的完整视频源。可用 --inspect 核对或 --manual 手动定位。")
        source = result.sources[index]
        if args.source_index is None and source.origin == "network":
            observed = [s for s in result.sources if s.origin == "network"]
            unambiguous = len(observed) == 1 or (
                source.master
                and sum(s.master for s in observed) == 1
                and all(s.kind == "hls" for s in observed)
            )
            if result.video_count > 1 or not unambiguous:
                raise RuntimeError("无法确认网络清单归属。请核对视频和来源序号。")
        fetch = Fetch(result.context, result.page_url, args.timeout)
        output.parent.mkdir(parents=True, exist_ok=True)
        with tempfile.TemporaryDirectory(prefix=".video-", dir=output.parent) as directory:
            folder = Path(directory)
            if source.kind == "hls":
                paths, expected = download_hls(fetch, source.url, folder)
            elif source.kind == "dash":
                paths, expected = download_dash(fetch, source.url, folder)
            else:
                paths, expected = [folder / "source.media"], None
                fetch.save(source.url, paths[0])
            temp = folder / ("merged" + output.suffix.lower())
            mux(paths, temp)
            report = verify(temp, [expected, result.duration], len(paths) > 1)
            # Both operations fail if another process creates the destination first.
            if os.name == "nt":
                temp.rename(output)
            else:
                os.link(temp, output)
            return dict(file=str(output), kind=source.kind, **report)


def main():
    parser = argparse.ArgumentParser(description="用独立 Chrome 定位并保存已获授权的点播视频。")
    parser.add_argument("url", help="播放页的 HTTP(S) 地址")
    action = parser.add_mutually_exclusive_group(required=True)
    action.add_argument("--inspect", action="store_true", help="仅识别播放器和来源，不保存视频")
    action.add_argument("-o", "--output", type=Path, help="新文件 .mp4 或 .mkv")
    parser.add_argument("--video-index", type=int, default=0, help="可见播放器序号，从 0 开始")
    parser.add_argument("--source-index", type=int, help="候选源序号，从 0 开始")
    parser.add_argument("--wait", type=float, default=3, help="等待播放器加载的秒数")
    parser.add_argument("--timeout", type=float, default=30, help="页面和单个网络请求超时秒数")
    parser.add_argument("--headed", action="store_true", help="显示独立 Chrome 窗口")
    parser.add_argument("--manual", action="store_true", help="显示窗口并等待用户操作后按回车")
    args = parser.parse_args()
    try:
        print(json.dumps(run(args), ensure_ascii=False))
    except RuntimeError as exc:
        sys.exit(str(exc))
    except (ValueError, KeyError, OverflowError):
        sys.exit("参数、媒体清单或视频元数据格式无效。")
    except (BrowserError, OSError) as exc:
        sys.exit(f"浏览器、网络或本地文件操作失败（{type(exc).__name__}）。")


if __name__ == "__main__":
    main()
