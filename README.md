# My Skills

个人 Agent Skills 集合。每个 Skill 在 [skills/](skills/) 下独占一个目录，以 `SKILL.md` 为入口。

## 已收录的技能

| Skill | 用途 |
| --- | --- |
| [video-download](skills/video-download/SKILL.md) | 在 Chrome 中定位网页视频，检查来源，下载已获授权的直连、HLS 或 DASH 点播，并合成 MP4 或 MKV。 |
| [jianying-draft](skills/jianying-draft/SKILL.md) | 用 Python 生成可编辑的剪映专业版草稿，支持多段素材拼接、字幕、转场、关键帧和模板替换。 |
| [huabudazi](skills/huabudazi/SKILL.md) | 使用画布搭子 CLI 打开独立画布，按项目主题生成和修改 React 页面，检查预览并导出设计稿。 |

## 使用画布搭子

[huabudazi](skills/huabudazi/) 是 [画布搭子 CLI](https://github.com/zhangtuo723/huabudazi) 的配套 Skill。先按 CLI 仓库的说明安装 0.3.2 或更新版本的画布搭子，再在本仓库根目录执行下面的命令。使用当前源码目录运行 CLI 时，可将命令中的 `huabudazi` 换成 `node "画布搭子仓库路径/bin/huabudazi.js"`。

```sh
huabudazi skill install --from .
```

新开一个 Codex 会话，用 `$huabudazi` 调用。Agent 会打开项目专属链接、按页面显示进度，并复用项目设计系统。

> 用 `$huabudazi` 新建一个旅行日记画布，用山野青苔主题设计路线列表和详情页，检查首屏和跳转。

## 使用视频下载

在仓库根目录运行以下命令。需要 Python 3.10+、Google Chrome 和 Playwright。保存成片还需要 FFmpeg 与 ffprobe。

```powershell
python -m pip install playwright
python -X utf8 skills/video-download/scripts/download.py "播放页URL" --inspect
python -X utf8 skills/video-download/scripts/download.py "播放页URL" -o "成片.mp4"
```

第二条命令只检查来源。第三条命令会下载并合并视频，不覆盖已有文件。也可以将整个 [video-download 目录](skills/video-download/) 安装到个人技能目录，使用 `$video-download` 调用。

运行 `python tests/test_video_download.py -v` 可用本机生成的无声样片验证下载和合并流程。测试页面只在本机提供服务。

## 使用剪映草稿

将整个 [jianying-draft 目录](skills/jianying-draft/) 安装到个人技能目录。首次使用时，在运行脚本的 Python 环境中安装 `pyJianYingDraft`。可在仓库根目录查询当前版本支持的转场。

```powershell
python -m pip install pyJianYingDraft
python skills/jianying-draft/scripts/list_metadata.py transitions --search 故障
```

> 用 `$jianying-draft` 把这两段视频按顺序拼接，导入我提供的 SRT 字幕，保存为新的剪映草稿。

默认只生成草稿。素材需保留在草稿引用的路径，方便在剪映中继续编辑。详见[顺序拼接示例](skills/jianying-draft/references/recipes.md)和[版本兼容说明](skills/jianying-draft/references/compatibility.md)。

## 目录

```text
skills/                 存放已收录的 Skill
templates/
└── SKILL.md.template   新建 Skill 时使用的模板
```

## 添加新 Skill

在仓库根目录打开 PowerShell，把 `my-skill` 换成实际名称。名称使用小写字母、数字和连字符。

```powershell
$name = 'my-skill'
New-Item -ItemType Directory -Path "skills/$name" -ErrorAction Stop
Copy-Item -LiteralPath 'templates/SKILL.md.template' -Destination "skills/$name/SKILL.md"
```

打开新文件，将 `name` 改成目录名，填写适用场景和操作步骤。按需添加 `scripts/`、`references/` 或 `assets/`，并在 `SKILL.md` 中用相对路径引用。
