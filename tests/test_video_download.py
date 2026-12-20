"""End-to-end checks with local, silent fixtures. Run: python tests/test_video_download.py"""

import functools
import json
import subprocess
import sys
import tempfile
import threading
import unittest
from http.server import SimpleHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import urlsplit

SCRIPT = Path(__file__).resolve().parents[1] / "skills/video-download/scripts/download.py"


def make_site(root):
    def ffmpeg(options):
        subprocess.run(
            ["ffmpeg", "-nostdin", "-loglevel", "error", *options.split()],
            check=True,
            cwd=root,
        )

    def write(path, text):
        (root / path).write_text(text, encoding="utf-8")

    ffmpeg("-f lavfi -i testsrc2=s=160x90:r=10:d=4 -an -c:v libx264 -g 10 -sc_threshold 0 clip.mp4")
    (root / "parts").mkdir()
    ffmpeg("-i clip.mp4 -c copy -f hls -hls_time 1 -hls_playlist_type vod parts/movie.m3u8")
    ffmpeg("-f lavfi -i anullsrc=r=48000:cl=stereo -t 4 -c:a aac silence.m4a")
    ffmpeg("-i clip.mp4 -i silence.m4a -map 0:v -map 1:a -c copy -f dash -seg_duration 1 movie.mpd")
    for input_file, kind in (("clip.mp4", "picture"), ("silence.m4a", "sound")):
        ffmpeg(
            f"-i {input_file} -c copy -f hls -hls_segment_type fmp4 "
            f"-hls_time 1 -hls_playlist_type vod -hls_flags single_file parts/{kind}.m3u8"
        )
    write(
        "split.m3u8",
        '#EXTM3U\n#EXT-X-MEDIA:TYPE=AUDIO,GROUP-ID="a",NAME="Silent",'
        'DEFAULT=YES,URI="parts/sound.m3u8"\n#EXT-X-STREAM-INF:BANDWIDTH=200000,'
        'AUDIO="a"\nparts/picture.m3u8\n',
    )
    write("range.html", '<video controls src="range.mp4"></video>')
    write(
        "multi.html",
        '<video data-vid="111" width="640" src="clip.mp4"></video>'
        '<video data-vid="222" width="200"><source src="range.mp4"></video>',
    )
    write("direct.html", '<iframe src="frame.html" width="400" height="260"></iframe>')
    write("frame.html", '<video controls><source src="clip.mp4" type="video/mp4"></video>')
    write("master.m3u8", "#EXTM3U\n#EXT-X-STREAM-INF:BANDWIDTH=200000\nparts/movie.m3u8\n")
    vod = (root / "parts/movie.m3u8").read_text(encoding="utf-8")
    write("parts/missing.m3u8", vod.replace("movie1.ts", "absent.ts"))
    write("parts/live.m3u8", vod.replace("#EXT-X-ENDLIST", ""))
    write("parts/second.m3u8", vod)
    write(
        "ambiguous.html",
        """<video controls></video><script>
        document.querySelector('video').src = URL.createObjectURL(new MediaSource());
        fetch('/parts/second.m3u8'); fetch('/parts/movie.m3u8');
        </script>""",
    )
    key = '#EXT-X-KEY:METHOD=AES-128,URI="private.key"\n'
    write("parts/encrypted.m3u8", vod.replace("#EXTINF:", key + "#EXTINF:", 1))
    for manifest in (
        "master.m3u8",
        "movie.mpd",
        "split.m3u8",
        "parts/live.m3u8",
        "parts/missing.m3u8",
        "parts/encrypted.m3u8",
    ):
        # Simulate the discovery phase of an MSE player without a third-party library.
        write(
            Path(manifest).stem + ".html",
            f"""<video controls></video><script>
            const media = new MediaSource();
            document.querySelector('video').src = URL.createObjectURL(media);
            if ('{manifest}' === 'master.m3u8') {{
                fetch('/parts/movie.m3u8');
                document.querySelector('video').innerHTML = '<source src="unused.mp4">';
            }}
            fetch('/{manifest}').then(response => response.text());
            </script>""",
        )


class VideoDownloadTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        tmp = tempfile.TemporaryDirectory()
        cls.addClassCleanup(tmp.cleanup)
        cls.root = Path(tmp.name)
        site = cls.root / "site"
        site.mkdir()
        make_site(site)
        cls.requests = []

        class Handler(SimpleHTTPRequestHandler):
            def do_GET(self):
                if self.path != "/range.mp4":
                    return super().do_GET()
                data = (site / "clip.mp4").read_bytes()
                start = int(self.headers.get("Range", "bytes=0-").split("=")[1].split("-")[0])
                chunk = data[start : start + 16384]
                self.send_response(206)
                self.send_header("Content-Type", "video/mp4")
                self.send_header("Content-Length", str(len(chunk)))
                self.send_header(
                    "Content-Range", f"bytes {start}-{start + len(chunk) - 1}/{len(data)}"
                )
                self.end_headers()
                self.wfile.write(chunk)

            def log_message(self, *args):
                pass

            def log_request(self, *args):
                cls.requests.append(urlsplit(self.path).path)

        handler = functools.partial(Handler, directory=str(site))
        server = ThreadingHTTPServer(("127.0.0.1", 0), handler)
        cls.addClassCleanup(server.server_close)
        threading.Thread(target=server.serve_forever, daemon=True).start()
        cls.addClassCleanup(server.shutdown)
        cls.base = f"http://127.0.0.1:{server.server_port}"

    def setUp(self):
        self.requests.clear()
        self.output = self.root / (self._testMethodName + ".mp4")

    def download(self, page, success=True):
        args = [sys.executable, str(SCRIPT), f"{self.base}/{page}.html"]
        args.extend(["-o", str(self.output), "--wait", "1"])
        result = subprocess.run(args, cwd=self.root, capture_output=True, timeout=90)
        self.assertEqual(result.returncode == 0, success, result.stdout + result.stderr)
        if success:
            report = json.loads(result.stdout)
            self.assertEqual(report["audio"], page in ("split", "movie"))
            probe = (
                "ffprobe -v error -count_frames -select_streams v:0 "
                "-show_entries stream=nb_read_frames,duration -of json"
            )
            info = subprocess.check_output([*probe.split(), str(self.output)])
            video = json.loads(info)["streams"][0]
            self.assertEqual(int(video["nb_read_frames"]), 40)
            self.assertAlmostEqual(float(video["duration"]), 4, delta=0.15)

    def test_iframe_source(self):
        self.download("direct")

    def test_blob_hls(self):
        self.download("master")
        for index in range(4):
            self.assertIn(f"/parts/movie{index}.ts", self.requests)

    def test_blob_dash(self):
        self.download("movie")

    def test_range(self):
        self.download("range")
        self.assertGreater(self.requests.count("/range.mp4"), 1)

    def test_split_hls(self):
        self.download("split")
        self.assertIn("/parts/sound.m4s", self.requests)

    def test_inspect_modal(self):
        info = subprocess.check_output(
            [
                sys.executable,
                str(SCRIPT),
                f"{self.base}/multi.html?modal_id=222",
                "--inspect",
                "--wait",
                "1",
            ],
            cwd=self.root,
            timeout=45,
        )
        report = json.loads(info)
        self.assertIs(report["target_match"], True)
        self.assertEqual(report["visible_videos"], 2)
        self.assertEqual(report["sources"][0]["kind"], "direct")
        self.assertNotIn("/range.mp4", self.requests)
        self.assertNotIn("/clip.mp4", self.requests)
        self.assertNotIn(self.base.encode(), info)

    def test_missing_fragment(self):
        self.download("missing", success=False)
        self.assertIn("/parts/absent.ts", self.requests)
        self.assertFalse(self.output.exists())

    def test_ambiguous_sources(self):
        self.download("ambiguous", success=False)
        self.assertFalse(self.output.exists())
        self.assertNotIn("/parts/movie0.ts", self.requests)

    def test_live_playlist(self):
        self.download("live", success=False)
        self.assertFalse(self.output.exists())
        self.assertNotIn("/parts/movie0.ts", self.requests)

    def test_encrypted_playlist(self):
        self.download("encrypted", success=False)
        self.assertIn("/parts/encrypted.m3u8", self.requests)
        self.assertFalse(any(path.endswith(".key") for path in self.requests))
        self.assertFalse(self.output.exists())

    def test_existing_output(self):
        self.output.write_bytes(b"keep me")
        self.download("direct", success=False)
        self.assertEqual(self.output.read_bytes(), b"keep me")


if __name__ == "__main__":
    unittest.main()
