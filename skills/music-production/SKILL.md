---
name: music-production
description: 用本地 Python 和 FFmpeg 处理用户提供的歌曲、AI 歌曲、干声及伴奏。适用于歌曲精修、音质分析、HDemucs 人声分离、分轨混音、EQ 压缩、响度与真峰值控制、母带导出及等响度 A/B 试听。无需 DAW。新歌生成和纯乐理问答不触发。
---

# 本地音乐后期

使用本 Skill 目录下的 `scripts/music.py`。从用户项目运行，输入、工程和输出都留在用户指定的工作目录，脚本路径取绝对路径。Windows PowerShell 示例中的 `$tool` 指向实际安装位置。所有输出目录必须是新目录。先用 `python -B $tool doctor` 查看解释器和依赖。使用 Python 3.10+，安装 NumPy、SoundFile，并确保 PATH 中可找到 FFmpeg 与 FFprobe。房间混响使用 SciPy，分轨另需匹配的 PyTorch 与 torchaudio（含 HDEMUCS_HIGH_MUSDB_PLUS）。检查进程退出码，成功时标准输出为 JSON。

## 选流程

- 只做诊断时运行 analyze，解读数值，不生成修改版。只使用用户提供或明确指定的本地音频。未指定且无法判断素材时请用户给出文件。
- 整曲调整先看原始指标，按需求选 EQ、压缩和输出电平。没有声部修改要求时优先直接处理原混音。避免把频段占比当作固定目标。只测量过的音频不得声称已听过。
- 单独调人声、鼓或贝斯时优先用原始分轨。只有整曲时可用 separate，再修改 mix.json 副本。先保留无处理基线，关注分离串音和齿音。分轨已包含全部声音，不要再叠入原曲。多首歌逐个处理，避免同时启动多个分轨模型。
- 需要风格对比时导出多个版本。比较分轨调整前后时，用 compare 直接对照原曲和最终文件。mix 自带的 A 轨是已混合且尚未做母带处理的信号。比较不同文件时确保起点对齐，工具不会自动对齐。

```powershell
$tool = "$HOME/.codex/skills/music-production/scripts/music.py"
python -B $tool analyze "原曲.wav" -o "01-分析"
python -B $tool master "原曲.wav" -o "02-母带" --versions clean clear warm --mp3
python -B $tool separate "原曲.wav" -o "03-分轨"
python -B $tool mix "03-分轨/mix.json" -o "04-混音" --versions clean --mp3
python -B $tool compare "原曲.wav" "04-混音/clean.wav" -o "05-对比" --start 45
```

## 调整与导出

- master 和 mix 默认 `--versions clean --lufs -14 --peak -1 --limit 0`。clean 仅调电平，clear 轻削低中频并提亮，warm 增加厚度并轻削高频。目标 LUFS 是可改的起点。默认优先满足 WAV 真峰值上限，限制器关闭。需要额外响度时尝试 `--limit 2`（允许额外推入限制器 2 dB），检查瞬态与失真。不要为了达标反复压缩。
- 可加 `--highpass 25 --eq 280 -1.2 0.8 --compress -18 1.5 25 160`。EQ 参数为 Hz、dB、Q，可重复。压缩参数为阈值 dB、比率、启动与释放毫秒。自定义参数叠加在每个预设后。单独调声部时将相同参数写进轨道。输入支持 FFmpeg 可解码的单声道和立体声，整曲母带保留采样率及声道，主文件是 24 位 WAV，另选 --mp3。
- separate 默认离线读取 Torch 缓存，优先使用 CUDA。显存不足可换 `--device cpu`。缺权重且允许下载时显式加 `--download-model`。输出 44.1 kHz 立体声浮点 WAV 和可直接回混的 mix.json。为保持同增益回混一致，模型残差均摊到四轨。分离有损，无法恢复未提供的原始录音。
- mix 读 UTF-8 JSON，路径相对清单所在目录。轨道按秒定位，短轨尾补零。gain 为 dB，pan 为左右平衡 -1 到 1，room 为短混响发送量 0 到 0.6，尾音截至该轨结束。输出目录的 mix.json 记录本机绝对路径，分享前留意隐私。示例仅适用于已有独立人声与完整伴奏两轨。

```json
{"rate":48000,"tracks":[
  {"file":"vocals.wav","gain":1.5,"highpass":70,"eq":[[300,-1,1]],"compress":[-18,2,20,140],"room":0.05},
  {"file":"music.wav","gain":-0.5,"pan":0,"offset":0}
]}
```

## 验收

复查 report.json 的时长、LUFS、dBTP、满刻度采样数和左右声道相关性。MP3 转码可能出现新峰值，若超过用户上限则降低 --peak 并从源文件重做。静音或过短素材可能没有可测响度。LRA 对极短音频参考价值有限。不要把测量改善等同于听感改善。

交付最终 WAV、按需 MP3、工程清单和 report.html 链接。保留同目录下的 listen-*.wav，供浏览器切换等响度试听（最长 30 秒，--start 为秒）。试听文件经过衰减，不能当成母带。说明关键参数、实际达到的指标和仍需试听的部分。