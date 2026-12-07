# SPEC-0026：一工作区一沙箱 —— 工作区与 OpenSandbox 的 1:1 绑定与代码通道

- 状态：已实现（PR #186，`feat/workspace-sandbox`）
- 日期：2026-12-03
- 基线：`main 6dff3b5`
- 关系：承接 SPEC-0021（工作区：一工作区一代码库）与 SPEC-0019（OpenSandbox 执行面）。
  **本方案修的是两份方案交界处的断裂**：SPEC-0021 假定「执行目录 = 代码所在」，
  SPEC-0019 则明确「OpenSandbox 没有 bind mount，宿主目录降级为稳定键」。
  两句话合在一起就是：当前 `mode=opensandbox` 下，工作区在沙箱里是个空目录。
- 范围：`execution/{boundary,manager,target}.py`、`config/schema.py`、
  `config/store/registry.py`、`workspace/{models,service,store,creation,git,sessions}.py`、
  `workspace/adapters/{http,bindings}.py`、`storage/repository/db.py`、
  `conversation/runtime/{assembly,workspace_note}.py`、
  `docker/sandbox.Dockerfile`、`web/src/pages/workspaces/**`、新增测试与文档
- 触发来源：操作者明确要求「一个工作区对应一个 opensandbox 工作区，工作树独立仓库」。

---

## 0. 一句话结论

现在「一工作区一沙箱」只是**共用了一个路径哈希当 key**（`boundary.py:56-66`），
沙箱里既没有代码也没有登记；本方案把这条关系改成**显式、落库、可重建的 1:1 绑定**，
并补上两条单向通道：**宿主 git bundle → 沙箱 `/workspace/repo`**（seed），
**沙箱 `git diff` → 宿主 artifacts**（回灌）。每个会话在沙箱内各开一棵 `git worktree`，
于是「一工作区 = 一沙箱 = 一仓库」，「一会话 = 一工作树」。

---

## 1. 现状：七处断裂（全部带证据）

| 编号 | 断言 | 证据 | 后果 |
|---|---|---|---|
| E-1 | **代码根本不进沙箱** | `boundary.py:82-116` 的 `build_opensandbox_workspace` **没有** `host_workdir` 参数；`manager.py:203-220` 也不传；对照 `boundary.py:34-50` 的 docker 分支明确写着「`host_workdir` 是 bind mount 的宿主来源」（`_docker_workspace.py:79-80`）。`build_target` 对 opensandbox 恒给 `/workspace`（`target.py:99-111`） | 绑了工作区、Agent 在沙箱里只看到框架建的 `data/ skills/ sessions/`，仓库文件一个都没有。**当前 opensandbox + 工作区是「空仓库 + 假身份」** |
| E-2 | 绑定是哈希推的，不落库 | `opensandbox_workspace_id()` = `sha256(realpath)[:16]`（`boundary.py:56-66`）；`workspaces` 表只有 `root_path`（`db.py:232-249`）；`ExecutionTarget.sandbox_id` 只活在内存（`target.py:108`） | 进程重启后靠平台 metadata 反查（`_opensandbox_workspace.py:220-236`）；工作区被删/移动 → 哈希变 → 旧沙箱成孤儿，再也定位不到 |
| E-3 | 两个生命周期差三个数量级 | 工作区是长期资产：`archive/restore`、长期记忆、删除补丁（`service.py:158-216`）；沙箱是临时的：`close()` 只是 `pause()`（`_opensandbox_workspace.py:172-184`），创建时 `timeout` = `timeout_seconds`（默认 1800s，`_opensandbox_workspace.py:262-275`），到期平台回收 | 把唯一副本放沙箱 = 半小时后代码消失。**这是本方案必须做「宿主权威」的硬理由** |
| E-4 | 一个工作区的 N 个会话共用一棵树 | `execution_for()` 按 `workspace.root_path` 取执行面（`bindings.py:43-61`），同工作区所有会话拿到同一个 `ExecutionTarget` | 两会话并发改同一文件无隔离；模型侧只靠框架 `instructions` 里一句「prefer git worktree」自觉 |
| E-5 | 身份说明说错目录 | `workspace_note.py` 的 `_BOUND` 把 `root_path` 写成「执行目录」 | opensandbox 下模型被明确告知一个它**看不见**的宿主路径，等于把 E-1 变成「模型撒谎」 |
| E-6 | 黄金镜像没装 git | `docker/sandbox.Dockerfile:24-26` 只装 `curl ca-certificates ripgrep` | 任何 seed/worktree/patch 方案在默认镜像上都会 `git: not found` |
| E-7 | `required` 回落会造出第二份真相 | `manager.py:347-364` 初始化失败时 `_create("local", host, ...)` 回落宿主；而宿主 `root_path` 里恰好有代码 | 同一工作区在「沙箱可用」与「沙箱不可用」两种时刻跑在两份不同的文件树上，改动互不可见 |

**结论**：方案不是「把两个模块接起来」，而是先要回答「谁是权威副本」，
否则任何同步实现都会在 E-3 上塌掉。

### 1.1 先排除一个看起来更简单的做法：直接挂载

「把工作区目录 bind mount 进沙箱」是 docker 模式的做法（`build_docker_workspace` 的
`host_workdir`），在 opensandbox 上**做不到**：`OpenSandboxWorkspace.__init__` 的签名里
没有 `host_workdir`（对照 `DockerWorkspace.__init__` 有），沙箱跑在远端服务里，
宿主文件系统不在它的可见范围内。SPEC-0019 §1.3 已经把这个事实写成设计前提：

> `host_workdir` 语义降级为「稳定键 + 审计标签」。OpenSandbox 没有 bind mount：
> 工作区文件只存在于沙箱内，宿主目录既不被挂载也不保存副本。

所以「让代码进沙箱」只有三条路：**搬运（seed）**、**沙箱内自取（远端 clone）**、
**改框架（自己实现挂载）**。第三条要 fork OpenSandbox 或写文件同步代理，超出非目标；
第二条要求沙箱能出网访问 git host（默认 `network_policy` 不一定放行，且私有仓库要凭据）；
本方案选第一条，并把第二条作为超大仓库的替代提示（§6.4）。

---

## 2. 术语与权威副本（本方案的地基）

| 术语 | 含义 |
|---|---|
| **权威副本（authority）** | 唯一可信的那份代码。所有 diff、导出、删除补丁、审计都以它为准 |
| **seed** | 从权威副本到沙箱的一次性单向搬运（不回流） |
| **patch 回灌** | 从沙箱把改动以 patch 形式写回宿主的 artifact 目录，供人取用 |
| **epoch** | 同一工作区的第 N 个沙箱实例。沙箱被回收 / 换镜像 / 手动重建都会 +1 |
| **lost** | 平台已回收沙箱（`list_sandbox_infos` 查不到），但工作区仍 active |

### 2.1 决断 D1：宿主是权威副本，沙箱是执行副本

| 维度 | 宿主权威（**采纳**） | 沙箱权威（不采纳） |
|---|---|---|
| 沙箱被平台 TTL 回收 | 代码仍在，重建后重新 seed | **代码永久消失**（E-3） |
| 前端看 diff / 导出 patch | 直接读宿主 | 必须先下载，沙箱不在就没了 |
| 删除留证（I5 的 delete patch） | 已有机制可复用 | 需要新写一套 |
| 审计「这轮改了哪个仓」 | `run.workspace_id` + 宿主 commit | 只剩 sandbox_id |
| 双向同步冲突 | 不存在（单向） | 必须有冲突合并与锁 |

**因此**：`workspace.authority` 只提供 `host` 一个合法值（字段保留是为了未来扩展与显式声明），
配置里写 `sandbox` 直接 400。不做「看起来支持实际做不到」的开关。

> 如果将来确实需要「沙箱为家」（例如平台提供持久卷 + 快照），必须同时满足
> 「沙箱存储不计 TTL」与「可导出」，否则 E-3 会原样复发。这条写进 §16 开放问题。

---

## 3. 目标与非目标

### 3.1 目标

1. 一个工作区**恰好**对应一个沙箱实例；绑定关系落库，`sandbox_id` 可查、可审计、可重建。
2. 工作区创建后，**沙箱内 `/workspace/repo` 是这个工作区的仓库**，有完整 git 历史与分支。
3. 每个会话在沙箱内有**自己的 worktree**，两会话并发不共享文件。
4. 沙箱丢失（平台回收 / 换镜像 / 手动删）后，**一次操作可重建并恢复代码**，且丢失期间的改动有 patch 兜底。
5. 删除 / 归档工作区时，沙箱被显式收敛（销毁或标记），不留孤儿。
6. `mode=local` / `mode=docker` 行为**逐字节不变**；`mode=auto` 落到 local 时工作区仍可用（今天的行为）。
7. 模型拿到的「执行目录」在这三种情况下都是它真正看得见的路径。

### 3.2 非目标

- 不做双向实时同步（不挂 fsnotify、不做远端 FUSE 挂载）。
- 不做容器 / 沙箱预热池（沿用 SPEC-0019 §7.4 的结论）。
- 不 fork OpenSandbox，不读它的私有字段；只用 `WorkspaceBase` / `OpenSandboxBackend` 的公开方法。
- 不做多 owner 协作与配额（沿用 SPEC-0021 §2.2）。
- 不把评测 case 的临时目录接进来（SPEC-0019 §9 的 O-1 仍独立处理）。
- 不承诺「沙箱内进程逃逸防护」——隔离强度仍是 SPEC-0019 §11 的口径。

---

## 4. 对象模型与存储

### 4.1 新表 `workspace_sandboxes`（1:1）

```sql
CREATE TABLE IF NOT EXISTS workspace_sandboxes (
    workspace_id   TEXT PRIMARY KEY REFERENCES workspaces(id) ON DELETE CASCADE,
    -- 平台返回的真实实例 id（OpenSandboxWorkspace.sandbox_id property）。
    -- 空串 = 还没创建过（惰性），不是错误。
    sandbox_id     TEXT NOT NULL DEFAULT '',
    -- 复用键：作为 OpenSandbox 的 workspace_id 写进沙箱 metadata。
    -- 新记录 = workspaces.id；老记录保留旧的路径哈希，用于一次性 attach 迁移。
    bind_key       TEXT NOT NULL DEFAULT '',
    -- none | provisioning | ready | paused | lost | deleting
    state          TEXT NOT NULL DEFAULT 'none'
                   CHECK (state IN ('none','provisioning','ready','paused','lost','deleting')),
    image          TEXT NOT NULL DEFAULT '',
    epoch          INTEGER NOT NULL DEFAULT 0,
    -- seed 内容的指纹（宿主侧 git head + 工作区 dirty 摘要），用于判断是否需要重播
    seed_digest    TEXT NOT NULL DEFAULT '',
    seeded_at      TEXT,
    last_sync_at   TEXT,
    -- 最近一次失败的原因码，成功后清空
    error_code     TEXT NOT NULL DEFAULT '',
    updated_at     TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_workspace_sandboxes_sid
    ON workspace_sandboxes(sandbox_id);
```

设计要点：

- **`PRIMARY KEY` 就是 1:1 的数据库级保证**，不靠代码自觉（与 `workspace_sessions.session_id` 同构）。
- `ON DELETE CASCADE`：删工作区时绑定行跟着走，但**沙箱本身要先收敛**（见 §7.3）——
  数据库级联删不掉远端资源，顺序必须是「先收敛远端，再删行」。
- `bind_key` 与 `sandbox_id` 分开：前者决定「能不能找回」，后者是「找回来的那个是谁」。混成一个字段
  会在迁移时丢掉「新旧两套键都试一次」的能力。
- `state` 用 `CHECK` 而不是布尔，因为 `lost` 与 `paused` 的处置完全不同（前者要重建，后者可直接 resume）。

### 4.2 领域模型投影

`Workspace` 保持纯登记（不动 SPEC-0021 的语义），沙箱是**另一个聚合**：

```python
@dataclass(frozen=True, slots=True)
class WorkspaceSandbox:
    workspace_id: str
    sandbox_id: str = ""
    bind_key: str = ""
    state: str = "none"
    image: str = ""
    epoch: int = 0
    seed_digest: str = ""
    seeded_at: str | None = None
    last_sync_at: str | None = None
    error_code: str = ""
    updated_at: str = ""
```

`WorkspaceRef` 增加三个只读字段（供装配与提示词用）：

```python
sandbox_state: str = ""  # "" 表示未绑定沙箱（local/docker 或功能关闭）
sandbox_id: str = ""
repo_path: str = ""  # 沙箱内的仓库根，例如 /workspace/repo
```

### 4.3 状态机

```text
                 bind_first_chat
    none ─────────────────────────▶ provisioning ──ok──▶ ready
      ▲                                   │               │
      │                                   └──fail──▶ lost │ idle / close()
      │                                                   ▼
      │                                                paused
      │                                                   │ resume/connect ok
      │                                                   └──────────▶ ready
      │
      │  delete 收敛完成
      └──────────────── deleting ◀── delete / archive(可选) / 手动销毁
```

规则：

- `none → provisioning` 只在**第一次真正要跑一轮对话**时发生（惰性）。创建工作时不开沙箱，
  否则「建了 10 个只看不用的工作区」等于 10 个空沙箱在计费。
- `paused → ready` 由框架的 `_find_existing_sandbox` + `resume()` 完成，本仓库只负责把结果写回 DB。
- `ready/paused → lost`：`ensure()` 拿到的 `sandbox_id` 与库里不一致，或平台查不到该实例。
- `lost → provisioning`：重建，`epoch += 1`，`seed_digest` 置空以强制重播。
- `deleting`：销毁请求已发出但平台未确认。这是**唯一允许重试的中间态**，
  由后台任务按 `updated_at` 超时收敛（超过 10 分钟视为已销毁，记 `error_code` 但不阻塞用户）。

---

## 5. 绑定协议

### 5.1 用 `workspaces.id` 当 `workspace_id`

```python
# execution/boundary.py
def opensandbox_workspace_id(bind_key: str) -> str:
    """沙箱复用键。新工作区直接用 ws_xxx；老记录用迁移时写入的 bind_key。"""
    return bind_key
```

- `ws_` + 12 位 base32 已满足 OpenSandbox 对 metadata 值的长度与字符要求（实现时 introspect 校验一次，
  见 §14 的 `test_bind_key_shape`）。
- 好处：从 `sandbox_id` 反查工作区不需要再算一次哈希；日志里 `ws_xxx` 与 `sandbox_id` 能直接对上。
- **兼容旧值**：`workspace_sandboxes.bind_key` 为空时，首次 ensure 用旧公式
  `f"devops-agent-{sha256(realpath)[:16]}"` 试一次 attach；命中则把旧值写进 `bind_key`
  并记 `seed_digest=''`（强制重播，因为旧沙箱里本来就没代码），未命中则写入新键。

### 5.2 `sandbox_id` 落库时机

`WorkspaceBase` 的公开契约里只有 `OpenSandboxWorkspace.sandbox_id` 这个 property
（`_opensandbox_workspace.py:146-149`，`initialize()` 之前恒为 `None`），
`ExecutionTarget` 已经转存（`target.py:108`）。
所以写入点只有一处：`SandboxManager.ensure()` 拿到 `target` 之后：

```python
if target.mode == "opensandbox" and target.sandbox_id:
    await bindings.record_ready(workspace_id, target.sandbox_id, epoch=epoch)
```

**禁止**在 `initialize()` 之前读（那时恒为 `None`），也**禁止**读 `workspace._sandbox`
（私有字段，小版本升级就断）。

### 5.3 `ensure()` 的键变更

现状 `_key()` 是 `(mode, host, image)`（`manager.py:366-378`）。新增一个可选 `bind_key`：

```python
def _key(self, mode: Mode, host: Path, image: str, bind_key: str = "") -> tuple[str, str, str]:
    # opensandbox 的复用由远端 metadata 决定，宿主路径不再是 key 的一部分：
    # 同一工作区换了宿主目录（搬机器）仍应接回原沙箱，反之亦然。
    identity = bind_key if mode == "opensandbox" and bind_key else str(host)
    return mode, identity, image
```

这条改动会改变一处现有行为：**opensandbox 下两个不同宿主路径若 bind_key 相同会复用同一沙箱**。
这是本方案要的（一个工作区搬了目录不该丢沙箱），但必须加两条保护：

1. `bind_key` 非空时，DB 里该键只能出现在一个 active 工作区上（部分唯一索引）；
2. **缓存命中后仍要校验 `entry.target.host_workdir == host`**。因为 `host_workdir` 还承担
   「审计标签」与「local 回落来源」两个职责，搬了目录却拿到旧 target，会让审计写成旧路径、
   回落也落到旧目录。不一致就当作未命中，重建（沙箱靠 `bind_key` 找回来，不会丢文件）。

### 5.4 幂等

`ensure_for_workspace(workspace)` 是唯一入口，内部顺序固定：

1. 读绑定行；无行则按 §5.1 决定 `bind_key` 并插 `state=none`；
2. 无论 `state` 是什么，都先 `initialize()`（幂等、秒级；`paused` 会被它 resume）。
   **不能因为 `state=ready` 就跳过**：只有 `initialize()` 之后才能回读真实 `sandbox_id`；
3. 回读 `sandbox_id`：与库里一致 → 不重建、按 `seed_digest` 判断要不要补 seed；
   不一致或库里为空 → 按 `lost` 处理（`epoch+1`，强制重播）；
4. 成功即 `record_ready(..., epoch)`，失败写 `error_code` 并按 §9 决定是否拒绝服务。

「一致」的唯一判据是 `initialize()` 之后回读的 `workspace.sandbox_id`。任何基于
「上次记的是 ready，所以现在一定 ready」的短路都会在「平台已回收但本地不知道」时
骗过自己——这正是 `lost` 状态存在的意义。

---

## 6. 代码通道

三条通道，全部单向，全部只用公开 API（`OpenSandboxBackend.read_file / write_file / exec_shell`）。

### 6.1 seed：宿主 → 沙箱

```text
宿主                                  沙箱
────                                  ────
git bundle create /tmp/seed.bundle
  --all（或 --branches --tags）
   │
   ├─ 分块 read（1 MiB）──▶ write_file /tmp/seed.part.NNN
   │
   └─                    exec_shell: cat /tmp/seed.part.* > /tmp/seed.bundle
                         exec_shell: git clone /tmp/seed.bundle /workspace/repo
                         exec_shell: git checkout -B agent/<slug> HEAD
                         exec_shell: rm -f /tmp/seed.bundle /tmp/seed.part.*
```

> `checkout -B ... HEAD` 而不是 `origin/HEAD`：bundle clone 出来的 `origin/HEAD` 取决于
> 打包时 HEAD 指向哪个分支，未必存在；`HEAD` 一定是 clone 后检出的那个。

为什么用 **git bundle** 而不是 tar：

| 方案 | 体积 | 历史 | 沙箱内可 `git diff` | 增量 |
|---|---|---|---|---|
| `git bundle --all` | 小（压缩 + 只含对象） | 完整 | 是 | 支持（`git fetch <bundle>`） |
| `tar czf` 整个目录 | 含 `.git` 全量 + 未跟踪垃圾 | 有但不可增量 | 是 | 否 |
| `git archive` | 最小 | **无** | 否（不是仓库） | 否 |

- **非 git 工作区**（`source=local`，`detected_git=false`）：退化为 tar 快照，落库记
  `seed_digest` 但标注 `history=false`；这类工作区**不支持 patch 回灌**（§6.3），
  前端明示「原地引用的非 git 目录只做单向快照」。
- **已 seed 过的沙箱**（`epoch` 未变但宿主有新提交）：用 `git fetch /tmp/seed.bundle
  '+refs/heads/*:refs/remotes/seed/*'` 增量更新，再 `git merge --ff-only` 或
  `git reset --hard refs/remotes/seed/<branch>`（以配置 `seed_strategy` 决定，默认 `ff-only`，
  不允许静默 reset 掉沙箱里的工作）。

**seed 前的密钥闸（必做，不是可选项）**：`.gitignore` 只挡未跟踪文件，**已提交的密钥
会被 bundle 原样送进远端沙箱**。所以 seed 之前先跑一次检查：

```bash
git -C <root> ls-files -z | git -C <root> check-attr --stdin --all   # 或直接用路径匹配
```

命中 `seed_exclude`（§11）任一模式 → 400 `sandbox_seed_contains_secret`，附命中的前 20 个路径，
**不生成 bundle**。这条比「事后清理沙箱」便宜得多；沙箱在远端，清理本身不可验证。

### 6.2 分块传输（不猜 RPC 上限）

`write_file` 是单次 RPC，`read_file` 同理；gRPC 默认消息上限常见为 4 MiB，
**不能假设 64 MiB 能一次写完**。三个方法都是 `async def`（已 introspect 确认），
固定实现：

```python
CHUNK = 1 << 20  # 1 MiB


async def _push(backend, local: Path, remote: str) -> None:
    parts: list[str] = []
    with local.open("rb") as fh:
        for index, chunk in enumerate(iter(lambda: fh.read(CHUNK), b"")):
            part = f"{remote}.part.{index:04d}"
            await backend.write_file(part, chunk)
            parts.append(part)
    # 合并在沙箱内完成，避免把整包读回宿主内存
    listed = " ".join(parts)
    await backend.exec_shell(["/bin/sh", "-c", f"cat {listed} > {remote} && rm -f {listed}"])


async def _pull(backend, remote: str, local: Path) -> None:
    await backend.exec_shell(["/bin/sh", "-c", f"split -b 1048576 -d {remote} {remote}.part."])
    listing = await backend.exec_shell(["/bin/sh", "-c", f"ls {remote}.part.* | sort"])
    with local.open("wb") as out:
        for name in listing.stdout.split():
            out.write(await backend.read_file(name))
    await backend.exec_shell(["/bin/sh", "-c", f"rm -f {remote}.part.*"])
```

`exec_shell` 的返回结构按当前锁定版本 introspect（`stdout` / `stderr` / 退出码），
不凭记忆写字段名（AGENTS §3.4）。

### 6.3 patch 回灌：沙箱 → 宿主

触发点（全部走同一个 `sync_out(workspace_id, session_id, reason)`）：

| 触发 | reason | 是否阻塞用户 |
|---|---|---|
| 一轮 run 正常结束 | `run_end` | 否（后台任务） |
| 会话归档 | `session_archive` | 是 |
| 工作区删除前 | `delete` | 是（失败则 409，见 §7.3） |
| 手动「同步到本地」 | `manual` | 是 |
| 沙箱即将 idle reap | `pre_reap` | 否 |

```text
沙箱:
  git -C /workspace/sessions/<sid> add -A
  git -C /workspace/sessions/<sid> diff --binary --cached HEAD > /tmp/out.patch
  # 未跟踪文件已在 add 之后进入 diff，不需要额外 tar
宿主:
  workspace/artifacts/<ws>/<reason>-<sid>-<ts>.patch
```

- **不自动 apply**。patch 落到 artifacts 就是交付物，`git apply --3way` 由人或后续显式操作触发。
  理由：宿主可能被用户改过，自动 apply 失败率不低，而「静默失败」比「没应用」更糟。
- 每个会话的 worktree 在 `run_end` 时 **commit**（作者固定 `devops-agent <agent@local>`，
  消息带 `session_id` 与轮次），这样 patch 只含「本轮增量」而不是「从创建至今的全量」。
  commit 落在 `agent/<ws>-<sid4>` 分支，宿主的 seed 分支不受影响。
- 回灌内容只写宿主 artifacts，**不改宿主工作树**；`workspace.artifacts` 已有 gitignore。

### 6.4 尺寸闸与失败

| 限制 | 默认 | 超出时 |
|---|---|---|
| `seed_max_bytes` | 64 MiB | 400 `sandbox_seed_too_large`，附 `bytes` 与替代方案（沙箱内自行 clone，需放行 `network_policy`） |
| `patch_max_bytes` | 16 MiB | 截断为 `--stat` 摘要 + 前 2 MiB，`truncated=true`，不假装完整 |
| `seed_timeout_sec` | 300 | 503 `sandbox_seed_timeout`，沙箱标记 `lost` 以便重建 |
| `sync_timeout_sec` | 120 | 记 `error_code`，patch 不写入（避免半截文件） |

写文件用「临时名 + 原子 rename」的沙箱侧等价物：`out.patch.tmp` → `mv`，
保证宿主读到的 patch 永远完整。

### 6.5 为什么不做双向同步

- 沙箱会被 TTL 回收（E-3），双向同步的任何一端都可能是「刚消失的那一端」；
- 并发会话各自一棵 worktree，双向同步需要一个跨 worktree 的合并策略与锁；
- 元数据（`.git`）与工作树分离，双向同步极易把 `.git/index` 搞坏；
- 用户要的是「能干活 + 改动拿得回来」，patch 已经满足；「实时镜像」是另一个产品需求。

---

## 7. 生命周期对齐

### 7.1 事件矩阵

| 事件 | 宿主（权威） | 沙箱 | 数据库 |
|---|---|---|---|
| 创建工作区 | clone / worktree / 原地引用（不变） | **不创建** | `workspace_sandboxes(state=none)` |
| 首轮对话 | — | `initialize()` → seed | `state=ready`，写 `sandbox_id` |
| 每轮对话 | — | 会话 worktree ensure → 跑 → commit | `last_sync_at` |
| 进程退出 | 保留 | `pause()` | `state=paused` |
| 空闲 TTL | — | `pause()`（`manager.close`） | `state=paused` |
| 平台回收 | 保留 | 消失 | `state=lost`（下次 `ensure` 发现） |
| 归档 | 保留 | `pause()`（不销毁，可恢复） | `state=paused` + `archived_at` |
| 取消归档 | 保留 | resume | `state=ready` |
| 删除 | managed → patch 后 rmtree | **销毁**（§7.3） | 删行 + CASCADE |
| 换镜像 | 保留 | 旧沙箱销毁 → 新建（`epoch+1`） | `image` 更新，`seed_digest=''` |

### 7.2 `close()` 的语义要分开

现在 `manager.close()` 对 opensandbox 就是 `pause()`（`_safe_close`）。本方案不动它，
但新增两个明确的方法：

```python
async def suspend(self, workspace_id: str) -> None:   # pause，保留
async def destroy(self, workspace_id: str) -> None:   # 销毁，不可恢复
```

`destroy` 的实现顺序有一个反直觉的坑：**`close()` 会把句柄置空**。
`_teardown_backend` 里 `await self._sandbox.pause()` 之后紧接着 `self._sandbox = None`
（`_opensandbox_workspace.py:172-191`），所以「先 close 再 kill」拿不到对象。正确顺序：

```text
1) sandbox_id = workspace.sandbox_id        ← 必须在 close 之前读
2) await workspace.close()                   ← 框架只保证 pause，句柄随后置空
3) 用 sandbox_id 重新定位实例（SandboxManager.list_sandbox_infos 或 Sandbox.connect）
4) 调销毁方法（若 SDK 提供 kill()/delete()）
5) 无论 3/4 是否成功：state=deleting，交给后台任务按超时收敛
```

第 3 步需要一份 `ConnectionConfig`。**自己构造**（`domain` / `protocol` / `api_key` 都在本仓库配置
与 env 里，`api_key` 仍只从 `DEVOPS_AGENT_SANDBOX_OSB_API_KEY` 读），不要调
`workspace._connection_config()` —— 那是私有方法。

**不允许**为了「删干净」去读 `workspace._sandbox` 私有字段。如果 SDK 确实没有销毁能力，
方案退化为「pause + 标记 deleting + 平台 TTL 兜底」，并在 `/health` 里如实报
`orphan_risk: true` —— 不假装删掉了。

### 7.3 删除工作区的顺序（不能反）

```text
1) 若有会话绑定且 !force → 409 IN_USE（现有行为，不变）
2) sync_out(reason='delete')      ← 先把沙箱里的改动取回来
3) 若 sync 失败 → 409 sandbox_sync_conflict（附 artifacts 里已落盘的 patch 列表）
4) destroy 沙箱（§7.2）
5) 宿主：managed → 脏则出 patch，再 rmtree（现有 _cleanup_managed）
6) 删 DB 行（CASCADE 带走 workspace_sandboxes / workspace_sessions）
```

第 2、3 步是新增的**闸门**：今天 `delete()` 直接 rmtree，沙箱里的改动连 patch 都不会有。

### 7.4 孤儿收敛

新增后台任务 `reap_orphans()`（与 `reap_idle` 分开，因为一个是本地缓存、一个是远端资源）：

- 每 10 分钟扫 `workspace_sandboxes` 里 `state in ('deleting','lost')` 且 `updated_at` 超时的行；
- `deleting` 且超过 10 分钟 → 记 `error_code=orphan_unconfirmed`，**不删行**（留证）；
- `lost` 且工作区 active → 不主动重建（重建要等下一次对话），只清理本地缓存项。

---

## 8. 执行面与提示词契约变更

### 8.1 `tool_workdir` 必须由工作区驱动

现状 `build_target` 对 opensandbox 恒给 `CONTAINER_WORKDIR = "/workspace"`（`target.py:99-111`）。
改为：

```python
def build_target(
    workspace: WorkspaceBase,
    host_workdir: Path,
    *,
    tool_workdir: str = "",
    degraded_reason: str = "",
    init_ms: int = 0,
) -> ExecutionTarget:
    if isinstance(workspace, OpenSandboxWorkspace):
        cwd = tool_workdir or CONTAINER_WORKDIR  # 绑定工作区时是 /workspace/repo
        return ExecutionTarget(mode="opensandbox", tool_workdir=cwd, ...)
    if isinstance(workspace, DockerWorkspace):
        return ExecutionTarget(mode="docker", tool_workdir=CONTAINER_WORKDIR, ...)
    return ExecutionTarget(mode="local", tool_workdir=str(host_workdir), ...)
```

`SandboxManager.ensure_for_workspace()` 传入 `repo_path`；`ensure()`（无工作区上下文）
保持 `/workspace`，local/docker 分支完全不变。

**为什么不是把仓库直接放 `/workspace`**：框架在 `/workspace` 下建 `data/ skills/ sessions/`
（`_base.py` 的 instructions 与目录布局），`git clone` 要求目标目录为空；放子目录还顺带
把这些系统目录排除在 git 之外。

### 8.2 提示词：路径要说它看得见的那条

`workspace_brief()` 现在把 `root_path` 当执行目录（`workspace_note.py` `_BOUND`）。
改为按执行面事实生成：

```text
本轮工作区：devops-agent（远端克隆）。
仓库位置（沙箱内）：/workspace/repo
本会话工作树：/workspace/sessions/k3f9
分支：agent/devops-agent-k3f9
远端：https://github.com/x/y
宿主副本（你看不到，只在同步时用）：E:\code\devops-agent\workspace\workspaces\ws_xxx\repo
```

最后一行存在的意义：用户会问「我的文件在哪」，模型必须能区分「我执行的地方」与
「用户打开的地方」，而不是把宿主路径当成自己的 cwd（这正是今天 E-5 的错法）。

### 8.3 `SensitivePathGuard` 的 root

`guard.py` 用 `realpath(workdir)` 建策略，而沙箱路径 `/workspace/repo` 在宿主上不存在。
`os.path.realpath("/workspace/repo")` 在 Linux 上返回自身，在 Windows 上返回 `\workspace\repo` ——
与 `assembly.py:123-126` 注释里说的是同一个坑（「`str(Path("/workspace"))` 会变成 `\\workspace`，
权限层就再也认不出它是容器路径」）。所以：

- `Guard` 构造时，若 `mode != "local"`，`workdir` 用 `tool_workdir`（容器路径），
  **不**做 `realpath`；
- `_within_root = scope == "readonly"` 的语义不变，但只对 `tool_workdir` 生效。

这条要单独一个测试（§14 `test_guard_uses_container_path`），否则 Windows 上开发、
Linux 上跑 CI 会得到两种行为。

---

## 9. 失败语义与降级（含一条红线）

### 9.1 新增错误码

| 码 | 场景 | HTTP | 可重试 |
|---|---|---|---|
| `workspace_sandbox_required` | 工作区绑定了沙箱但沙箱不可用，且禁止回落 | 503 | 是 |
| `sandbox_seed_too_large` | seed 包超过 `seed_max_bytes` | 400 | 否（改配置或换远端 clone） |
| `sandbox_seed_failed` | `git clone` / 解包失败 | 503 | 是 |
| `sandbox_seed_timeout` | 超过 `seed_timeout_sec` | 503 | 是 |
| `sandbox_sync_conflict` | 删除前回灌失败 | 409 | 是 |
| `sandbox_lost` | 平台回收了实例 | 503（首次）/ 自动重建 | 是 |
| `sandbox_history_unavailable` | 对非 git 工作区请求 patch | 400 | 否 |
| `sandbox_seed_contains_secret` | seed 命中 `seed_exclude`（如已提交的 `.env`） | 400 | 否（先处理文件） |

### 9.2 红线：`mode=opensandbox` + 已绑定工作区时**不允许回落 local**

理由（E-7）：宿主 `root_path` 里有一份代码，回落 local 会让 Agent 在**另一份树**上改动，
而用户以为改的是沙箱那份。这不是可用性优化，是数据分叉。

```python
# manager._apply_required 的扩展
if bound and sandbox_row.state != "none" and mode == "local":
    raise SandboxUnavailable("workspace_sandbox_required", reason)
```

条件用 `state != 'none'` 而不是 `policy.mode == 'opensandbox'`：
`mode=auto` 落到 opensandbox 并 seed 过之后，同样不能回落——那时沙箱副本已经存在，
回落 local 就是第二份真相。这是 §9.3 里那张「前置判断」图的准确写法。

- 这条**优先于** `required=false`：即使配置说可以回落，也不能回落到「同一个工作区的另一个副本」。
- 唯一例外：`state == 'none'`（从没建过沙箱、也从未 seed）。此时宿主就是唯一副本，
  回落 local 是一致的；这个例外要写测试（`test_auto_none_falls_back`）。

### 9.3 与 SPEC-0019 失败矩阵的关系

SPEC-0019 §6 的表继续有效，只是新增一行前置判断：

```text
工作区已绑定沙箱？
  ├─ 否（local/docker/auto-nosandbox）→ 按 SPEC-0019 §6 原表
  └─ 是 → 沙箱不可用一律 503 workspace_sandbox_required（不看 required）
```

---

## 10. 可观测性与前端

### 10.1 API

`GET /api/workspaces/{id}` 追加：

```json
{
  "sandbox": {
    "state": "ready",
    "sandbox_id": "sbx-9f2c...",
    "image": "registry/devops-agent-sandbox@sha256:...",
    "epoch": 2,
    "bind_key": "ws_27bf5x3jl6tm",
    "repo_path": "/workspace/repo",
    "seeded_at": "2026-12-03T09:12:44+00:00",
    "last_sync_at": "2026-12-03T09:40:10+00:00",
    "dirty": false,
    "patches": 3,
    "error_code": ""
  }
}
```

新端点（都是幂等、可重入）：

| 端点 | 作用 |
|---|---|
| `POST /api/workspaces/{id}/sandbox/rebuild` | 销毁 + 重建 + 重播 seed（`epoch+1`） |
| `POST /api/workspaces/{id}/sandbox/sync` | 立即 `sync_out`，返回 patch 路径 |
| `POST /api/workspaces/{id}/sandbox/suspend` | pause（诊断用） |

`GET /health.sandbox` 追加 `bound_workspaces`、`lost_workspaces`、`orphan_risk`。

### 10.2 前端（`web/src/pages/workspaces/WorkspaceDetail.tsx`）

在「代码位置」卡片旁新增一块 **执行沙箱**：

- 状态点 + 人话（`ready`=「沙箱就绪」/`lost`=「沙箱已被回收，下次对话会重建」/`none`=「首次对话时创建」）；
- `sandbox_id` 截断显示 + 复制；
- 「重建沙箱」按钮（危险操作，走现有确认闸门）；
- 「同步改动到本地」按钮，显示最近一次 patch 的路径与时间；
- **当 `state=lost` 且宿主有未回灌的痕迹时**，明确写「沙箱已回收，最近一次同步的改动在 artifacts」。

「代码位置」卡片的文案要按执行面分叉：

| 场景 | 显示 |
|---|---|
| local | 原样（宿主路径 = 执行目录） |
| docker | 「宿主路径（挂载到容器 /workspace）」 |
| opensandbox | 「宿主副本（沙箱内看不到）」+ 单独一行「沙箱内位置 /workspace/repo」 |

不这么做的话，用户会拿着宿主路径去沙箱里找，然后以为文件丢了。

---

## 11. 配置契约

`workspace` 域（`config/workspaces.yaml` + DB）新增：

```yaml
workspaces:
  # 沙箱绑定总开关。false = 今天的行为（opensandbox 下工作区不 seed，沙箱只当执行目录）
  sandbox_binding: true
  # 只允许 host：沙箱为家会在平台 TTL 回收时丢代码（见 §2.1）
  authority: host
  seed_max_bytes: 67108864
  seed_timeout_sec: 300
  sync_timeout_sec: 120
  patch_max_bytes: 16777216
  # 宿主有新提交时把 seed 同步进沙箱合并到沙箱分支，只允许 fast-forward
  seed_strategy: ff-only
  # seed 的额外排除模式（在 .gitignore 之上）。已提交的密钥必须在这里排除：
  # bundle 会把它们原样送进远端沙箱，而沙箱在远端，事后清理不可验证。
  seed_exclude:
    - ".env"
    - ".env.*"
    - "*.pem"
    - "*.key"
    - "*.p12"
    - "secrets/**"
    - "**/credentials*"
```

`sandbox` 域新增（`SandboxOpensandboxPolicy`）：

```python
# seed / worktree 需要 git；黄金镜像必须装（见 E-6）
require_git: bool = True
# 每会话独立工作树；关掉则退回「一个工作区一棵树」（不推荐）
per_session_worktree: bool = True
```

- `sandbox_binding` 与 `sandbox.mode` 的组合校验放在装配期：`binding=true` 且
  `mode not in ('opensandbox',)` 时，**不报错**，只记一条 info（因为 `auto` 可能落到 docker/local，
  而 docker 的 bind mount 本来就不需要 seed）。真正需要拒绝的是 `mode=docker + binding=true + seed`
  这种「既挂载又 seed」的双份——检测到 docker 生效时跳过 seed 并记 `degraded_reason=bind_mount`。
- `authority` 非法值在 `WorkspacePolicy` 的 validator 里 400，不是静默忽略。

---

## 12. 迁移与回滚

### 12.1 迁移

- `db.py` 追加 `_WORKSPACE_SANDBOX_DDL` 到 `_SCHEMA`（`CREATE TABLE IF NOT EXISTS`，无需改老表）。
- 老工作区：不批量回填。首次 `ensure_for_workspace` 时惰性插入 `state=none`；
  `bind_key` 按 §5.1 的「先试旧哈希」逻辑处理。
- 老沙箱：如果平台里已有 `devops-agent-<hash>` 的 paused 实例，首次 attach 成功 → 直接复用
  （但 `seed_digest=''` 会强制重播，因为里面没有代码）。attach 失败 → 新键新建，旧实例留给平台 TTL。

### 12.2 回滚

- 关 `workspace.sandbox_binding=false` → 行为回到今天（opensandbox 不 seed）。
- 但**必须同时**把 `sandbox.mode` 改回 `local`/`docker`，否则 E-1 的「空沙箱」会重新出现。
  `/health.sandbox` 在 `binding=false 且 mode=opensandbox` 时标记 `config_inconsistent`
  并在设置页给出提示，**但不阻塞启动**——回滚时人正需要这个组合能跑起来把开关关掉，
  拦在启动期会让人只能去改文件。
- 数据回滚不需要：`workspace_sandboxes` 是新增表，删掉不影响工作区本身。

---

## 13. 实施拆分

> **落地情况**：A～E 五次提交合并为**一个 PR**（用户要求「全部方案一次落地」）。
> 实际模块划分与本节略有出入，以下是最终结构（括号内为对应本节的编号）：
>
> | 模块 | 职责 | 对应 |
> |---|---|---|
> | `workspace/sandbox.py` | 绑定领域规则唯一入口：`bind_key` / 状态机 / `mark_seeded` / 工作树命名 / `summary` / `health` | A1 |
> | `storage/repository/{db,workspaces}.py` | `workspace_sandboxes` DDL + 读写（`bind_key` 部分唯一索引） | A1 |
> | `workspace/sandbox_seed.py` | seed 通道：密钥闸 → 尺寸闸 → bundle → 分块推 → clone / ff-only fetch | B1 |
> | `workspace/sandbox_transfer.py` | 1 MiB 分块推拉（`cat` 合并 / `split -a 6` 拆分） | B1 |
> | `workspace/sandbox_sync.py` | patch 回灌：提交本轮改动 → `diff --binary --cached` → 截断 → 原子 rename | C1 |
> | `workspace/sandbox_lifecycle.py` | `destroy()`（kill→delete）+ `deleting` 超时收敛（留行不删） | C3 |
> | `workspace/adapters/sandbox_runtime.py` | 唯一桥接层：`prepare` / `_converge` / `sync_workspace` / `rebuild` / `suspend` / `pre_delete` | A3+B3+C2 |
> | `execution/{manager,target}.py` | 红线两处（模式解析 + 初始化失败回落）、`bind_key` 身份、`tool_workdir` | A4+B4 |
> | `conversation/adapters/agentscope/workspace_note.py` | `_SANDBOX` 模板：沙箱内仓库 vs 你看不到的宿主副本 | D1 |
> | `web/src/pages/workspaces/WorkspaceDetail.tsx` | 执行沙箱卡片 + 代码位置文案三态分叉 | D2 |

- **PR-A（绑定骨架，不搬文件）**
  1. `workspace_sandboxes` DDL + `store` 读写 + `WorkspaceSandbox` 模型；
  2. `opensandbox_workspace_id` 改为 bind_key；`_key()` 用 bind_key；
  3. `ensure_for_workspace()` + 状态机 + `sandbox_id` 落库；
  4. `workspace_sandbox_required` 红线（§9.2）；
  5. 单测：绑定读写、旧键迁移、状态流转、红线矩阵、local/docker 回归。

- **PR-B（seed + 会话 worktree）**
  1. `workspace/sandbox/seed.py`：bundle 生成、分块推、沙箱内 clone/fetch；
  2. `docker/sandbox.Dockerfile` 加 `git`（E-6）；
  3. 会话 worktree：`/workspace/sessions/<sid4>`，`tool_workdir` 指向它；
  4. `build_target` 支持 `tool_workdir` 覆盖；`Guard` 容器路径不 realpath；
  5. 单测：分块往返（假 backend）、尺寸闸、非 git 退化；集成：seed 后 `git log` 有历史。

- **PR-C（回灌 + 生命周期）**
  1. `sync_out` 五个触发点、patch 命名与原子写；
  2. `delete()` 的两道新闸门（§7.3）；
  3. `destroy()` + `deleting/lost` 收敛任务；
  4. 单测：patch 幂等、超限截断、删除顺序、孤儿收敛。

- **PR-D（提示词与前端）**
  1. `workspace_brief` 分模式（§8.2）；
  2. `WorkspaceDetail` 的执行沙箱卡片 + 代码位置文案分叉；
  3. 三个新端点 + 前端调用；
  4. 前端测试（状态文案、危险确认、sync 后刷新）。

- **PR-E（文档与运维）**
  1. `docker/README.md` 写明 git 依赖与镜像重建步骤；
  2. SPEC-0021 §8/§12 追加「opensandbox 下执行目录不在宿主」的修订说明；
  3. SPEC-0019 §8 的对照表补一行「本仓库如何处理」。

---

## 14. 测试计划

单测（无需真实 OpenSandbox）：

| 用例 | 断言 |
|---|---|
| `test_bind_key_shape` | `ws_` + 12 位 base32 满足 SDK 对 metadata 值的字符/长度要求（实现时按 introspect 结果断言） |
| `test_legacy_hash_attach_once` | `bind_key` 为空时先试旧哈希；命中写回旧值，未命中写新键且只试一次 |
| `test_binding_is_1to1` | 同一 `workspace_id` 插两行 → `IntegrityError`；删工作区 → 绑定行 CASCADE 消失 |
| `test_state_machine_edges` | `none→provisioning→ready`、`ready→paused→ready`、`ready→lost→provisioning(epoch+1)` |
| `test_no_fallback_when_bound` | 已绑定 + 沙箱不可用 → 503 `workspace_sandbox_required`，**即使 `required=false`** |
| `test_auto_none_falls_back` | `state=none` + `mode=auto` + 沙箱不可用 → local，`degraded_reason` 非空 |
| `test_tool_workdir_three_modes` | local=宿主、docker=`/workspace`、opensandbox 绑定=`/workspace/repo` |
| `test_guard_uses_container_path` | `mode=opensandbox` 时不对 `/workspace/repo` 调 realpath（用 monkeypatch 断言未被调用） |
| `test_seed_chunk_roundtrip` | 假 backend：3.5 MiB 文件推出 4 块、合并命令顺序正确、临时块被清 |
| `test_seed_size_gate` | 超 `seed_max_bytes` → 400 + `bytes`，且**不**发起任何 write_file |
| `test_seed_non_git_degrades` | 非 git 工作区 → tar 快照，`history=false`，patch 请求 400 `sandbox_history_unavailable` |
| `test_seed_secret_gate` | 已提交的 `.env` / `*.pem` 命中 `seed_exclude` → 400，且**未生成 bundle**、未发起 write_file |
| `test_patch_truncate` | 超限时只保留 `--stat` + 前 2 MiB，`truncated=true` |
| `test_delete_order` | 顺序为 sync → destroy → rmtree → 删行；sync 失败 → 409 且宿主未动 |
| `test_orphan_converge` | `deleting` 超时 → `error_code=orphan_unconfirmed`，行保留 |
| `test_local_docker_unchanged` | 两模式所有字段与今日一致（逐字段断言，不只断言不抛） |

集成（`@pytest.mark.opensandbox`，无包/无服务自动 skip）：

1. seed 后沙箱内 `git -C /workspace/repo log --oneline` 有宿主历史，`git status` 干净；
2. 两会话各建 worktree，改同一文件互不影响；两棵树的 `git rev-parse --show-toplevel` 不同；
3. 改文件 → `sync_out` → 宿主 `git apply --check` 通过；
4. `close()` → 再次 `ensure_for_workspace` → 同一 `sandbox_id`（paused → ready），文件仍在；
5. 手动 kill 沙箱 → `ensure` 得 `lost` → 重建 → `epoch+1` 且代码恢复；
6. `require_git=true` 时镜像无 git → 503 `sandbox_seed_failed` 且原因里出现 `git`。

---

## 15. 验收标准

1. 绑定了工作区的会话，在 `mode=opensandbox` 下：沙箱内 `/workspace/repo` 的 `git log`
   与宿主 `base_commit` 一致；`pwd` 为会话 worktree。
2. 两会话同时改同一文件，互不覆盖（各自的 `git status` 独立）。
3. 杀掉沙箱后下一次对话自动重建，`epoch` +1，代码完整。
4. 删除工作区时，沙箱内未回灌的改动先落 patch；patch 缺失则**拒绝删除**（409）。
5. 已绑定工作区 + 沙箱不可用 → 503 `workspace_sandbox_required`，不回落宿主。
6. `mode=local` / `mode=docker` 的 `ExecutionTarget` 字段与今日逐字段相同。
7. `workspace_brief` 在三种模式下都给出模型**看得见**的路径。
8. 宿主仓库里存在 `.env`（已提交）时，seed 直接 400 `sandbox_seed_contains_secret`，
   且沙箱里没有该文件（用 `test -e` 断言）。
9. 质量门禁全绿：ruff / format / mypy / vulture / `radon cc -n C` / 文件行数 /
   `lint-imports` / `pytest --cov-fail-under=80`；前端 `tsc` + `eslint` + `vitest`（≥65）。

---

## 16. 开放问题

- **O-1（已闭合：SDK 契约已核对）**：`opensandbox` 1.3.0 已在本机安装并 introspect，
  结论与原假设不同 —— SDK **没有** `delete()`，但有 `destroy()`（= `kill()` + `close()`）
  与 `kill()`；`Sandbox.connect` 是 classmethod，签名接受 `sandbox_id=` 与
  `connection_config=`；`ConnectionConfig` 接受 `api_key` / `domain` / `protocol` /
  `request_timeout`。销毁路径因此改为按 `destroy → kill → delete` 依次尝试
  （`sandbox_lifecycle.destroy`），第一个成功即 `destroyed`。
  契约由 `tests/unit/test_opensandbox_contract.py` 钉成断言（装不了 extra 时跳过）；
  真服务用例在 `tests/integration/test_opensandbox_contract.py`，需要显式配置
  domain / api key / image 才运行，**本轮为 NOT RUN**。
- **O-2（seed 的体积现实）**：64 MiB 上限对大多数仓库够用，但对带大量二进制资产的仓库不够。
  是否给「超大仓库」提供「沙箱内直连 clone」的开关（需 `network_policy` 放行 git host）？
  倾向：不出开关，只给清晰错误与替代命令。
- **O-3（`timeout_seconds` 与工作区寿命）**：`timeout_seconds` 默认 1800s 是平台侧保活。
  工作区是长期资产，是否要把它调到 24h？倾向：不改默认，靠 `lost` 自动重建兜底，
  因为「长保活」等于把沙箱当存储，成本与 E-3 的风险都不划算。
- **O-4（多会话并发上限）**：每会话一棵 worktree，同一工作区 20 个会话就是 20 棵树。
  是否设 `max_session_worktrees`（默认 8），超出时复用已有树并告警？倾向：设，且拒绝时
  提示「等空闲或归档会话」。
- **O-5（docker 模式是否也 seed）**：docker 已 bind mount，不需要 seed。但「一个工作区一沙箱」
  的语义在 docker 下也成立（一个目录一个容器）。是否统一成「docker 也不复用容器、按工作区独立」？
  倾向：不统一（docker 的 bind mount 已经给了正确语义，改了没有收益）。

---

## 17. 与既有 spec 的关系（修订声明）

| spec | 本方案的影响 |
|---|---|
| SPEC-0021 §1.5 | 「执行目录由工作区决定」在 opensandbox 下**不成立**（目录不在沙箱里）。修订为「执行面由工作区决定；执行目录在 local 是宿主路径、在 docker 是挂载点、在 opensandbox 是 seed 后的 `/workspace/repo`」 |
| SPEC-0021 §8 残余风险 | 补一条：「opensandbox 下宿主副本与沙箱副本是两个实体，靠 seed/patch 单向连接，不是镜像」 |
| SPEC-0021 §12 | 补「沙箱绑定」为第 7 项安全考虑：seed 把宿主代码送进远端沙箱，敏感文件需靠 `.gitignore` 与 `seed_allowlist` 控制 |
| SPEC-0019 §8 对照表 | 补「本仓库如何处理」：`host_workdir` 仍是审计标签，但**新增** `bind_key` 作为真正的复用键；文件导出改由 patch 承担 |
| SPEC-0019 §9 O-1 | 本方案给出工作区侧的收敛策略（`deleting` + 超时），但**不解决**「评测 case 销毁」；两者独立 |
| SPEC-0019 §10 | `/health.sandbox` 新增 `bound_workspaces` / `lost_workspaces` / `orphan_risk` |

另：SPEC-0019 的 §7.3 黄金镜像需要补 `git`（E-6），这是**任何** seed 方案的前置条件，
不是本方案引入的额外依赖。

---

## 18. 实现记录（落地后回填）

### 18.1 与原方案的六处偏离（都是实现时发现原方案会出错）

| 编号 | 原方案 | 实际做法 | 原因 |
|---|---|---|---|
| D-1 | 「按 `seed_digest` 判断要不要补 seed」 | `sandbox.mark_seeded()` 在 seed 成功后**立刻落库**；判据升级为 `_needs_seed()`：无指纹→播、空仓哨兵→等首个提交、非 git→只播一次、git→比指纹 | 只写状态不写指纹等于每轮重播，而重播的第一步是 `_clone` 的 `rm -rf` —— 会抹掉沙箱里已有的改动。另：空仓（有 `.git` 无提交）需要哨兵 `no-commits`，否则每轮 `git init` |
| D-2 | `git fetch <bundle> '+refs/heads/*:refs/remotes/seed/*'` 后按**沙箱**当前分支 merge | 按**宿主**当前分支 merge（`_upstream(root)`） | clone 后 HEAD 已被换到 `agent/workspace`，而 bundle 只带宿主的 `refs/heads/*`：`refs/remotes/seed/agent/workspace` 永远不存在，merge 失败还会被 `except` 吞掉，表现为「宿主新提交永远进不去沙箱」 |
| D-3 | 「`_validate_*` 在 `_resolve_mode` 拦回落」 | 回落有**两个**入口：模式解析、以及「解析成 opensandbox 但 `initialize()` 失败」的 `_create(..., bound=)` 分支；两处都拦 | 只拦第一处时，沙箱启动失败仍会 `_create("local", ...)` —— 第二份代码树照样被造出来 |
| D-4 | `connection_config()` 直接 import `opensandbox.config.connection` | 未装 extra 时返回 `None` | 删除工作区会因此抛 `ModuleNotFoundError` → 500。「可选依赖缺失」不是错误，应退化为 `unsupported` + 平台 TTL |
| D-5 | 「`_repo_ready` 只看 `.git` 在不在」 | 要求 `.git` 存在**且** `rev-parse --verify HEAD` 成功 | 上一次 seed 中途失败会留下一个**空仓**（`.git` 在、HEAD 未出生）。空仓走 fetch 路径只拿到「远程 HEAD 不存在」的警告，最后在 checkout 时以「HEAD is not a commit」炸掉 —— 现场难懂。空仓应当当作「没 seed 过」重新 clone |
| D-6 | `git clone <bundle>` 不指定分支 | `-b <branch>` 显式指定 | bundle 只含 `refs/heads/<branch>`、**没有 HEAD 条目**（只推当前分支，避免把无关分支与潜在密钥送进沙箱）。此时 `git clone` 无法确定默认分支：git ≥ 2.5 会自己挑唯一那条分支，较老的 git（如沙箱镜像里的 2.47）退回 `master` 并给「remote HEAD refers to nonexistent ref」，建出**空仓**，紧接着的 `checkout -B agent/workspace HEAD` 就以「HEAD is not a commit」失败 |

另有一处纯实现级修正：`sync_out` 的 `git add -A` 原先被拼成**一个 argv 元素**，真
`exec_shell` 会把它当成子命令名（`git: 'add -A' is not a git command`）。mock 测不出来，
本 PR 的「本机替身沙箱」测试一跑就现形。

### 18.2 测试落点（§14 清单 → 实际文件）

| 文件 | 覆盖的用例 | 条数 |
|---|---|---|
| `tests/unit/test_workspace_sandbox.py` | `test_bind_key_shape` / `test_legacy_hash_attach_once` / `test_binding_is_1to1` / `test_state_machine_edges` / 部分唯一索引 / `summary` / `counts`+`health` / 工作树命名 / 详情块 | 12 |
| `tests/unit/test_workspace_sandbox_seed.py` | `test_seed_chunk_roundtrip` / `test_seed_size_gate` / `test_seed_secret_gate`（含嵌套模式）/ `test_seed_non_git_degrades`（快照）/ clone→ff-only / worktree 幂等 / `test_patch_truncate` / 无历史 | 13 |
| `tests/unit/test_workspace_sandbox_runtime.py` | `test_no_fallback_when_bound`（含 `required=false` 与启动失败两条路径）/ `test_auto_none_falls_back` / `test_tool_workdir_three_modes` / `test_guard_uses_container_path` / `_needs_seed` 矩阵 / 收敛只播一次 / `test_delete_order`（含 409）/ `test_orphan_converge` / `destroy` 三态 / 环境变量同名钉住 | 36 |
| `tests/unit/test_workspace_sandbox_api.py` | 三个新端点、`execution` 块、删除顺序、409 与结构化 `paths` | 7 |
| `web/src/pages/Workspaces.test.tsx` | 卡片显示/隐藏、lost 文案与重建、同步只发一个带 reason 的请求 | +4 |

**没有做的**：§14 的六条集成用例需要真实沙箱服务，本机没有配置 domain / api key，
因此为 **NOT RUN**（`tests/integration/test_opensandbox_contract.py` 已就位，配置齐了
即可运行）。SDK 层的契约已由 `tests/unit/test_opensandbox_contract.py` 核对并钉住。
其余能力用「本机替身沙箱」（`tests/unit/sandbox_kit.Shell`：命令真跑在本机 `sh` 上，
git/split/head 都是真的）覆盖了等价断言，但**不能**替代「沙箱内 `/workspace/repo`
有完整历史」这一条 —— 它需要真沙箱。

### 18.3 质量门禁结果

`ruff check` / `ruff format --check` / `mypy src`（280 文件）/ `vulture` /
`radon cc -n C` / `check_file_size.py` / `check_architecture.py`（`deep_imports: 0`）/
`check_cohesion.py` 全绿；`pytest --cov-fail-under=80` 实测 **88%**。

两处**既有**失败与本次改动无关（`main` 上同样红）：
`test_memory_token_precision.py::test_prefix_matches_online_truth` 与
`test_memory_tokens_calibration.py::test_estimate_matches_sample_within_band`
—— 它们拿固定锚点比系统提示的 token 数，本机 shell 文本是 `cmd.exe (Windows)`，
在 Linux CI 上口径不同。另有 `test_concurrent_patches_get_monotonic_versions`
在全量并发下偶发（单跑稳定）。
