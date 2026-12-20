# 版本兼容与本机验证

来源：[aigc_line 中的 jianying-draft](https://github.com/zhangtuo723/aigc_line/tree/main/resources/claude-plugin/skills/jianying-draft)。随包 `api-reference.md` 以 0.3.0 为基础，实际运行环境的版本可能不同。

生成草稿前，用实际将运行脚本的解释器检查版本和接口：

```python
import inspect
from importlib.metadata import version
import pyJianYingDraft as draft

print(version("pyJianYingDraft"))
print(inspect.signature(draft.DraftFolder.create_draft))
print(inspect.signature(draft.VideoSegment))
print(hasattr(draft, "TrackSpec"))
```

pyJianYingDraft 0.2.5 支持普通草稿创建、素材剪辑、字幕、特效及明文模板。该版本没有 `TrackSpec` 和 `append_tracks`，建轨道使用 `script.add_track(draft.TrackType.video, "main")`。普通剪辑可以沿用已有环境。

兼容两个接口的建轨道方式：

```python
if hasattr(draft, "TrackSpec") and hasattr(script, "append_tracks"):
    script.append_tracks([draft.TrackSpec(draft.TrackType.video, "main")])
else:
    script.add_track(draft.TrackType.video, "main")
```

`fallback_loader`、`maintrack_adsorb`、`insert_track`、`TrackRef` 等以本机签名为准。未提供的功能不得直接调用。新版加密模板不能用旧版 JSON 加载器强行读取；新建草稿通常不需要模板加载功能。

默认通过文件和 Python API 生成草稿，不启动或控制剪映 App。草稿生成成功不等于剪映 GUI 已打开验证或已从剪映导出。若另外生成 FFmpeg 预览，明确标记为草稿时间轴预览。只有用户另行明确要求操作 App 或 GUI 导出时，才考虑对应自动化方式。
