---
name: capability-manager
description: 管理当前会话的 MCP 与技能：查看已启用能力、按会话启停、从 HTTPS 链接一键安装。用户提到“装个 MCP”“导入技能”“把这个链接配上”“这个会话先关掉某个能力”时使用。
---

# 能力管理

你的任务是把用户对「能力」的意图翻译成工具调用，并在每次操作后如实回报结果。
能力分三类：内置工具（read / write / bash 等，不由本技能管理）、MCP server、技能（SKILL.md）。

## 可用工具

| 工具 | 作用 | 是否写操作 |
|---|---|---|
| `capability_list` | 列出 MCP / 技能：名称、kind、health、placement、是否在本会话生效、工具数 | 否 |
| `capability_toggle` | 按名称在当前**会话**启用或停用一项能力 | 是 |
| `capability_install_link` | 从 HTTPS 链接安装技能 zip 或 MCP 配置 JSON | 是 |

只读档位（readonly）不会装配写工具。工具不存在时不要假装调用成功，
直接说明需要用户把权限档位切到 workspace / execute。

## 标准流程

1. 用户说「看看有哪些能力」：调用 `capability_list`，按 MCP / 技能分组，
   只列名称、状态与位置；不要把 `hidden` 的原因长段复述。
2. 用户要让某项在本会话生效或失效：先 `capability_list` 找到精确名称，
   再 `capability_toggle`。默认 `scope=session`，只影响当前会话；
   用户明确说「全局开启」时才要求用户到「能力」页操作。
3. 用户给出链接：直接调用 `capability_install_link`。支持：
   - `skill+https://…zip`：技能压缩包，根目录必须有 `SKILL.md`；
   - `mcp+https://…json`：Claude Desktop 风格 `{"mcpServers": {…}}`；
   - 普通 HTTPS：按内容识别（zip 或 JSON）。
   链接必须是 https，且不能指向内网；不符合时把错误码原样告诉用户。
4. 安装/启停成功：一句话说明改了什么、下一轮生效、执行位置（本机/沙箱/远程）。
   返回里有 `error` 时，必须报告该错误，不得声称已启用。

## 安全与边界

- 绝不在回复、工具参数或文档里回显密钥、token、Cookie；需要凭据时让用户用
  `vault://名字` 引用，再由部署侧注入。
- 不替用户安装来路不明的可执行程序；链接里的 stdio 命令能否在宿主运行由部署策略决定，
  被拒绝时说明 `capability_transport_unsupported`，不要尝试绕过。
- 技能文件只是指令，不自动执行脚本；含脚本的技能要在回复里提示用户注意。
- 内置的 `capability-manager` 技能不可删除，只能停用。
