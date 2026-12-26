"""Static local report with synchronized listening excerpts."""
from html import escape


def card(i, row, target):
    def val(key):
        return "—" if row.get(key) is None else str(row[key])
    peaks = row["waveform"]
    spacing = 960 / len(peaks)
    lines = " ".join(f"M{(j+.5)*spacing:.2f},{50-47*v:.2f}v{94*v:.2f}" for j,v in enumerate(peaks))
    bars = "".join(f'<div><span>{label}</span><b>{x:.1f}%</b><i style="--p:{x}%"></i></div>'
                   for label,x in zip(["<120 Hz","120–500","500–2k","2k–6k","≥6 kHz"],row["band_pct"]))
    tag = chr(65+i)
    action = ""
    if "listen" in row:
        action = f'<button data-src="{row["listen"]}" aria-pressed="false">试听 {tag}</button>'
    if "file" in row:
        action += f'<a href="{row["file"]}" download>WAV ↓</a>'
    if "mp3" in row:
        action += f'<a href="{row["mp3"]["file"]}" download>MP3 ↓</a>'
    notes = []
    if row["lufs"] is None:
        notes.append("无法测得综合响度，检查静音或时长。")
    if row["samples_at_or_above_fs"]:
        notes.append(f'有 {row["samples_at_or_above_fs"]} 个采样达到或超过满刻度，请检查失真。')
    if row["lr_cosine"] is not None and row["lr_cosine"] < 0:
        notes.append("左右声道相关性为负，请检查单声道兼容性。")
    if "file" in row and abs(row["lufs"] - target["lufs"]) > .5:
        notes.append("实测响度偏离目标超过 0.5 LU，已保留真峰值余量。")
    if "mp3" in row:
        tp = row["mp3"]["dbtp"]
        notes.append(f'MP3 解码后真峰值 {tp} dBTP。' + ("超过设定上限，建议降低输出增益后重试。" if tp is not None and tp > target["ceiling_dbtp"] else ""))
    return f"""<article><header><h2><em>{tag}</em> {escape(row["label"])}</h2>{action}</header>
    <p>{row["sample_rate"]} Hz　/　{row["channels"]} ch　/　{row["seconds"]:.2f} s</p>
    <div class="stats"><div>综合响度 · LUFS<b>{val('lufs')}</b></div><div>真峰值 · dBTP<b>{val('dbtp')}</b></div>
    <div>响度范围 · LU<b>{val('lra')}</b></div><div>左右相关性<b>{val('lr_cosine')}</b></div></div>
    <svg viewBox="0 0 960 100" preserveAspectRatio="none" aria-label="全曲峰值包络">
    <path stroke="#425064" d="M0 50H960"/><path d="{lines}" stroke="currentColor" stroke-width="{spacing*.73:.3f}"/></svg>
    <div class="bands">{bars}</div><aside>{'<br>'.join(notes)}</aside></article>"""


def report(out, data):
    rows = data["rows"]
    cards = "".join(card(i,r,data["settings"]) for i,r in enumerate(rows))
    intro = "音频分析" if len(rows)==1 else "混音对比"
    goal = data["settings"]
    note = f"目标 {goal['lufs']} LUFS　·　WAV 上限 {goal['ceiling_dbtp']} dBTP" if goal else "原始文件测量"
    listener = ""
    if any("listen" in r for r in rows):
        listener = f"""<section><strong id="now">等响度试听</strong>
        <span>从 {data["start"]} 秒开始，最长 30 秒。切换版本保留进度。</span>
        <audio controls preload="metadata"></audio></section>"""
    page = """<!doctype html><html lang="zh-CN"><meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1"><title>音乐后期 · 本地报告</title>
<style>
*{box-sizing:border-box}body{background:#0c121a;color:#eef4ff;font:15px/1.6 system-ui,"Microsoft YaHei",sans-serif;
max-width:1020px;margin:0 auto;padding:40px 4% 64px;font-variant-numeric:tabular-nums}
small{color:#72e8cb;letter-spacing:.22em;font-weight:bold}h1{font-size:36px;margin:6px 0}
p,span,footer{color:#a4b6ca;font-size:13px;margin:6px 0 18px}
article,section{--a:#78e2ca;background:#151f2e;border:1px solid #2a394c;border-radius:16px;padding:22px;margin:16px 0}
article:first-of-type{--a:#9eb8ff}article:nth-of-type(3){--a:#ffcd87}article:nth-of-type(4){--a:#dab3ff}
header,.stats,.bands{display:flex;align-items:center;gap:12px;flex-wrap:wrap}h2{margin:0 auto 0 0;font-size:20px;overflow-wrap:anywhere}
em{font:700 16px monospace;background:var(--a);color:#101821;padding:4px 9px;border-radius:6px}
button,a{cursor:pointer;text-decoration:none;color:var(--a);background:transparent;border:1px solid var(--a);padding:6px 12px;border-radius:18px;font:600 13px system-ui}
button[aria-pressed=true],button:hover,a:hover{background:var(--a);color:#111d29}
.stats div,.bands div{flex:1;font-size:13px;color:#aac0d5;min-width:80px}b{display:block;font-size:26px;color:white}
svg{width:100%;height:92px;color:var(--a);background:#0e1723;margin:18px 0 8px}
.bands b{font-size:15px}i{display:block;background:linear-gradient(90deg,var(--a) var(--p),#32455c var(--p));height:5px;border-radius:5px;margin-top:6px}
aside{color:#f9ce98;font-size:13px}aside:not(:empty){margin-top:18px}
section{position:sticky;top:6px;z-index:1;padding:12px 18px;background:#213044;box-shadow:0 6px 14px #0003}
strong{color:#76ebce;margin-right:14px}audio{width:100%;display:block;margin-top:8px;height:36px}
@media(max-width:620px){.stats div{min-width:40%}article{padding:15px}h2{width:100%}section span{display:block;margin:0}}
</style>"""
    page += f"""<body><small>LOCAL AUDIO　/　{len(rows):02d} FILES</small><h1>{intro}</h1>
<p>{note}</p>{listener}{cards}<footer>波形按全刻度显示。频带数值为分段加窗频谱能量占比，无法单独反映音质。
短片段的响度范围参考价值有限。试听与交付文件的电平不同，完整参数见 report.json。</footer>"""
    page += """<script>
const player=document.querySelector('audio'), buttons=[...document.querySelectorAll('button')];
function select(b,play){
 const t=player.currentTime||0;
 buttons.forEach(k=>k.setAttribute('aria-pressed',String(k===b)));
 document.getElementById('now').textContent='等响度 · '+b.textContent;
 player.src=b.dataset.src;
 player.currentTime=t;
 if(play)player.play().catch(()=>{});
}
buttons.forEach(b=>b.onclick=()=>select(b,true));
if(buttons.length) select(buttons[0],false);
</script></body></html>"""
    (out / "report.html").write_text(page, encoding="utf-8")
