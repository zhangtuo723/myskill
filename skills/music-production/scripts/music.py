"""File-based music production. CLI input and output paths belong to the caller."""
import argparse
import importlib.util
import json
import math
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

import numpy as np
import soundfile as sf

from report import report

PRESETS = {
    "clean": {},
    "clear": {"highpass": 25, "eq": [[280, -1.2, 0.85], [3200, 0.9, 0.8]]},
    "warm": {"eq": [[145, 1.1, 0.8], [4500, -0.8, 0.9]]},
}


def number(value, lo, hi, label):
    if type(value) not in (int, float) or not lo <= value <= hi:
        raise ValueError(f"{label} must be in [{lo}, {hi}].")
    return value


def dump(path, data):
    path.write_text(json.dumps(data, ensure_ascii=False, indent=2, allow_nan=False), encoding="utf-8")


def run(tool, *args):
    p = subprocess.run([tool, *map(str, args)], capture_output=True,
                       encoding="utf-8", errors="replace")
    if p.returncode:
        raise RuntimeError(p.stderr[-1600:] or f"{tool} failed")
    return p


def ff(*args):
    return run("ffmpeg", "-nostdin", "-hide_banner", "-loglevel", "error", "-y", *args)


def local(file):
    path = Path(file).resolve(strict=True)
    if not path.is_file():
        raise ValueError(f"File expected: {file}")
    return path


def decode(file, dest, rate=None, stereo=False):
    path = local(file)
    meta = json.loads(run("ffprobe", "-v", "error", "-select_streams", "a:0",
                          "-show_entries", "stream=sample_rate,channels", "-of", "json", path).stdout)
    if not meta.get("streams"):
        raise ValueError(f"No audio stream: {path}")
    stream = meta["streams"][0]
    number(stream["channels"], 1, 2, "source channels")
    sr = rate or number(int(stream["sample_rate"]), 16000, 192000, "sample rate")
    ff("-i", path, "-map", "0:a:0", "-ar", sr, "-ac", 2 if stereo else stream["channels"],
       "-c:a", "pcm_f32le", dest)
    return dest


def meter(path):
    # Read input statistics only. The normalized output of this analysis pass is discarded.
    log = run("ffmpeg", "-hide_banner", "-nostats", "-nostdin", "-i", path,
              "-af", "loudnorm=print_format=json", "-f", "null", "-").stderr
    stats, _ = json.JSONDecoder().raw_decode(log[log.rfind("{"):])
    def metric(key):
        v = float(stats["input_" + key])
        return v if math.isfinite(v) else None
    return {"lufs": metric("i"), "dbtp": metric("tp"), "lra": metric("lra")}


def analyze(path):
    info = sf.info(path)
    sr, n, ch = info.samplerate, info.frames, info.channels
    if not n:
        raise ValueError("Empty audio")
    bins = np.fft.rfftfreq(4096, 1 / sr)
    bands = np.searchsorted([120, 500, 2000, 6000], bins, side="right")
    window = np.hanning(4096)
    energy = np.zeros(5)
    corr = np.zeros((ch, ch))
    peak = over = 0
    wave = []
    for chunk in sf.blocks(path, blocksize=4096 * 32, always_2d=True, dtype="float64"):
        if not np.isfinite(chunk).all():
            raise ValueError("Non-finite audio samples")
        corr += chunk.T @ chunk
        amp = np.abs(chunk)
        peak = max(peak, float(amp.max()))
        over += int((amp >= 1).sum())
        padded = np.pad(chunk, ((0, -len(chunk) % 4096), (0, 0))).reshape(-1, 4096, ch)
        wave.extend(np.max(np.abs(padded), axis=(1, 2)).tolist())
        power = np.abs(np.fft.rfft(padded * window[None, :, None], axis=1)) ** 2
        energy += np.bincount(bands, weights=power.sum(axis=(0, 2)), minlength=5)
    rho = None
    if ch == 2 and corr[0, 0] * corr[1, 1] > 0:
        rho = round(float(corr[0, 1] / math.sqrt(corr[0, 0] * corr[1, 1])), 4)
    wave = [round(float(max(x)), 5) for x in np.array_split(wave, min(len(wave), 480))]
    return dict(sample_rate=sr, channels=ch, frames=n, seconds=round(n / sr, 5),
                sample_peak_dbfs=round(20 * math.log10(peak), 3) if peak else None,
                samples_at_or_above_fs=over, lr_cosine=rho, waveform=wave,
                band_pct=np.round(energy / max(energy.sum(), 1e-30) * 100, 2).tolist(), **meter(path))


def filters(cfg, sr):
    chain = []
    if "highpass" in cfg:
        hz = number(cfg["highpass"], 10, sr * .45, "highpass")
        chain.append(f"highpass=f={hz}:p=2")
    for hz, db, q in cfg.get("eq", []):
        number(hz, 15, sr * .49, "EQ Hz")
        number(db, -18, 18, "EQ gain")
        number(q, .1, 15, "EQ Q")
        chain.append(f"equalizer=f={hz}:width_type=q:width={q}:g={db}")
    if "compress" in cfg:
        db, ratio, attack, release = cfg["compress"]
        number(db, -50, 0, "threshold")
        number(ratio, 1, 20, "ratio")
        number(attack, .1, 200, "attack ms")
        number(release, 5, 2000, "release ms")
        chain.append(f"acompressor=threshold={10**(db/20)}:ratio={ratio}:attack={attack}:release={release}:link=maximum")
    if "gain" in cfg:
        gain = number(cfg["gain"], -96, 24, "gain")
        chain.append(f"volume={gain}dB:precision=double")
    return ",".join(chain) or "anull"


def reverb(x, sr, wet):
    from scipy.signal import oaconvolve
    # Deterministic short, diffuse stereo room. Keep source timeline length.
    rng = np.random.default_rng(471)
    t = np.arange(int(sr * 1.1)) / sr
    ir = rng.standard_normal((len(t), 2)) * np.exp(-6.9 * t[:, None])
    ir[t < .021] = 0
    ir /= np.linalg.norm(ir, axis=0)
    return x + wet * oaconvolve(x, ir.astype("float32"), axes=0)[:len(x)]


def mix(manifest, work, out):
    cfg = json.loads(manifest.read_text(encoding="utf-8-sig"))
    if set(cfg) - {"rate", "tracks"}:
        raise ValueError("Mix keys: rate, tracks")
    tracks = cfg["tracks"]
    if not 1 <= len(tracks) <= 64:
        raise ValueError("Use 1–64 tracks")
    sr = int(number(cfg.get("rate", 48000), 16000, 192000, "rate"))
    summed = np.zeros((0, 2), dtype="float32")
    used = []
    for i, tr in enumerate(tracks):
        unknown = set(tr) - {"file","gain","pan","offset","eq","highpass","compress","room"}
        if unknown:
            raise ValueError(f"Unknown track setting: {unknown}")
        src = local(manifest.parent / tr["file"])
        used.append({**tr, "file": str(src)})
        raw = decode(src, work / "track.wav", sr, stereo=True)
        fx = work / "fx.wav"
        ff("-i", raw, "-af", filters(tr, sr), "-c:a", "pcm_f32le", fx)
        x, _ = sf.read(fx, dtype="float32", always_2d=True)
        room = number(tr.get("room", 0), 0, .6, "room")
        if room:
            x = reverb(x, sr, room)
        pan = number(tr.get("pan", 0), -1, 1, "pan")
        x *= [min(1, 1 - pan), min(1, 1 + pan)]
        start = round(sr * number(tr.get("offset", 0), 0, 3600, "offset seconds"))
        end = start + len(x)
        if len(summed) < end:
            summed.resize((end, 2), refcheck=False)
        summed[start:end] += x
    path = work / "sum.wav"
    sf.write(path, summed, sr, subtype="FLOAT")
    dump(out / "mix.json", {"rate":sr, "tracks":used})
    return path


def separate(src, work, out, device, download):
    import torch
    import torchaudio
    bundle = torchaudio.pipelines.HDEMUCS_HIGH_MUSDB_PLUS
    cache = Path(torch.hub.get_dir()) / "torchaudio/models/hdemucs_high_trained.pt"
    if not cache.is_file() and not download:
        raise ValueError("HDemucs weights missing. Supply --download-model to fetch the official weights.")
    if device == "auto":
        device = "cuda" if torch.cuda.is_available() else "cpu"
    model = bundle.get_model().to(device).eval()
    sr = bundle.sample_rate
    path = decode(src, work / "stereo.wav", sr, stereo=True)
    tracks = [{"file": f"{key}.wav", "gain": 0} for key in model.sources]
    from contextlib import ExitStack
    with ExitStack() as stack, torch.inference_mode(), sf.SoundFile(path) as f:
        writers = [stack.enter_context(sf.SoundFile(out / t["file"], "w", sr, 2, subtype="FLOAT"))
                   for t in tracks]
        # Six-second hops with shared context and a 250 ms linear crossfade.
        step, pad, overlap = 6 * sr, sr, sr // 4
        last = None
        for start in range(0, len(f), step):
            left = max(start - pad, 0)
            f.seek(left)
            count = min(step, len(f) - start)
            extra = min(overlap, len(f) - start - count)
            audio = f.read(start + count + extra + pad - left, dtype="float32")
            if not np.isfinite(audio).all():
                raise ValueError("Invalid input audio")
            data = torch.from_numpy(audio.T.copy()).to(device)
            mean, scale = data.mean(), data.std(unbiased=False).clamp_min(1e-6)
            x = (data - mean) / scale
            skip = start - left
            x = torch.nn.functional.pad(x, (pad - skip, step + overlap + pad + skip - len(audio)))
            pred = model(x[None])[0, :, :, pad:pad+count+extra] * scale
            if last is not None:
                n = last.shape[-1]
                fade = torch.linspace(0, 1, n, device=device)
                pred[:, :, :n] = torch.lerp(last, pred[:, :, :n], fade)
            last = pred[:, :, count:].clone()
            pred = pred[:, :, :count]
            # Distribute residual so a unity-gain stem sum recovers the decoded stereo source.
            pred += (data[:, skip:skip+count] - pred.sum(0)) / len(tracks)
            if not torch.isfinite(pred).all():
                raise ValueError("Invalid model output")
            for writer, samples in zip(writers, pred.cpu().numpy()):
                writer.write(samples.T)
    dump(out / "mix.json", {"rate": sr, "tracks": tracks})
    return {"tracks":tracks, "device":device, "rate":sr}


def render(source, work, out, name, args, chain):
    path = out / (name + ".wav")
    intermediate = work / "processed.wav"
    ff("-i", source, "-af", chain, "-c:a", "pcm_f32le", intermediate)
    stats = meter(intermediate)
    if stats["lufs"] is None or stats["dbtp"] is None:
        raise ValueError("No measurable loudness. Check for silence or a clip shorter than 400 ms.")
    requested = args.lufs - stats["lufs"]
    headroom = args.peak - stats["dbtp"] - .05
    gain = min(requested, headroom + args.limit)
    initial = gain
    for attempt in range(3):
        af = f"volume={initial:.6f}dB:precision=double"
        if initial > headroom:
            af += f",alimiter=limit={10**(args.peak/20)}:attack=5:release=100:level=false:latency=true"
        if gain != initial:
            af += f",volume={gain-initial:.6f}dB:precision=double"
        ff("-i", intermediate, "-af", af, "-c:a", "pcm_s24le", path)
        after = meter(path)
        if after["dbtp"] is None or after["lufs"] is None:
            raise ValueError("Output loudness is undefined")
        if after["dbtp"] <= args.peak:
            break
        gain -= after["dbtp"] - args.peak + .08
    else:
        raise ValueError("Peak check failed")
    if sf.info(source).frames != sf.info(path).frames:
        raise ValueError("Unexpected frame count change")
    values = analyze(path)
    values.update(chain=chain, gain_db=round(initial, 4), post_trim_db=round(gain-initial, 4),
                  limiter=initial > headroom, file=path.name)
    if args.mp3:
        if sf.info(path).samplerate > 48000:
            rate = 48000
        else:
            rate = sf.info(path).samplerate
        mp3 = path.with_suffix(".mp3")
        ff("-i", path, "-ar", rate, "-c:a","libmp3lame", "-b:a","320k", mp3)
        values["mp3"] = {"file":mp3.name, **meter(mp3)}
    return values


def preview(files, rows, work, out, start):
    # Use a shared time range and attenuation only. No boosted preview peaks.
    if start is None:
        w = rows[0]["waveform"]
        j = int(np.argmax(np.convolve(w, np.ones(min(12, len(w))), mode="same")))
        start = max(0, min(rows[0]["seconds"] * j / len(w) - 10,
                           min(r["seconds"] for r in rows) - 30))
    excerpts = []
    for i, path in enumerate(files):
        if start >= rows[i]["seconds"]:
            raise ValueError("Preview begins past the end")
        clip = work / f"clip{i}.wav"
        ff("-ss", start, "-i", path, "-t", "30", "-ar", "48000", "-c:a", "pcm_f32le", clip)
        excerpts.append((clip, meter(clip)))
    valid = [m for _, m in excerpts if m["lufs"] is not None and m["dbtp"] is not None]
    target = min([min(m["lufs"], m["lufs"] - m["dbtp"] - 1) for m in valid], default=None)
    for i, (clip, m) in enumerate(excerpts):
        if m not in valid:
            continue
        name = f"listen-{i}.wav"
        ff("-i", clip, "-af", f"volume={target-m['lufs']:.5f}dB", "-c:a", "pcm_s16le", out / name)
        rows[i]["listen"] = name
        rows[i]["preview_lufs"] = meter(out / name)["lufs"]
    return round(start, 3)


def process(a, work, out):
    if a.command == "separate":
        return separate(a.file, work, out, a.device, a.download_model)
    files, rows = [], []
    if a.command == "mix":
        files.append(mix(local(a.file), work, out))
        rows.append({"label":"分轨合成 · 母带前", **analyze(files[0])})
    else:
        inputs = a.files if a.command == "compare" else [a.file]
        if a.command == "compare" and not 2 <= len(inputs) <= 8:
            raise ValueError("Compare 2–8 files")
        for i, file in enumerate(inputs):
            path = decode(file, work / f"in{i}.wav")
            files.append(path)
            rows.append({"label":Path(file).name, **analyze(path)})
    settings = {}
    if a.command in ("master", "mix"):
        number(a.lufs, -40, -6, "LUFS")
        number(a.peak, -12, -.1, "dBTP")
        number(a.limit, 0, 6, "max limiter drive")
        settings = {"lufs":a.lufs, "ceiling_dbtp":a.peak, "max_drive_db":a.limit}
        custom = {k:v for k,v in vars(a).items() if k in ("highpass","eq","compress") and v is not None}
        for name in dict.fromkeys(a.versions):
            chain = filters(PRESETS[name], rows[0]["sample_rate"]) + "," + filters(custom, rows[0]["sample_rate"])
            data = render(files[0], work, out, name, a, chain)
            rows.append({"label":name, **data})
            files.append(out / data["file"])
    start = preview(files, rows, work, out, a.start) if len(files) > 1 else None
    payload = {"mode":a.command, "settings":settings, "start":start, "rows":rows}
    dump(out / "report.json", payload)
    report(out, payload)
    return {"results":[
        {k:v for k,v in r.items() if k not in ("waveform","chain")} for r in rows]}


def main():
    p = argparse.ArgumentParser(description=__doc__)
    subs = p.add_subparsers(dest="command", required=True)
    subs.add_parser("doctor")
    for c in ("analyze", "master", "mix", "separate", "compare"):
        s = subs.add_parser(c)
        if c == "compare":
            s.add_argument("files", nargs="+")
        else:
            s.add_argument("file")
        s.add_argument("-o", "--out", required=True, type=Path, help="New directory only")
        if c == "separate":
            s.add_argument("--device", choices=["cpu","cuda","auto"], default="auto")
            s.add_argument("--download-model", action="store_true")
        if c in ("compare", "master", "mix"):
            s.add_argument("--start", type=float, help="Listening excerpt start in seconds")
        if c in ("master", "mix"):
            s.add_argument("--versions", nargs="+", choices=PRESETS, default=["clean"])
            s.add_argument("--lufs", type=float, default=-14)
            s.add_argument("--peak", type=float, default=-1)
            s.add_argument("--limit", type=float, default=0, help="Max additional limiter drive in dB, 0–6")
            s.add_argument("--eq", action="append", nargs=3, type=float, metavar=("HZ","DB","Q"))
            s.add_argument("--compress", nargs=4, type=float, metavar=("DB","RATIO","ATTACK","RELEASE"))
            s.add_argument("--highpass", type=float)
            s.add_argument("--mp3", action="store_true")
    a = p.parse_args()
    if a.command == "doctor":
        print(json.dumps({"python":sys.executable,"ffmpeg":shutil.which("ffmpeg"),
                          "ffprobe":shutil.which("ffprobe"), "numpy":np.__version__, "soundfile":sf.__version__,
                          "optional":{x:bool(importlib.util.find_spec(x)) for x in ("scipy","torch","torchaudio")}}))
        return
    if getattr(a, "start", None) is not None:
        number(a.start, 0, 86400, "start")
    out = a.out.resolve()
    if out.exists():
        raise FileExistsError(f"Choose a new output directory: {out}")
    out.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(dir=out.parent, prefix=".music-") as tmp:
        work = Path(tmp)
        dest = work / "result"
        dest.mkdir()
        result = process(a, work, dest)
        if out.exists():
            raise FileExistsError(out)
        dest.rename(out)
        if (out / "report.html").is_file():
            result["report"] = str(out / "report.html")
        print(json.dumps({"output":str(out), **result}, ensure_ascii=False, allow_nan=False))


if __name__ == "__main__":
    try:
        main()
    except (ValueError, KeyError, OSError, TypeError, RuntimeError, ImportError) as e:
        sys.exit(f"music-production: {e}")
