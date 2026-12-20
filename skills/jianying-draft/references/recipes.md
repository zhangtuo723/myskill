# 顺序拼接视频的草稿示例

适合把已确定的多个视频按用户要求排列，保留每段自带音频。使用用户确认的尺寸、fps 和素材范围，不默认拉伸、变速、加滤镜或转场。

```python
from pathlib import Path
import pyJianYingDraft as draft

draft_root = Path(r"<已确认的剪映草稿根目录>")
folder = draft.DraftFolder(str(draft_root))
script = folder.create_draft("独立新草稿名称", 2048, 1152, fps=24, allow_replace=False)
if hasattr(draft, "TrackSpec") and hasattr(script, "append_tracks"):
    script.append_tracks([draft.TrackSpec(draft.TrackType.video, "main")])
else:
    script.add_track(draft.TrackType.video, "main")

cursor_us = 0
for file_path, duration_us in clips:  # clips 来自真实素材；duration_us 是微秒整数
    material = draft.VideoMaterial(str(Path(file_path).resolve()))
    if duration_us > material.duration:
        raise ValueError("选择的来源范围超出素材时长")
    segment = draft.VideoSegment(
        material,
        draft.Timerange(cursor_us, duration_us),
        source_timerange=draft.Timerange(0, duration_us),
        speed=1.0,
        volume=1.0,
    )
    script.add_segment(segment, "main")
    cursor_us += duration_us
script.save()
```

实际运行生成脚本后，检查 `draft_content.json` 中片段顺序、目标起点、来源范围、素材路径和总时长。验证素材文件存在，不把 JSON 验证描述为 App 验证。若要将草稿安装到不同目录，素材路径必须指向安装后的可用位置；也可以使用稳定的工作区绝对路径。

字幕可用 `script.import_srt()` 导入实际校对好的 SRT。没有对白时间码时不要根据剧情文本臆造精确同步。特效、字体和转场先用随包的 `scripts/list_metadata.py` 查枚举；用户没有要求时，简单拼接即可。
