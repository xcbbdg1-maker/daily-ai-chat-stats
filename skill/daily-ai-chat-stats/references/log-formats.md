# 本地会话日志口径

## 共同原则

统计器只提取人类可见文本，统一把 `CRLF`/`CR` 换行规范为 `LF`。结果包含：消息数、会话数、所有字符、非空白字符、中日韩统一表意文字数量和拉丁词数。

时间戳转入所选 IANA 时区。无法解析的记录会计入解析警告，不会阻断其他平台。

## Codex

主来源是 `~/.codex/sessions/**/*.jsonl` 中：

- `type=event_msg, payload.type=user_message`
- `type=event_msg, payload.type=agent_message`

不要同时读取 `response_item` 的 `message`，因为它与可见事件重复，并可能包含 system/developer 上下文。根据与文件名 UUID 匹配的 canonical `session_meta.payload.id` 识别会话；`thread_source=subagent`、`agent_path`、`parent_thread_id` 或含 `subagent` 的 source 均表示子代理。

Codex 的 fork/replay 会复制 turn、改写顶层事件时间，甚至只重放原 turn 的一部分可见消息。将 `user_message` 与下一条 `task_started` 配对，以 `turn_id` 去重，并用 `started_at` 作为整个 turn 的日期；assistant 以 `turn_id + phase + 正文哈希 + 同文出现次数` 去掉跨文件 replay，避免序号因删减而漂移。旧版或中断日志无法配对时才回退到事件自身时间，并报告审计项。会话目录只是创建日期，必须递归扫描全部历史目录。

## Claude Code 与 Claude Desktop 本地代理

主来源是 `~/.claude/projects/**/*.jsonl`：

- 用户：`type=user, message.role=user`
- AI：`type=assistant, message.role=assistant`

只读取字符串内容或 `type=text` 的内容块。忽略 `thinking`、`tool_use`、图片和文档；用户记录只要含 `tool_result` 内容块就整条排除，避免把工具回传旁的辅助文本误认为人工输入。默认排除 `isSidechain=true`、`isMeta=true`、IDE 注入及本地命令记录。

VS Code 扩展也把会话写入同一目录，其真实人工输入带有 `promptSource=sdk` 与 `entrypoint=claude-vscode`。只接受 `origin.kind=human`；为兼容尚未写入 `origin` 的旧版扩展记录，也接受缺失 `origin` 的同一 entrypoint，再继续应用内容过滤。明确的任务通知、其他 SDK entrypoint、工具回传和子代理记录均不计入。对开头的 `<ide_opened_file>`、`<ide_selection>` 自动上下文块，只删除标签及块内内容；若后面仍有人工正文则保留，整条只含 IDE 块时不计入。不要因为 `promptSource=sdk` 一项就排除所有 VS Code 人工输入。

Claude Desktop 的 Code/Cowork 本地代理把 transcript 写在 `local-agent-mode-sessions/**/.claude/projects/**/*.jsonl`。Windows Store 版位于 `%LOCALAPPDATA%/Packages/Claude_*/LocalCache/Roaming/Claude/local-agent-mode-sessions`，非 Store 版通常位于 `%APPDATA%/Claude/local-agent-mode-sessions`。真实人工输入带 `promptSource=sdk`、`entrypoint=local-agent` 与 `origin.kind=human`；这三项必须同时满足。`audit.jsonl`、`queue-operation`、`last-prompt` 和 attachment 事件不作为独立消息读取，避免与正式 transcript 重复或把附件正文算入。

普通 Claude Desktop/Web 聊天可能在 Chromium IndexedDB 中缓存当前打开的部分会话，但缓存不是完整历史、会被替换或清理，格式也不是 Anthropic 承诺的接口，因此不作为实时累计来源。完整普通聊天历史应以 Claude 官方数据导出为准。

`message.id` 会被同一次 API 回复中的多个独立块共用，不能作为记录级去重键。用户与 assistant 均优先使用外层 `sessionId + uuid`（其次 `promptId`）去重，并额外以 `sessionId + role + timestamp + 文本哈希` 去掉跨日志镜像；缺少记录 ID 时使用时间戳与文本哈希。

`~/.claude/history.jsonl` 只是一部分输入历史，不足以统计完整双方对话，因此不作为主来源。

## Gemini CLI

当前格式位于 `~/.gemini/tmp/<project_hash>/chats/`，主会话为 `session-*.jsonl`；旧版为完整的 `session-*.json`。消息类型为 `user` 与 `gemini`。

- 用户消息优先读取 `displayContent`，避免把 `@文件` 展开后的附件正文误算成用户输入；不存在时读取 `content`。
- AI 消息读取 `content`。
- `content` 为 Part 列表时只读取字符串和带 `text` 字段的文本 Part。
- 忽略 `thoughts`、`toolCalls`、`tokens`、函数调用/响应、媒体和摘要。
- `kind=subagent` 或位于主 `chats` 目录下一层子目录中的会话默认为子代理。

JSONL 是追加记录：相同消息 `id` 的后续记录会替换早期版本。`$set.messages` 可重建当前消息集合，`$rewindTo` 会删除回退点及其后的当前分支。默认 `emitted` 模式保留曾经出现过的唯一消息；`retained` 模式严格重放当前分支。

官方实现参考：

- [Gemini CLI session management](https://github.com/google-gemini/gemini-cli/blob/main/docs/cli/session-management.md)
- [chatRecordingService.ts](https://github.com/google-gemini/gemini-cli/blob/main/packages/core/src/services/chatRecordingService.ts)
- [chatRecordingTypes.ts](https://github.com/google-gemini/gemini-cli/blob/main/packages/core/src/services/chatRecordingTypes.ts)

Gemini 网页版/手机端不写入此目录。Google Takeout 可导出 Gemini Apps 活动，但它不是实时本地数据源。
