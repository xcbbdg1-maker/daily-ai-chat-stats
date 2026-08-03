---
name: daily-ai-chat-stats
description: 按日、周、月、年累计统计 Codex、Claude Code（CLI、VS Code 扩展与 Claude Desktop 本地代理）和 Gemini CLI 中的人类可见对话字数、消息数与会话数，并可打开置顶桌面小窗实时观察增长。用户询问今天或本周、本月、本年和 AI 聊了多少字、各平台对话量、每日 AI 使用统计、桌面悬浮统计、实时字数增长或定时统计时使用。
---

# 每日 AI 对话统计

从本地会话日志读取统计，只计算用户与 AI 在界面中可见的文字。默认排除系统提示、开发者指令、思考过程、工具调用与结果、附件正文、命令回显和子代理内部对话。

以下所有 `scripts/...` 路径都相对于本 `SKILL.md` 所在目录解析；不要假定用户当前 workspace 中存在同名目录。执行时使用解析后的绝对路径，或把工作目录设为本 Skill 根目录。

## 执行流程

1. 运行统计脚本；默认日期是 `Asia/Shanghai` 时区的今天：

   ```powershell
   python "$env:USERPROFILE/.codex/skills/daily-ai-chat-stats/scripts/chat_stats.py"
   ```

2. 用户指定日期时传入 ISO 日期：

   ```powershell
   python "$env:USERPROFILE/.codex/skills/daily-ai-chat-stats/scripts/chat_stats.py" --date 2026-08-02
   ```

3. 需要机器可读结果时输出 JSON：

   ```powershell
   python "$env:USERPROFILE/.codex/skills/daily-ai-chat-stats/scripts/chat_stats.py" --format json --output daily-chat-stats.json
   ```

4. 统计周一至指定日期、月初至指定日期或年初至指定日期：

   ```powershell
   python "$env:USERPROFILE/.codex/skills/daily-ai-chat-stats/scripts/chat_stats.py" --period week
   python "$env:USERPROFILE/.codex/skills/daily-ai-chat-stats/scripts/chat_stats.py" --period month
   python "$env:USERPROFILE/.codex/skills/daily-ai-chat-stats/scripts/chat_stats.py" --period year
   ```

5. 一次扫描同时输出日、周、月、年：

   ```powershell
   python "$env:USERPROFILE/.codex/skills/daily-ai-chat-stats/scripts/chat_stats.py" --period all
   ```

6. 将脚本输出完整转述给用户，明确缺失或没有会话的来源。不要把“未安装/无本地目录”说成“该周期零对话”。

## 实时桌面小窗

打开置顶小窗；默认每 10 秒进行一次日志扫描，同时显示今日、本周、本月、本年累计。每个平台均显示日/周/月/年四档数字；今日总计另保留用户/AI、较上次和本次打开后的增长量：

```powershell
pythonw "$env:USERPROFILE/.codex/skills/daily-ai-chat-stats/scripts/live_chat_stats.py"
```

小窗刷新时通过无控制台子进程调用现有统计器，不复制解析逻辑。刷新失败或超时时保留上次成功结果并提示数据可能已过期；跨午夜自动切换日期并重建增长基线。默认置顶，可在窗口中取消。

用户要求放到桌面时，创建或更新桌面快捷方式；加 `-Launch` 可在安装后立即打开：

```powershell
& "$env:USERPROFILE/.codex/skills/daily-ai-chat-stats/scripts/install_desktop_shortcut.ps1" -Launch
```

桌面快捷方式不等于任务栏固定。不要承诺自动固定到任务栏；需要时提示用户右键快捷方式手动固定。

## 统计口径

- “对话字数”默认指非空白 Unicode 字符数；同时报告包含空格和换行的字符数。
- 日累计只含锚点日；周累计从所在周周一开始，月累计从当月 1 日开始，年累计从当年 1 月 1 日开始，均累计至锚点日且包含首尾日期。
- 按每条消息的时间戳换算到指定时区，不按文件修改时间判断日期。
- 默认统计主会话；只有用户明确要求时才使用 `--include-agents` 纳入子代理。
- Claude Code CLI、VS Code 扩展与 Claude Desktop 本地代理（Code/Cowork）的真实人工输入均计入；工具回传、任务通知、IDE 自动注入、Desktop 审计镜像和本地命令默认排除。使用 `--include-commands` 可纳入斜杠/本地命令。
- Gemini CLI 默认统计曾实际出现过的消息，包括后来被 rewind 的分支；使用 `--gemini-history-mode retained` 可只统计当前保留的会话分支。
- 报告默认省略本地日志路径；仅在明确需要排障时使用 `--include-paths`。
- 只输出汇总数字，不回显对话正文。

## 数据源与边界

- Codex：`~/.codex/sessions/**/*.jsonl`
- Claude Code CLI 与 VS Code 扩展：`~/.claude/projects/**/*.jsonl`
- Claude Desktop 本地代理（Code/Cowork）：自动发现 `%APPDATA%/Claude/local-agent-mode-sessions` 与 Windows Store 沙盒中的同名目录，只读取其中 `.claude/projects/**/*.jsonl`，不读取 `audit.jsonl`
- 普通 Claude Desktop/Web 对话没有官方、稳定、完整的实时本地 transcript；Chromium 缓存只可能含当前打开的部分会话，不作为累计统计来源。如需补齐普通聊天历史，使用 Claude 的官方数据导出后另行导入，不把缓存误报成完整历史。
- Gemini CLI 主会话：`~/.gemini/tmp/**/chats/session-*.jsonl`，兼容旧版 `.json`；启用 `--include-agents` 时也读取 `chats/<parent>/*.jsonl` 子代理会话
- Gemini 网页版和手机端不会写入 Gemini CLI 目录，无法实时自动统计；如需覆盖，只能另行导入 Google Takeout 数据。

遇到格式变化、重复记录或平台差异时，先阅读 [references/log-formats.md](references/log-formats.md)。

## 验证

修改脚本后必须运行：

```powershell
python "$env:USERPROFILE/.codex/skills/daily-ai-chat-stats/scripts/test_chat_stats.py"
python "$env:USERPROFILE/.codex/skills/daily-ai-chat-stats/scripts/test_live_chat_stats.py"
python "$env:USERPROFILE/.codex/skills/daily-ai-chat-stats/scripts/live_chat_stats.py" --smoke-test
python "$env:USERPROFILE/.codex/skills/.system/skill-creator/scripts/quick_validate.py" "$env:USERPROFILE/.codex/skills/daily-ai-chat-stats"
```

桌面小窗只在用户打开后运行，不会随 Windows 自动启动。只有用户明确要求后，才创建开机启动或操作系统定时任务。
