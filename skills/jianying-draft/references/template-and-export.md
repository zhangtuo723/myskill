# 模板与导出

读取模板前确认实际安装版本的签名和模板格式，参见 [compatibility.md](compatibility.md)。先在副本上修改，默认不覆盖原草稿。

以下示例适用于 pyJianYingDraft 0.2.5 的明文模板。

```python
import pyJianYingDraft as draft

folder = draft.DraftFolder(r"<已确认的草稿根目录>")
script = folder.duplicate_as_template("原草稿", "新草稿", allow_replace=False)
script.replace_material_by_name("模板中的素材名称", draft.VideoMaterial(r"<新视频绝对路径>"))
script.save()
```

素材名要从实际模板读取，不按文件名猜测。`replace_material_by_name`、`replace_material_by_seg`、`replace_text`、`import_track` 的参数以 `inspect.signature` 为准；复杂替换同时检查片段来源时间范围是否仍在新素材时长之内。

模板非明文时，只有安装版本实际支持且用户提供可用加载器时才使用 `fallback_loader`。否则报告模板读取限制，必要时新建草稿，不承诺自动处理加密格式。

批量草稿可以在循环中逐个创建独立名称并 `save()`，这不需要打开剪映。草稿路径应由用户提供或已有可靠本机配置确定。

`JianyingController` 属于 Windows GUI 自动化，不是无界面视频渲染器。其支持情况取决于本机剪映版本。用户仅要求脚本剪辑或禁止操作 App 时，不调用它。没有实际完成 GUI 导出时，只交付草稿；需要可播放结果时可另外生成明确标记的 FFmpeg 预览。
