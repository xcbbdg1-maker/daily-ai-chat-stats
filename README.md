# daily-ai-chat-stats

一个本地优先的 Codex Skill：按日、周、月、年统计 Codex、Claude 和 Gemini CLI 中的人类可见对话字符数、消息数与会话数，并提供可置顶的实时桌面小窗。

## 特性

- 同时显示日、周、月、年累计，以及用户/AI 分项。
- 覆盖 Codex、Claude Code CLI、Claude VS Code 扩展、Claude Desktop Code/Cowork 和 Gemini CLI。
- 默认排除系统提示、思考过程、工具调用与回传、附件正文、IDE 自动注入、任务通知和子代理内部对话。
- 按消息时间戳和指定时区归属日期，不使用文件修改时间猜测。
- 桌面小窗默认每 10 秒刷新，支持置顶与跨午夜自动切换。
- 统计在本机完成，不上传会话数据，也不会输出对话正文。

## 安装为 Codex Skill

要求 Python 3.10+；桌面快捷方式功能要求 Windows、PowerShell 和 Tkinter。

```powershell
git clone https://github.com/xcbbdg1-maker/daily-ai-chat-stats.git
Set-Location .\daily-ai-chat-stats
$target = Join-Path $env:USERPROFILE '.codex\skills\daily-ai-chat-stats'
New-Item -ItemType Directory -Path $target -Force | Out-Null
Copy-Item -Path '.\skill\daily-ai-chat-stats\*' -Destination $target -Recurse -Force
```

重启 Codex 后即可通过 `$daily-ai-chat-stats` 使用。

## 命令行使用

进入 `skill/daily-ai-chat-stats` 后运行：

```powershell
# 今天
python .\scripts\chat_stats.py

# 一次输出日、周、月、年
python .\scripts\chat_stats.py --period all

# 指定日期和时区
python .\scripts\chat_stats.py --period all --date 2026-08-03 --timezone Asia/Shanghai

# JSON 输出
python .\scripts\chat_stats.py --period all --format json
```

统计器不会输出对话正文，并默认省略本地数据源路径。如需本机排障，可显式添加 `--include-paths`；桌面小窗始终只保留汇总指标。

## 实时桌面小窗

```powershell
pythonw .\scripts\live_chat_stats.py
```

创建桌面快捷方式并立即打开：

```powershell
powershell.exe -NoProfile -ExecutionPolicy Bypass `
  -File .\scripts\install_desktop_shortcut.ps1 -Launch
```

快捷方式会正常显示窗口，并允许在小窗内切换“窗口置顶”。

## 数据源与边界

| 平台 | 默认本地来源 | 覆盖范围 |
|---|---|---|
| Codex | `~/.codex/sessions/**/*.jsonl` | 主会话；子代理默认排除 |
| Claude | `~/.claude/projects/**/*.jsonl` | CLI 与 VS Code |
| Claude Desktop | 自动发现 `local-agent-mode-sessions` | Code/Cowork 本地代理；审计镜像默认排除 |
| Gemini CLI | `~/.gemini/tmp/**/chats/session-*` | 当前及兼容旧版会话格式 |

普通 Claude Desktop/Web 聊天和 Gemini 网页版不会提供稳定、完整的实时本地 transcript，因此不纳入默认累计。完整历史需要通过相应平台的数据导出后另行导入。

详细格式、去重和过滤规则见 [`log-formats.md`](skill/daily-ai-chat-stats/references/log-formats.md)。

## 测试

```powershell
python .\skill\daily-ai-chat-stats\scripts\test_chat_stats.py
python .\skill\daily-ai-chat-stats\scripts\test_live_chat_stats.py
python .\skill\daily-ai-chat-stats\scripts\live_chat_stats.py --smoke-test
```

## 许可

本仓库目前未附开源许可证。代码公开可见，但未默认授予复制、修改或再分发权利。
