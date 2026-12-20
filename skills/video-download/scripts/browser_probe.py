"""Discover a visible HTML video in a fresh Chrome session, without exporting credentials."""

from contextlib import contextmanager, suppress
from dataclasses import dataclass, field
import time
from typing import Iterator
from urllib.parse import parse_qs, urlsplit

from playwright.sync_api import BrowserContext, Error, Frame, Page, Response, sync_playwright

from transfer import web_url


@dataclass(frozen=True)
class Source:
    url: str = field(repr=False)
    kind: str
    origin: str
    master: bool = False


@dataclass
class ProbeResult:
    context: BrowserContext = field(repr=False)
    page_url: str = field(repr=False)
    video_count: int
    duration: float | None
    drm: bool
    sources: list[Source]
    width: int = 0
    height: int = 0
    target_match: bool | None = None


def _kind(url: str, mime: str, dom: bool = False) -> str | None:
    try:
        parts = web_url(url)
    except (RuntimeError, ValueError):
        return None
    path = parts.path.lower()
    mime = mime.partition(";")[0].strip().lower()
    if path.endswith((".ts", ".m4s", ".cmfv", ".cmfa", "/init.mp4")) or mime == "video/mp2t":
        return None
    if path.endswith(".m3u8") or "mpegurl" in mime:
        return "hls"
    if path.endswith(".mpd") or mime == "application/dash+xml":
        return "dash"
    if dom or mime in ("video/mp4", "video/webm", "video/ogg"):
        return "direct"
    return None


# A page may keep a feed of background players behind a modal. Only use identity
# hints from the selected video's own container, never from the whole document.
_RANK = r"""(v, target) => {
    const r = v.getBoundingClientRect();
    const x = Math.max(0,r.left), y = Math.max(0,r.top);
    const w = Math.min(innerWidth,r.right)-x, h = Math.min(innerHeight,r.bottom)-y;
    if (w<=0 || h<=0 || !v.checkVisibility({checkOpacity:true})) return null;
    const stack = document.elementsFromPoint(x+w/2, y+h/2);
    const topVideo = stack.find(e => e.tagName === 'VIDEO');
    const front = topVideo ? topVideo === v : v.parentElement?.contains(stack[0]);
    const centered = x<=innerWidth/2 && x+w>=innerWidth/2 && y<=innerHeight/2 && y+h>=innerHeight/2;
    let match = null;
    if (target) {
        for (let p=v; p && p!==document.body; p=p.parentElement) {
            if (p!==v && p.querySelectorAll('video').length>1) break;
            const ids = new Set();
            for (const a of ['data-e2e-vid','data-vid','data-id']) {
                const id = p.getAttribute(a);
                if (id && /^\d+$/.test(id) && (a!=='data-id' || id.length===target.length)) ids.add(id);
            }
            for (const link of p.querySelectorAll('a[href*="/video/"]')) {
                const id = link.pathname?.match(/\/video\/(\d+)(?:\/|$)/)?.[1];
                if (id) ids.add(id);
            }
            if (ids.size) {
                if (ids.size===1) match = ids.has(target);
                break;
            }
        }
    }
    return {match, rank:[Number(front || false), Number(centered), Number(!v.paused && !v.ended), w*h]};
}"""

_READ = """v => ({
    duration: Number.isFinite(v.duration) && v.duration>0 ? v.duration : null,
    width: v.videoWidth, height: v.videoHeight,
    drm: !!(v.mediaKeys || v.__videoDownloadEncrypted),
    urls: [[v.currentSrc,'','currentSrc'], [v.getAttribute('src') && v.src,'','src'],
           ...Array.from(v.querySelectorAll('source[src]'), s => [s.getAttribute('src') && s.src,s.type,'source'])]
})"""


def _select(page: Page, index: int, target: str | None, timeout: float):
    deadline = time.monotonic() + timeout
    while True:
        videos = []
        for frame in page.frames:
            # Detached frames are common while a player initializes.
            with suppress(Error):
                for video in frame.locator("video:visible").element_handles():
                    if frame.parent_frame and page.viewport_size:
                        box = video.bounding_box()
                        if not box or any(
                            box[pos] >= page.viewport_size[dim] or box[pos] + box[dim] <= 0
                            for pos, dim in (("x", "width"), ("y", "height"))
                        ):
                            continue
                    info = video.evaluate(_RANK, target)
                    if info:
                        match = info["match"]
                        rank = (match is True, match is None, *info["rank"])
                        videos.append((rank, frame, video))
        if len(videos) > index:
            videos.sort(key=lambda entry: entry[0], reverse=True)
            _, frame, video = videos[index]
            return frame, video, len(videos)
        if time.monotonic() >= deadline:
            raise RuntimeError(
                f"视区内找到 {len(videos)} 个视频，无法选择序号 {index}。可手动打开播放器后重试。"
            )
        page.wait_for_timeout(250)


def _sources(data: dict, observed: dict[str, str], count: int, masters: set[str]) -> list[Source]:
    found = {}
    blob = data["urls"][0][0].startswith("blob:")
    manifests = {
        url: Source(url, kind, "network", url in masters)
        for url, kind in sorted(observed.items(), key=lambda item: item[0] not in masters)
        if kind in ("hls", "dash")
    }
    if blob:
        # HTML fallback <source> elements may point to a different preview.
        found.update(manifests)
    for url, mime, origin in data["urls"]:
        if url and (kind := _kind(url, mime, dom=True)):
            found.setdefault(url, Source(url, observed.get(url, kind), origin, url in masters))
    for url, source in manifests.items():
        found.setdefault(url, source)
    # Under MSE an arbitrary MP4 response can be a fragment or another player's
    # stream. Only offer a single unambiguous candidate if no manifest was found.
    if not found and count == 1 and len(observed) == 1 and blob:
        url, kind = next(iter(observed.items()))
        found[url] = Source(url, kind, "network")
    return list(found.values())


def _inspect_request(route):
    # Inspect the DOM and manifests without playing a clip or fetching its segments.
    request = route.request
    parts = urlsplit(request.url)
    media = parts.path.lower().endswith((".mp4", ".webm", ".mp3", ".m4a", ".m4s", ".ts", ".aac"))
    if (
        request.resource_type == "media"
        or media
        or (parts.hostname or "").endswith(".douyinvod.com")
    ):
        route.abort()
    else:
        route.continue_()


def _discover(context, url, video_index, manual, wait, timeout, inspect_only):
    page = context.new_page()
    page.set_default_timeout(timeout * 1000)
    observed: dict[Frame, dict[str, str]] = {}
    playlists: dict[str, Response] = {}

    def observe(response: Response):
        if response.status not in (200, 206):
            return
        with suppress(Error):
            kind = _kind(response.url, response.headers.get("content-type", ""))
            if kind:
                observed.setdefault(response.frame, {})[response.url] = kind
                if kind == "hls":
                    playlists[response.url] = response

    if inspect_only:
        context.route("**/*", _inspect_request)
    page.on("response", observe)
    page.on("framenavigated", lambda frame: observed.pop(frame, None))
    page.add_init_script("""addEventListener('encrypted', e => {
        if (e.target instanceof HTMLVideoElement) e.target.__videoDownloadEncrypted = true;
    }, true)""")
    page.goto(url, wait_until="domcontentloaded")
    target = parse_qs(urlsplit(url).query).get("modal_id", [None])[0]
    if manual:
        try:
            input("请在独立的 Chrome 窗口中完成登录并打开目标视频，随后回到此处按回车继续。")
        except EOFError:
            raise RuntimeError("手动模式需要交互式终端。") from None
    else:
        # Allow a client-rendered modal to appear above an already visible feed.
        page.wait_for_timeout(wait * 1000)
    frame, video, count = _select(page, video_index, target, timeout)
    if not inspect_only:
        video.evaluate("""v => {
            if (v.paused && !v.mediaKeys && !v.__videoDownloadEncrypted) {
                v.muted = true;
                v.play().catch(() => {});
            }
        }""")
        page.wait_for_timeout(min(wait, 3) * 1000)
    selected = video.evaluate(_RANK, target)
    if not selected:
        raise RuntimeError("目标播放器已从视区消失，请在播放稳定后重试。")
    data = video.evaluate(_READ)
    candidates = observed.get(frame, {}).copy()
    masters = set()
    for address in candidates.keys() & playlists.keys():
        with suppress(Error):
            if b"#EXT-X-STREAM-INF:" in playlists[address].body():
                masters.add(address)
    sources = _sources(data, candidates, count, masters)
    # srcdoc and about:blank frames inherit the embedding page's origin.
    while frame.parent_frame and frame.url.startswith("about:"):
        frame = frame.parent_frame
    return ProbeResult(
        context,
        frame.url,
        count,
        data["duration"],
        data["drm"],
        sources,
        data["width"],
        data["height"],
        selected["match"],
    )


@contextmanager
def probe(
    url: str,
    *,
    video_index: int = 0,
    headed: bool = False,
    manual: bool = False,
    inspect_only: bool = False,
    wait: float = 3,
    timeout: float = 30,
) -> Iterator[ProbeResult]:
    """Keep the isolated session alive for download. Times are in seconds."""
    if video_index < 0 or wait < 0 or timeout <= 0:
        raise ValueError("视频序号和等待时长不能为负，超时必须为正。")
    web_url(url)
    with sync_playwright() as p:
        browser = None
        try:
            try:
                browser = p.chromium.launch(
                    channel="chrome",
                    headless=not (headed or manual),
                    args=["--mute-audio"],
                    timeout=timeout * 1000,
                )
                context = browser.new_context(
                    accept_downloads=False, service_workers="block" if inspect_only else "allow"
                )
                result = _discover(context, url, video_index, manual, wait, timeout, inspect_only)
            except Error:
                raise RuntimeError(
                    "无法启动 Chrome 或读取播放器。请检查 Chrome 安装、页面加载和登录状态。"
                ) from None
            yield result
        finally:
            if browser:
                with suppress(Error):
                    browser.close()
