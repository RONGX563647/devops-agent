from __future__ import annotations

import logging
import sqlite3
from collections.abc import Iterator
from contextlib import contextmanager
from pathlib import Path

from devops_agent.config import env_str
from devops_agent.contract import RunStatus
from devops_agent.records import EvalDimension

logger = logging.getLogger(__name__)

DB_PATH_ENV = "DEVOPS_AGENT_DB_PATH"


_DIMENSIONS_SQL = ", ".join(f"'{dim.value}'" for dim in EvalDimension)


_STATUS_SQL = ", ".join(f"'{status.value}'" for status in RunStatus)


_SPANS_DDL = """
CREATE TABLE IF NOT EXISTS spans (
    id              INTEGER PRIMARY KEY AUTOINCREMENT,
    run_id          INTEGER NOT NULL REFERENCES runs(id) ON DELETE CASCADE,
    type            TEXT NOT NULL CHECK (type IN ('model', 'tool', 'permission', 'memory')),
    name            TEXT NOT NULL,
    start_offset_ms INTEGER NOT NULL DEFAULT 0,
    duration_ms     INTEGER,
    input           TEXT NOT NULL DEFAULT '',
    output          TEXT NOT NULL DEFAULT '',
    tokens          INTEGER NOT NULL DEFAULT 0,
    status          TEXT NOT NULL DEFAULT 'ok' CHECK (status IN ('ok', 'error')),
    error           TEXT,
    input_tokens    INTEGER NOT NULL DEFAULT 0,
    output_tokens   INTEGER NOT NULL DEFAULT 0,
    cache_input_tokens INTEGER NOT NULL DEFAULT 0,
    cache_creation_input_tokens INTEGER NOT NULL DEFAULT 0,
    seq             INTEGER NOT NULL DEFAULT 0,
    parent_id       INTEGER,
    ttft_ms         INTEGER NOT NULL DEFAULT 0
);
CREATE INDEX IF NOT EXISTS idx_spans_run ON spans(run_id);
"""

_SPAN_COPY_COLUMNS = (
    "id",
    "run_id",
    "type",
    "name",
    "start_offset_ms",
    "duration_ms",
    "input",
    "output",
    "tokens",
    "status",
    "error",
    "input_tokens",
    "output_tokens",
    "cache_input_tokens",
    "cache_creation_input_tokens",
    "seq",
    "parent_id",
    "ttft_ms",
)

_SCHEMA = f"""
CREATE TABLE IF NOT EXISTS runs (
    id            INTEGER PRIMARY KEY AUTOINCREMENT,
    session_id    TEXT NOT NULL,
    domain        TEXT NOT NULL,
    status        TEXT NOT NULL CHECK (status IN ({_STATUS_SQL})),
    input         TEXT NOT NULL,
    output        TEXT NOT NULL DEFAULT '',
    started_at    TEXT NOT NULL,
    ended_at      TEXT,
    duration_ms   INTEGER,
    model         TEXT NOT NULL DEFAULT '',
    total_tokens  INTEGER NOT NULL DEFAULT 0,
    health_score  REAL,
    input_tokens  INTEGER NOT NULL DEFAULT 0,
    output_tokens INTEGER NOT NULL DEFAULT 0,
    cache_input_tokens INTEGER NOT NULL DEFAULT 0,
    cache_creation_input_tokens INTEGER NOT NULL DEFAULT 0,
    work_ms       INTEGER NOT NULL DEFAULT 0,
    wall_ms       INTEGER NOT NULL DEFAULT 0,
    request_id    TEXT,
    workspace_id  TEXT NOT NULL DEFAULT ''
);
CREATE UNIQUE INDEX IF NOT EXISTS idx_runs_request ON runs(request_id)
    WHERE request_id IS NOT NULL;
CREATE INDEX IF NOT EXISTS idx_runs_query ON runs(domain, status, started_at);
CREATE TABLE IF NOT EXISTS input_stages (
    id          INTEGER PRIMARY KEY AUTOINCREMENT,
    run_id      INTEGER NOT NULL REFERENCES runs(id) ON DELETE CASCADE,
    seq         INTEGER NOT NULL DEFAULT 0,
    stage       TEXT NOT NULL,
    label       TEXT NOT NULL DEFAULT '',
    status      TEXT NOT NULL DEFAULT 'ok' CHECK (status IN ('ok', 'skip', 'error')),
    changed     INTEGER NOT NULL DEFAULT 0,
    summary     TEXT NOT NULL DEFAULT '',
    before_chars INTEGER NOT NULL DEFAULT 0,
    after_chars INTEGER NOT NULL DEFAULT 0,
    items       INTEGER NOT NULL DEFAULT 0,
    duration_ms INTEGER NOT NULL DEFAULT 0,
    detail      TEXT NOT NULL DEFAULT '',
    failed      INTEGER NOT NULL DEFAULT 0
);
CREATE INDEX IF NOT EXISTS idx_input_stages_run ON input_stages(run_id);
CREATE TABLE IF NOT EXISTS eval_scores (
    id          INTEGER PRIMARY KEY AUTOINCREMENT,
    run_id      INTEGER NOT NULL REFERENCES runs(id) ON DELETE CASCADE,
    dimension   TEXT NOT NULL CHECK (dimension IN ({_DIMENSIONS_SQL})),
    score       REAL NOT NULL,
    source      TEXT NOT NULL CHECK (source IN ('human', 'judge', 'rule')),
    rater       TEXT NOT NULL DEFAULT '',
    created_at  TEXT NOT NULL,
    comment     TEXT NOT NULL DEFAULT ''
);
CREATE INDEX IF NOT EXISTS idx_scores_run ON eval_scores(run_id);
CREATE TABLE IF NOT EXISTS session_states (
    session_id  TEXT PRIMARY KEY,
    state_json  TEXT NOT NULL DEFAULT '',
    permission  TEXT NOT NULL DEFAULT '',
    updated_at  TEXT NOT NULL,
    workspace_id TEXT NOT NULL DEFAULT '',
    -- 乐观并发版本：整份覆盖写必须带旧版本，冲突时影响 0 行。
    -- 单进程部署下恒为递增；多进程下它是「后写者静默赢」的唯一检测点。
    version     INTEGER NOT NULL DEFAULT 0
);
-- 通用 KV 配置表：当前只放 model_config，以后 health/gates 的旋钮下放也复用它。
-- 用 KV 而不是建 model_settings 表，是为了不再为每个配置域加一张表。
CREATE TABLE IF NOT EXISTS settings (
    key        TEXT PRIMARY KEY,
    value      TEXT NOT NULL,
    version    INTEGER NOT NULL DEFAULT 1,
    updated_at TEXT NOT NULL,
    updated_by TEXT NOT NULL DEFAULT ''
);
-- 中期记忆版本（SPEC-0013）：每次压缩成功写一版，is_active 只保留一条。
CREATE TABLE IF NOT EXISTS session_memories (
    id              INTEGER PRIMARY KEY AUTOINCREMENT,
    session_id      TEXT NOT NULL,
    version         INTEGER NOT NULL,
    is_active       INTEGER NOT NULL DEFAULT 0,
    trigger         TEXT NOT NULL DEFAULT '',
    text            TEXT NOT NULL DEFAULT '',
    artifacts       TEXT NOT NULL DEFAULT '[]',
    pending         TEXT NOT NULL DEFAULT '[]',
    errors          TEXT NOT NULL DEFAULT '[]',
    tokens_before   INTEGER NOT NULL DEFAULT 0,
    tokens_after    INTEGER NOT NULL DEFAULT 0,
    budget          INTEGER NOT NULL DEFAULT 0,
    source_run_ids  TEXT NOT NULL DEFAULT '[]',
    created_at      TEXT NOT NULL,
    expires_at      TEXT,
    workspace_id    TEXT NOT NULL DEFAULT ''
);
CREATE INDEX IF NOT EXISTS idx_memories_session ON session_memories(session_id, is_active);
-- 长期记忆（local 兜底后端）：按 (scope, scope_id, norm_text) 去重，TTL 由 expires_at 控制。
-- 旧的 `text` 唯一索引保留：它的语义是「同一段原文不重复落库」，与归一化去重互补。
CREATE TABLE IF NOT EXISTS long_term_memories (
    id         INTEGER PRIMARY KEY AUTOINCREMENT,
    scope      TEXT NOT NULL,
    scope_id   TEXT NOT NULL,
    kind       TEXT NOT NULL DEFAULT 'fact',
    text       TEXT NOT NULL,
    score      REAL NOT NULL DEFAULT 0,
    hits       INTEGER NOT NULL DEFAULT 0,
    last_hit_at TEXT,
    norm_text  TEXT,
    created_at TEXT NOT NULL,
    expires_at TEXT
);
CREATE UNIQUE INDEX IF NOT EXISTS idx_long_term_unique
    ON long_term_memories(scope, scope_id, text);
CREATE INDEX IF NOT EXISTS idx_long_term_scope
    ON long_term_memories(scope, scope_id, created_at);
"""


_LONG_INDEX_SQL = """
CREATE UNIQUE INDEX IF NOT EXISTS idx_long_term_norm
    ON long_term_memories(scope, scope_id, norm_text);
"""


_LONG_TERM_COLUMNS: tuple[tuple[str, str], ...] = (
    ("hits", "INTEGER NOT NULL DEFAULT 0"),
    ("last_hit_at", "TEXT"),
    ("norm_text", "TEXT"),
)


_SCHEMA = _SCHEMA + _SPANS_DDL


_WORKSPACE_REPO_DDL = """CREATE TABLE {if_not_exists}{table} (
    workspace_id   TEXT PRIMARY KEY REFERENCES workspaces(id) ON DELETE CASCADE,
    source         TEXT NOT NULL CHECK (source IN ('local','git','worktree')),
    managed        INTEGER NOT NULL DEFAULT 0,
    remote_url     TEXT NOT NULL DEFAULT '',
    branch         TEXT NOT NULL DEFAULT '',
    base_commit    TEXT NOT NULL DEFAULT '',
    credential_ref TEXT NOT NULL DEFAULT '',
    detected_git   INTEGER NOT NULL DEFAULT 0,
    created_at     TEXT NOT NULL
);"""


_WORKSPACE_REPO_SQL = _WORKSPACE_REPO_DDL.format(
    if_not_exists="IF NOT EXISTS ", table="workspace_repositories"
)
_WORKSPACE_REPO_REBUILD_SQL = _WORKSPACE_REPO_DDL.format(
    if_not_exists="", table="workspace_repositories"
)

_WORKSPACE_DDL = """
CREATE TABLE IF NOT EXISTS workspaces (
    id              TEXT PRIMARY KEY,
    name            TEXT NOT NULL,
    owner           TEXT NOT NULL DEFAULT 'local',
    root_path       TEXT NOT NULL,
    default_profile TEXT NOT NULL DEFAULT 'workspace',
    status          TEXT NOT NULL DEFAULT 'active'
                    CHECK (status IN ('active','archived')),
    created_at      TEXT NOT NULL,
    updated_at      TEXT NOT NULL,
    archived_at     TEXT
);
CREATE UNIQUE INDEX IF NOT EXISTS idx_workspaces_name
    ON workspaces(name) WHERE status = 'active';
CREATE UNIQUE INDEX IF NOT EXISTS idx_workspaces_root
    ON workspaces(root_path) WHERE status = 'active';

{_WORKSPACE_REPO_SQL}

CREATE TABLE IF NOT EXISTS workspace_sessions (
    session_id   TEXT PRIMARY KEY,
    workspace_id TEXT NOT NULL REFERENCES workspaces(id) ON DELETE CASCADE,
    bound_at     TEXT NOT NULL,
    bound_by     TEXT NOT NULL DEFAULT '',
    -- 用户改名后的标题：空串表示沿用「最早一条输入」，不复制一份标题进来
    title        TEXT NOT NULL DEFAULT '',
    -- 归档时间：会话不删，只是从默认视图里收起来
    archived_at  TEXT
);
CREATE INDEX IF NOT EXISTS idx_workspace_sessions_ws ON workspace_sessions(workspace_id);
"""


_WORKSPACE_SQL = _WORKSPACE_DDL.replace("{_WORKSPACE_REPO_SQL}", _WORKSPACE_REPO_SQL)
_SCHEMA = _SCHEMA + _WORKSPACE_SQL


_WORKSPACE_SANDBOX_SQL = """
CREATE TABLE IF NOT EXISTS workspace_sandboxes (
    workspace_id   TEXT PRIMARY KEY REFERENCES workspaces(id) ON DELETE CASCADE,
    sandbox_id     TEXT NOT NULL DEFAULT '',
    bind_key       TEXT NOT NULL DEFAULT '',
    state          TEXT NOT NULL DEFAULT 'none'
                   CHECK (state IN ('none','provisioning','ready','paused','lost','deleting')),
    image          TEXT NOT NULL DEFAULT '',
    epoch          INTEGER NOT NULL DEFAULT 0,
    seed_digest    TEXT NOT NULL DEFAULT '',
    seeded_at      TEXT,
    last_sync_at   TEXT,
    error_code     TEXT NOT NULL DEFAULT '',
    -- 跨进程收敛租约：owner 是「进程 id + 随机后缀」，until 是过期时刻。
    -- 空串 = 无人持有；过期后允许抢占，避免进程崩溃把工作区永久锁死。
    lease_owner    TEXT NOT NULL DEFAULT '',
    lease_until    TEXT NOT NULL DEFAULT '',
    updated_at     TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_workspace_sandboxes_sid
    ON workspace_sandboxes(sandbox_id);
CREATE UNIQUE INDEX IF NOT EXISTS idx_workspace_sandboxes_bind
    ON workspace_sandboxes(bind_key) WHERE bind_key <> '';
"""
_SCHEMA = _SCHEMA + _WORKSPACE_SANDBOX_SQL


_WORKSPACE_ORPHAN_SQL = """
CREATE TABLE IF NOT EXISTS sandbox_orphans (
    sandbox_id   TEXT PRIMARY KEY,
    workspace_id TEXT NOT NULL DEFAULT '',
    image        TEXT NOT NULL DEFAULT '',
    epoch        INTEGER NOT NULL DEFAULT 0,
    reason       TEXT NOT NULL DEFAULT '',
    created_at   TEXT NOT NULL,
    resolved_at  TEXT
);
CREATE INDEX IF NOT EXISTS idx_sandbox_orphans_open
    ON sandbox_orphans(resolved_at) WHERE resolved_at IS NULL;
"""
_SCHEMA = _SCHEMA + _WORKSPACE_ORPHAN_SQL


_WORKSPACE_WORKTREE_SQL = """
CREATE TABLE IF NOT EXISTS workspace_worktrees (
    session_id   TEXT PRIMARY KEY,
    workspace_id TEXT NOT NULL REFERENCES workspaces(id) ON DELETE CASCADE,
    path         TEXT NOT NULL,
    branch       TEXT NOT NULL DEFAULT '',
    base_commit  TEXT NOT NULL DEFAULT '',
    created_at   TEXT NOT NULL,
    last_used_at TEXT NOT NULL,
    removed_at   TEXT
);
CREATE INDEX IF NOT EXISTS idx_workspace_worktrees_ws
    ON workspace_worktrees(workspace_id, removed_at);
"""
_SCHEMA = _SCHEMA + _WORKSPACE_WORKTREE_SQL


_CAPABILITY_SQL = """
CREATE TABLE IF NOT EXISTS capabilities (
    id            TEXT PRIMARY KEY,
    kind          TEXT NOT NULL CHECK (kind IN ('mcp','skill')),
    name          TEXT NOT NULL,
    description   TEXT NOT NULL DEFAULT '',
    transport     TEXT,
    placement     TEXT NOT NULL DEFAULT 'local',
    spec_json     TEXT NOT NULL DEFAULT '{}',
    enabled       INTEGER NOT NULL DEFAULT 0,
    health        TEXT NOT NULL DEFAULT 'unknown'
                  CHECK (health IN ('unknown','ready','unhealthy','failed')),
    last_error    TEXT NOT NULL DEFAULT '',
    last_probe_at TEXT,
    deleted_at    TEXT,
    created_at    TEXT NOT NULL,
    updated_at    TEXT NOT NULL
);
CREATE UNIQUE INDEX IF NOT EXISTS idx_capabilities_name
    ON capabilities(name) WHERE deleted_at IS NULL;
CREATE INDEX IF NOT EXISTS idx_capabilities_kind ON capabilities(kind);

CREATE TABLE IF NOT EXISTS capability_bindings (
    scope         TEXT NOT NULL CHECK (scope IN ('global','workspace','session')),
    scope_id      TEXT NOT NULL DEFAULT '',
    capability_id TEXT NOT NULL REFERENCES capabilities(id) ON DELETE CASCADE,
    enabled       INTEGER NOT NULL,
    updated_at    TEXT NOT NULL,
    PRIMARY KEY (scope, scope_id, capability_id)
);
CREATE INDEX IF NOT EXISTS idx_capability_bindings_cap
    ON capability_bindings(capability_id);

CREATE TABLE IF NOT EXISTS mcp_tools (
    capability_id TEXT NOT NULL REFERENCES capabilities(id) ON DELETE CASCADE,
    tool_name     TEXT NOT NULL,
    description   TEXT NOT NULL DEFAULT '',
    input_schema  TEXT NOT NULL DEFAULT '{}',
    read_only     INTEGER NOT NULL DEFAULT 0,
    discovered_at TEXT NOT NULL,
    PRIMARY KEY (capability_id, tool_name)
);

CREATE TABLE IF NOT EXISTS capability_audit (
    id            INTEGER PRIMARY KEY AUTOINCREMENT,
    capability_id TEXT NOT NULL,
    action        TEXT NOT NULL,
    actor         TEXT NOT NULL DEFAULT 'local',
    detail_json   TEXT NOT NULL DEFAULT '{}',
    at            TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_capability_audit_cap
    ON capability_audit(capability_id, at);
"""
_SCHEMA = _SCHEMA + _CAPABILITY_SQL


_WORKFLOW_RUNS_DDL = """
CREATE TABLE IF NOT EXISTS workflow_runs (
    id         TEXT PRIMARY KEY,
    task_id    TEXT NOT NULL DEFAULT '',
    pipeline   TEXT NOT NULL CHECK (pipeline IN ('single','team','goal')),
    agent_key  TEXT NOT NULL DEFAULT '',
    status     TEXT NOT NULL
               CHECK (status IN ('queued','running','parked','succeeded','failed',
                                 'cancelled','interrupted')),
    input      TEXT NOT NULL DEFAULT '',
    output     TEXT NOT NULL DEFAULT '',
    error      TEXT NOT NULL DEFAULT '',
    created_at TEXT NOT NULL,
    started_at TEXT,
    ended_at   TEXT
);
"""

_WORKFLOW_RUNS_COLUMNS = (
    "id",
    "task_id",
    "pipeline",
    "agent_key",
    "status",
    "input",
    "output",
    "error",
    "created_at",
    "started_at",
    "ended_at",
)


_WORKFLOW_STAGES_DDL = """
CREATE TABLE IF NOT EXISTS workflow_stages (
    id         TEXT PRIMARY KEY,
    run_id     TEXT NOT NULL,
    seq        INTEGER NOT NULL,
    name       TEXT NOT NULL,
    agent_key  TEXT NOT NULL DEFAULT '',
    status     TEXT NOT NULL
               CHECK (status IN ('queued','running','parked','awaiting_approval',
                                 'succeeded','failed','skipped')),
    attempt    INTEGER NOT NULL DEFAULT 1,
    input      TEXT NOT NULL DEFAULT '',
    output     TEXT NOT NULL DEFAULT '',
    started_at TEXT,
    ended_at   TEXT
);
"""

_WORKFLOW_STAGES_COLUMNS = (
    "id",
    "run_id",
    "seq",
    "name",
    "agent_key",
    "status",
    "attempt",
    "input",
    "output",
    "started_at",
    "ended_at",
)

_WORKFLOW_APPROVALS_DDL = """
CREATE TABLE IF NOT EXISTS workflow_approvals (
    id           TEXT PRIMARY KEY,
    run_id       TEXT NOT NULL,
    stage_id     TEXT NOT NULL DEFAULT '',
    gate         TEXT NOT NULL CHECK (gate IN ('pr','test','prod')),
    state        TEXT NOT NULL CHECK (state IN ('pending','approved','rejected','expired')),
    requested_at TEXT NOT NULL,
    decided_at   TEXT,
    decided_by   TEXT NOT NULL DEFAULT '',
    note         TEXT NOT NULL DEFAULT '',
    expires_at   TEXT
);
"""

_WORKFLOW_APPROVALS_COLUMNS = (
    "id",
    "run_id",
    "stage_id",
    "gate",
    "state",
    "requested_at",
    "decided_at",
    "decided_by",
    "note",
)

_WORKFLOW_APPROVALS_EXTRAS: tuple[tuple[str, str], ...] = (("expires_at", "TEXT"),)

_WORKFLOW_DEPLOY_COLUMNS: tuple[tuple[str, str], ...] = (
    ("project_id", "TEXT NOT NULL DEFAULT ''"),
    ("health_path", "TEXT NOT NULL DEFAULT ''"),
    (
        "health_state",
        "TEXT NOT NULL DEFAULT 'unknown'"
        " CHECK (health_state IN ('unknown','passing','failing','skipped'))",
    ),
    ("health_checked_at", "TEXT"),
)

_WORKFLOW_DEPLOY_PROJECT_INDEX = """
CREATE INDEX IF NOT EXISTS idx_workflow_deploys_project
    ON workflow_deploys(project_id, env, created_at)
""".strip()


_WORKFLOW_SQL = f"""
CREATE TABLE IF NOT EXISTS workflow_tasks (
    id           TEXT PRIMARY KEY,
    workspace_id TEXT NOT NULL DEFAULT '',
    project_id   TEXT NOT NULL DEFAULT '',
    title        TEXT NOT NULL,
    description  TEXT NOT NULL DEFAULT '',
    status       TEXT NOT NULL CHECK (status IN ('todo','doing','review','done','blocked')),
    priority     TEXT NOT NULL CHECK (priority IN ('P0','P1','P2','P3')),
    source       TEXT NOT NULL DEFAULT 'manual',
    source_ref   TEXT NOT NULL DEFAULT '',
    assignee     TEXT NOT NULL DEFAULT '',
    created_at   TEXT NOT NULL,
    updated_at   TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_workflow_tasks_status
    ON workflow_tasks(status, updated_at);
{_WORKFLOW_RUNS_DDL}
CREATE INDEX IF NOT EXISTS idx_workflow_runs_task ON workflow_runs(task_id);

{_WORKFLOW_STAGES_DDL}
CREATE INDEX IF NOT EXISTS idx_workflow_stages_run ON workflow_stages(run_id, seq);

CREATE TABLE IF NOT EXISTS workflow_artifacts (
    id         TEXT PRIMARY KEY,
    run_id     TEXT NOT NULL,
    stage_id   TEXT NOT NULL DEFAULT '',
    kind       TEXT NOT NULL
               CHECK (kind IN ('task','report','diff','deploy','note','evidence')),
    path       TEXT NOT NULL DEFAULT '',
    sha256     TEXT NOT NULL DEFAULT '',
    summary    TEXT NOT NULL DEFAULT '',
    created_at TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_workflow_artifacts_run ON workflow_artifacts(run_id);

CREATE TABLE IF NOT EXISTS workflow_approvals (
    id           TEXT PRIMARY KEY,
    run_id       TEXT NOT NULL,
    stage_id     TEXT NOT NULL DEFAULT '',
    gate         TEXT NOT NULL CHECK (gate IN ('pr','test','prod')),
    state        TEXT NOT NULL CHECK (state IN ('pending','approved','rejected','expired')),
    requested_at TEXT NOT NULL,
    decided_at   TEXT,
    decided_by   TEXT NOT NULL DEFAULT '',
    note         TEXT NOT NULL DEFAULT '',
    expires_at   TEXT
);
CREATE INDEX IF NOT EXISTS idx_workflow_approvals_run
    ON workflow_approvals(run_id, state);

CREATE TABLE IF NOT EXISTS workflow_deploys (
    id             TEXT PRIMARY KEY,
    run_id         TEXT NOT NULL,
    project_id     TEXT NOT NULL DEFAULT '',
    env            TEXT NOT NULL CHECK (env IN ('test','staging','prod')),
    status         TEXT NOT NULL
                   CHECK (status IN ('pending','approved','deploying',
                                     'succeeded','failed','rolled_back')),
    commit_sha     TEXT NOT NULL DEFAULT '',
    image          TEXT NOT NULL DEFAULT '',
    rollback_point TEXT NOT NULL DEFAULT '',
    rollback_of    TEXT NOT NULL DEFAULT '',
    approval_id    TEXT NOT NULL DEFAULT '',
    reason         TEXT NOT NULL DEFAULT '',
    health_path    TEXT NOT NULL DEFAULT '',
    health_state   TEXT NOT NULL DEFAULT 'unknown'
                   CHECK (health_state IN ('unknown','passing','failing','skipped')),
    health_checked_at TEXT,
    created_at     TEXT NOT NULL,
    ended_at       TEXT
);
CREATE INDEX IF NOT EXISTS idx_workflow_deploys_run
    ON workflow_deploys(run_id, created_at);

CREATE TABLE IF NOT EXISTS workflow_projects (
    id         TEXT PRIMARY KEY,
    name       TEXT NOT NULL UNIQUE,
    repo       TEXT NOT NULL DEFAULT '',
    branch     TEXT NOT NULL DEFAULT '',
    owner      TEXT NOT NULL DEFAULT '',
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS workflow_services (
    id          TEXT PRIMARY KEY,
    project_id  TEXT NOT NULL,
    name        TEXT NOT NULL,
    image       TEXT NOT NULL DEFAULT '',
    ports       TEXT NOT NULL DEFAULT '[]',
    depends_on  TEXT NOT NULL DEFAULT '[]',
    health_path TEXT NOT NULL DEFAULT '',
    env_json    TEXT NOT NULL DEFAULT '{{}}',
    created_at  TEXT NOT NULL,
    updated_at  TEXT NOT NULL,
    UNIQUE (project_id, name)
);
CREATE INDEX IF NOT EXISTS idx_workflow_services_project
    ON workflow_services(project_id);
"""
_SCHEMA = _SCHEMA + _WORKFLOW_SQL


_RUN_COLUMNS: tuple[tuple[str, str], ...] = (
    ("permission", "TEXT NOT NULL DEFAULT ''"),
    ("parked", "INTEGER NOT NULL DEFAULT 0"),
    ("pending_json", "TEXT"),
    ("expires_at", "TEXT"),
    ("ask_count", "INTEGER NOT NULL DEFAULT 0"),
    ("cache_input_tokens", "INTEGER NOT NULL DEFAULT 0"),
    ("cache_creation_input_tokens", "INTEGER NOT NULL DEFAULT 0"),
    ("work_ms", "INTEGER NOT NULL DEFAULT 0"),
    ("wall_ms", "INTEGER NOT NULL DEFAULT 0"),
    ("error", "TEXT NOT NULL DEFAULT ''"),
    ("model_params", "TEXT NOT NULL DEFAULT ''"),
    ("web_access", "TEXT NOT NULL DEFAULT ''"),
    ("workspace_id", "TEXT NOT NULL DEFAULT ''"),
)


_SESSION_COLUMNS: tuple[tuple[str, str], ...] = (
    ("model_config", "TEXT NOT NULL DEFAULT ''"),
    ("workspace_id", "TEXT NOT NULL DEFAULT ''"),
    ("version", "INTEGER NOT NULL DEFAULT 0"),
)


_WORKSPACE_SESSION_COLUMNS: tuple[tuple[str, str], ...] = (
    ("title", "TEXT NOT NULL DEFAULT ''"),
    ("archived_at", "TEXT"),
)


_WORKSPACE_SANDBOX_COLUMNS: tuple[tuple[str, str], ...] = (
    ("lease_owner", "TEXT NOT NULL DEFAULT ''"),
    ("lease_until", "TEXT NOT NULL DEFAULT ''"),
)


_MEMORY_COLUMNS: tuple[tuple[str, str], ...] = (("workspace_id", "TEXT NOT NULL DEFAULT ''"),)


_SPAN_COLUMNS: tuple[tuple[str, str], ...] = (
    ("input_tokens", "INTEGER NOT NULL DEFAULT 0"),
    ("output_tokens", "INTEGER NOT NULL DEFAULT 0"),
    ("cache_input_tokens", "INTEGER NOT NULL DEFAULT 0"),
    ("cache_creation_input_tokens", "INTEGER NOT NULL DEFAULT 0"),
    ("seq", "INTEGER NOT NULL DEFAULT 0"),
    ("parent_id", "INTEGER"),
    ("ttft_ms", "INTEGER NOT NULL DEFAULT 0"),
)


def _repo_root(start: Path) -> Path:
    for parent in start.parents:
        if (parent / "pyproject.toml").is_file():
            return parent
    return Path.cwd()


def default_db_path() -> Path:
    override = env_str(DB_PATH_ENV)
    if override:
        return Path(override).expanduser().resolve()
    return _repo_root(Path(__file__).resolve()) / "workspace" / "observability.db"


@contextmanager
def connect(db_path: Path | None = None) -> Iterator[sqlite3.Connection]:
    path = db_path if db_path is not None else default_db_path()
    path.parent.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(path)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA foreign_keys = ON")

    conn.execute("PRAGMA journal_mode = WAL")
    conn.execute("PRAGMA busy_timeout = 5000")
    try:
        yield conn
        conn.commit()
    except Exception:
        conn.rollback()
        raise
    finally:
        conn.close()


def init_db(conn: sqlite3.Connection) -> None:
    conn.executescript(_SCHEMA)
    _migrate(conn)


def _migrate(conn: sqlite3.Connection) -> None:
    _ensure_columns(conn, "runs", _RUN_COLUMNS)

    _ensure_columns(conn, "spans", _SPAN_COLUMNS)
    _ensure_span_types(conn)
    _ensure_columns(conn, "session_states", _SESSION_COLUMNS)
    _ensure_columns(conn, "session_memories", _MEMORY_COLUMNS)
    _ensure_columns(conn, "workspace_sessions", _WORKSPACE_SESSION_COLUMNS)
    _ensure_columns(conn, "workspace_sandboxes", _WORKSPACE_SANDBOX_COLUMNS)

    _ensure_repository_sources(conn)
    _ensure_workflow_run_status(conn)
    _ensure_workflow_stage_status(conn)
    _ensure_workflow_approval_state(conn)
    _ensure_columns(conn, "workflow_approvals", _WORKFLOW_APPROVALS_EXTRAS)
    _ensure_columns(conn, "workflow_deploys", _WORKFLOW_DEPLOY_COLUMNS)
    conn.execute(_WORKFLOW_DEPLOY_PROJECT_INDEX)

    _ensure_columns(conn, "long_term_memories", _LONG_TERM_COLUMNS)

    conn.execute(_LONG_INDEX_SQL.strip().rstrip(";"))


def _ensure_repository_sources(conn: sqlite3.Connection) -> None:
    row = conn.execute(
        "SELECT sql FROM sqlite_master WHERE type='table' AND name='workspace_repositories'"
    ).fetchone()
    if row is None or "'worktree'" in str(row["sql"] or ""):
        return
    columns = (
        "workspace_id, source, managed, remote_url, branch, base_commit, "
        "credential_ref, detected_git, created_at"
    )
    conn.execute("ALTER TABLE workspace_repositories RENAME TO workspace_repositories_legacy")
    conn.execute(_WORKSPACE_REPO_REBUILD_SQL)
    conn.execute(
        f"INSERT INTO workspace_repositories ({columns}) SELECT {columns} "
        "FROM workspace_repositories_legacy"
    )
    conn.execute("DROP TABLE workspace_repositories_legacy")


def _ensure_workflow_run_status(conn: sqlite3.Connection) -> None:
    row = conn.execute(
        "SELECT sql FROM sqlite_master WHERE type='table' AND name='workflow_runs'"
    ).fetchone()
    if row is None or "'interrupted'" in str(row["sql"] or ""):
        return
    conn.execute("ALTER TABLE workflow_runs RENAME TO workflow_runs_legacy")
    conn.execute("DROP INDEX IF EXISTS idx_workflow_runs_task")
    conn.execute(_WORKFLOW_RUNS_DDL)
    columns = ", ".join(_WORKFLOW_RUNS_COLUMNS)
    conn.execute(
        f"INSERT INTO workflow_runs ({columns}) SELECT {columns} FROM workflow_runs_legacy"
    )
    conn.execute("DROP TABLE workflow_runs_legacy")
    conn.execute("CREATE INDEX IF NOT EXISTS idx_workflow_runs_task ON workflow_runs(task_id)")


def _ensure_workflow_stage_status(conn: sqlite3.Connection) -> None:
    row = conn.execute(
        "SELECT sql FROM sqlite_master WHERE type='table' AND name='workflow_stages'"
    ).fetchone()
    if row is None or "'awaiting_approval'" in str(row["sql"] or ""):
        return
    conn.execute("ALTER TABLE workflow_stages RENAME TO workflow_stages_legacy")
    conn.execute("DROP INDEX IF EXISTS idx_workflow_stages_run")
    conn.execute(_WORKFLOW_STAGES_DDL)
    columns = ", ".join(_WORKFLOW_STAGES_COLUMNS)
    conn.execute(
        f"INSERT INTO workflow_stages ({columns}) SELECT {columns} FROM workflow_stages_legacy"
    )
    conn.execute("DROP TABLE workflow_stages_legacy")
    conn.execute(
        "CREATE INDEX IF NOT EXISTS idx_workflow_stages_run ON workflow_stages(run_id, seq)"
    )


def _ensure_workflow_approval_state(conn: sqlite3.Connection) -> None:
    row = conn.execute(
        "SELECT sql FROM sqlite_master WHERE type='table' AND name='workflow_approvals'"
    ).fetchone()
    if row is None or "'expired'" in str(row["sql"] or ""):
        return
    conn.execute("ALTER TABLE workflow_approvals RENAME TO workflow_approvals_legacy")
    conn.execute("DROP INDEX IF EXISTS idx_workflow_approvals_run")
    conn.execute(_WORKFLOW_APPROVALS_DDL)
    columns = ", ".join(_WORKFLOW_APPROVALS_COLUMNS)
    conn.execute(
        f"INSERT INTO workflow_approvals ({columns}) "
        f"SELECT {columns} FROM workflow_approvals_legacy"
    )
    conn.execute("DROP TABLE workflow_approvals_legacy")
    conn.execute(
        "CREATE INDEX IF NOT EXISTS idx_workflow_approvals_run ON workflow_approvals(run_id, state)"
    )


def _ensure_span_types(conn: sqlite3.Connection) -> None:
    row = conn.execute(
        "SELECT sql FROM sqlite_master WHERE type='table' AND name='spans'"
    ).fetchone()
    if row is None or "'memory'" in str(row["sql"] or ""):
        return
    conn.execute("ALTER TABLE spans RENAME TO spans_legacy")

    conn.execute("DROP INDEX IF EXISTS idx_spans_run")

    for statement in _SPANS_DDL.split(";"):
        if statement.strip():
            conn.execute(statement)
    columns = ", ".join(_SPAN_COPY_COLUMNS)
    conn.execute(f"INSERT INTO spans ({columns}) SELECT {columns} FROM spans_legacy")
    conn.execute("DROP TABLE spans_legacy")


def _ensure_columns(
    conn: sqlite3.Connection, table: str, columns: tuple[tuple[str, str], ...]
) -> None:
    existing = {str(row["name"]) for row in conn.execute(f"PRAGMA table_info({table})")}
    for name, ddl in columns:
        if name not in existing:
            conn.execute(f"ALTER TABLE {table} ADD COLUMN {name} {ddl}")
