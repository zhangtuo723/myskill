# My Skills

个人 Agent Skills 集合。每个 Skill 在 [skills/](skills/) 下独占一个目录，以 `SKILL.md` 为入口。

## 目录

```text
skills/                 存放已收录的 Skill
templates/
└── SKILL.md.template   新建 Skill 时使用的模板
```

## 添加第一个 Skill

在仓库根目录打开 PowerShell，把 `my-skill` 换成实际名称。名称使用小写字母、数字和连字符。

```powershell
$name = 'my-skill'
New-Item -ItemType Directory -Path "skills/$name" -ErrorAction Stop
Copy-Item -LiteralPath 'templates/SKILL.md.template' -Destination "skills/$name/SKILL.md"
```

打开新文件，将 `name` 改成目录名，填写适用场景和操作步骤。按需添加 `scripts/`、`references/` 或 `assets/`，并在 `SKILL.md` 中用相对路径引用。
