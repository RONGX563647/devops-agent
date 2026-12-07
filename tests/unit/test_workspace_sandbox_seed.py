from __future__ import annotations

import asyncio
import subprocess
from pathlib import Path

import pytest

from devops_agent.workspace import sandbox_seed, sandbox_sync
from devops_agent.workspace import sandbox_transfer as transfer
from tests.unit.sandbox_kit import Shell, git, make_repo, posix


@pytest.fixture(autouse=True)
def _sandbox_paths(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(sandbox_seed, "BUNDLE", posix(tmp_path / "seed.bundle"))
    monkeypatch.setattr(sandbox_seed, "SNAPSHOT", posix(tmp_path / "seed.tar"))
    monkeypatch.setattr(sandbox_sync, "_PATCH", posix(tmp_path / "sync.patch"))


def test_seed_chunk_roundtrip(tmp_path: Path) -> None:
    shell = Shell()
    payload = bytes(range(256)) * 12000
    source = tmp_path / "blob.bin"
    source.write_bytes(payload)
    remote = posix(tmp_path / "sandbox" / "blob.bin")

    pushed = asyncio.run(transfer.push_file(shell, source, remote))
    assert pushed == len(payload)
    assert Path(remote).read_bytes() == payload

    assert shell.ran("cat ")
    assert len([name for name in shell.writes if ".part." in name]) == 3

    back = tmp_path / "back.bin"
    pulled = asyncio.run(transfer.pull_file(shell, remote, back))
    assert pulled == len(payload)
    assert back.read_bytes() == payload
    assert shell.ran("split -b 1048576 -d -a 6")


def test_transfer_error_keeps_stderr(tmp_path: Path) -> None:
    shell = Shell()
    with pytest.raises(transfer.SandboxTransferError) as exc:
        asyncio.run(transfer.run(shell, ["/bin/sh", "-c", "echo boom >&2; exit 3"]))
    assert exc.value.exit_code == 3
    assert "boom" in exc.value.stderr


def test_seed_secret_gate_blocks_before_bundle(tmp_path: Path) -> None:
    shell = Shell()
    host = make_repo(tmp_path / "host", extra={".env": "TOKEN=1\n"})
    with pytest.raises(sandbox_seed.SeedError) as exc:
        asyncio.run(
            sandbox_seed.seed_git(
                shell,
                host,
                repo_path=posix(tmp_path / "sbx"),
                patterns=[".env", "*.pem", "secrets/**"],
                max_bytes=1 << 20,
                timeout=60,
            )
        )
    assert exc.value.code == "sandbox_seed_contains_secret"
    assert exc.value.extra["paths"] == [".env"]
    assert shell.writes == []
    assert not shell.ran("bundle")


def test_seed_secret_gate_matches_nested_patterns(tmp_path: Path) -> None:
    host = make_repo(tmp_path / "host", extra={"secrets/prod.yaml": "k: v\n", "a/b/.env": "T=1\n"})
    leaks = sandbox_seed.leak_paths(host, ["secrets/**", ".env"])
    assert leaks == ["a/b/.env", "secrets/prod.yaml"]


def test_seed_secret_gate_allows_env_templates(tmp_path: Path) -> None:
    host = make_repo(
        tmp_path / "host",
        extra={
            ".env.example": "TOKEN=\n",
            ".env.sample": "TOKEN=\n",
            ".env": "TOKEN=real-secret\n",
        },
    )
    leaks = sandbox_seed.leak_paths(host, [".env", ".env.*", "*.pem"])
    assert leaks == [".env"]


def test_seed_secret_gate_explicit_template_still_blocks(tmp_path: Path) -> None:
    host = make_repo(tmp_path / "host", extra={".env.example": "TOKEN=\n"})
    assert sandbox_seed.leak_paths(host, [".env.example"]) == [".env.example"]


def test_seed_shallow_builds_synthetic_git_repo(tmp_path: Path) -> None:
    origin = make_repo(tmp_path / "origin")
    (origin / "second.txt").write_text("v2\n", encoding="utf-8")
    git(origin, "add", "-A")
    git(origin, "commit", "-q", "-m", "second")

    shallow = tmp_path / "shallow"
    subprocess.run(  # noqa: S603 - 测试自己拼参数
        ["git", "clone", "--depth=1", origin.as_uri(), str(shallow)],
        capture_output=True,
        check=True,
    )
    assert sandbox_seed.is_shallow(shallow)

    shell = Shell()
    remote = tmp_path / "sbx" / "repo"
    digest, history, _ = asyncio.run(
        sandbox_seed.seed_shallow(
            shell,
            shallow,
            repo_path=posix(remote),
            patterns=[],
            max_bytes=64 << 20,
            timeout=120,
        )
    )
    assert digest == sandbox_seed.SHALLOW
    assert history is True
    assert git(remote, "rev-parse", "--abbrev-ref", "HEAD") == "agent/workspace"
    assert (remote / "README.md").is_file()

    worktree = tmp_path / "wt-shallow"
    asyncio.run(
        sandbox_seed.ensure_worktree(
            shell,
            posix(remote),
            path=posix(worktree),
            branch="agent/ws_shallow-abcdef12",
        )
    )
    assert (worktree / ".git").is_file()


def test_digest_ignores_working_tree_changes(tmp_path: Path) -> None:
    host = make_repo(tmp_path / "host")
    before = sandbox_seed.digest_of(host)
    (host / "README.md").write_text("dirty\n", encoding="utf-8")
    assert sandbox_seed.digest_of(host) == before
    git(host, "commit", "-q", "-am", "commit it")
    assert sandbox_seed.digest_of(host) != before


def test_is_dirty_ignores_gitignored_files(tmp_path: Path) -> None:
    host = make_repo(tmp_path / "host", extra={".gitignore": "ignored.txt\n"})
    assert sandbox_seed.is_dirty(host) is False
    (host / "new.txt").write_text("new\n", encoding="utf-8")
    assert sandbox_seed.is_dirty(host) is True
    (host / "new.txt").unlink()
    (host / "ignored.txt").write_text("ignored\n", encoding="utf-8")
    assert sandbox_seed.is_dirty(host) is False


def test_seed_size_gate(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    shell = Shell()
    host = make_repo(tmp_path / "host")

    def fake_bundle(root: Path, dest: Path, timeout: float = 120.0, ref: str = "") -> int:
        del root, timeout, ref
        dest.write_bytes(b"x" * 4096)
        return 4096

    monkeypatch.setattr(sandbox_seed, "create_bundle", fake_bundle)
    with pytest.raises(sandbox_seed.SeedError) as exc:
        asyncio.run(
            sandbox_seed.seed_git(
                shell,
                host,
                repo_path=posix(tmp_path / "sbx"),
                patterns=[],
                max_bytes=1024,
                timeout=60,
            )
        )
    assert exc.value.code == "sandbox_seed_too_large"
    assert exc.value.extra["bytes"] == 4096
    assert shell.writes == []


def test_seed_no_commits_sentinel_is_idempotent(tmp_path: Path) -> None:
    shell = Shell()
    host = tmp_path / "host"
    host.mkdir()
    git(host, "init", "-q")
    remote = tmp_path / "sbx"
    digest, history, _ = asyncio.run(
        sandbox_seed.seed_git(
            shell,
            host,
            repo_path=posix(remote),
            patterns=[],
            max_bytes=1 << 20,
            timeout=60,
        )
    )
    assert digest == sandbox_seed.NO_COMMITS
    assert history is False
    assert (remote / ".git").is_dir()

    (remote / "written-in-sandbox.txt").write_text("keep me", encoding="utf-8")
    again, _, _ = asyncio.run(
        sandbox_seed.seed_git(
            shell,
            host,
            repo_path=posix(remote),
            patterns=[],
            max_bytes=1 << 20,
            timeout=60,
        )
    )
    assert again == sandbox_seed.NO_COMMITS
    assert (remote / "written-in-sandbox.txt").is_file()


def test_seed_git_clone_then_ff_only(tmp_path: Path) -> None:
    shell = Shell()
    host = make_repo(tmp_path / "host")
    remote = tmp_path / "sbx" / "repo"

    digest, history, _ = asyncio.run(
        sandbox_seed.seed_git(
            shell,
            host,
            repo_path=posix(remote),
            patterns=[],
            max_bytes=64 << 20,
            timeout=120,
        )
    )
    assert history is True
    assert digest == sandbox_seed.digest_of(host)
    assert git(remote, "rev-parse", "--abbrev-ref", "HEAD") == "agent/workspace"

    (host / "README.md").write_text("seed v2\n", encoding="utf-8")
    git(host, "commit", "-q", "-am", "second")
    assert sandbox_seed.digest_of(host) != digest

    again, _, advanced = asyncio.run(
        sandbox_seed.seed_git(
            shell,
            host,
            repo_path=posix(remote),
            patterns=[],
            max_bytes=64 << 20,
            timeout=120,
        )
    )
    assert again == sandbox_seed.digest_of(host)
    assert advanced is True
    assert shell.ran("fetch")
    assert shell.ran("merge --ff-only")

    assert git(remote, "rev-parse", "HEAD") == git(host, "rev-parse", "HEAD")
    assert (remote / "README.md").read_text(encoding="utf-8") == "seed v2\n"


def test_seed_git_clone_pins_branch(tmp_path: Path) -> None:
    shell = Shell()
    host = make_repo(tmp_path / "host")
    remote = tmp_path / "sbx" / "repo"

    asyncio.run(
        sandbox_seed.seed_git(
            shell,
            host,
            repo_path=posix(remote),
            patterns=[],
            max_bytes=64 << 20,
            timeout=120,
        )
    )
    clone_calls = [call for call in shell.calls if "clone" in call]
    assert clone_calls, "seed 应当执行 clone"
    assert "-b" in clone_calls[0]
    assert "master" in clone_calls[0] or "main" in clone_calls[0]


def test_seed_git_reclones_when_sandbox_repo_is_empty(tmp_path: Path) -> None:
    shell = Shell()
    host = make_repo(tmp_path / "host")
    remote = tmp_path / "sbx" / "repo"
    remote.mkdir(parents=True)
    subprocess.run(["git", "init", "-q", str(remote)], capture_output=True, check=True)

    digest, history, _ = asyncio.run(
        sandbox_seed.seed_git(
            shell,
            host,
            repo_path=posix(remote),
            patterns=[],
            max_bytes=64 << 20,
            timeout=120,
        )
    )
    assert history is True
    assert digest == sandbox_seed.digest_of(host)
    assert git(remote, "rev-parse", "--abbrev-ref", "HEAD") == "agent/workspace"
    assert shell.ran("clone")


def test_seed_git_can_skip_git_preflight(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    shell = Shell()
    host = make_repo(tmp_path / "host")
    called: list[object] = []

    async def fake_require_git(backend: object) -> None:
        called.append(backend)
        raise AssertionError("check_git=false 时不该探 git")

    monkeypatch.setattr(sandbox_seed, "require_git", fake_require_git)
    _, history, advanced = asyncio.run(
        sandbox_seed.seed_git(
            shell,
            host,
            repo_path=posix(tmp_path / "sbx"),
            patterns=[],
            max_bytes=64 << 20,
            timeout=120,
            check_git=False,
        )
    )
    assert called == []
    assert history is True
    assert advanced is True


def test_seed_git_reports_behind_when_ff_fails(tmp_path: Path) -> None:
    shell = Shell()
    host = make_repo(tmp_path / "host")
    remote = tmp_path / "sbx" / "repo"
    args = {
        "repo_path": posix(remote),
        "patterns": [],
        "max_bytes": 64 << 20,
        "timeout": 120,
    }
    _, _, advanced = asyncio.run(sandbox_seed.seed_git(shell, host, **args))
    assert advanced is True

    (remote / "README.md").write_text("sandbox local edit\n", encoding="utf-8")
    (host / "README.md").write_text("host v2\n", encoding="utf-8")
    git(host, "commit", "-q", "-am", "second")

    _, _, advanced = asyncio.run(sandbox_seed.seed_git(shell, host, **args))
    assert advanced is False
    assert (remote / "README.md").read_text(encoding="utf-8") == "sandbox local edit\n"


def test_ensure_worktree_is_idempotent(tmp_path: Path) -> None:
    shell = Shell()
    repo = make_repo(tmp_path / "repo")
    path = posix(tmp_path / "wt-abc")
    branch = "agent/ws_x-abcdef12"

    asyncio.run(sandbox_seed.ensure_worktree(shell, posix(repo), path=path, branch=branch))
    assert Path(path).is_dir()
    staged = Path(path) / "session.txt"
    staged.write_text("work\n", encoding="utf-8")
    git(Path(path), "add", "-A")
    git(Path(path), "commit", "-q", "-m", "session work")
    head = git(Path(path), "rev-parse", "HEAD")

    asyncio.run(sandbox_seed.ensure_worktree(shell, posix(repo), path=path, branch=branch))
    assert git(Path(path), "rev-parse", "HEAD") == head
    assert (Path(path) / "session.txt").is_file()


def test_ensure_worktree_attaches_existing_branch(tmp_path: Path) -> None:
    shell = Shell()
    repo = make_repo(tmp_path / "repo")
    branch = "agent/ws_y-11112222"
    git(repo, "branch", branch)
    path = posix(tmp_path / "wt-other")
    asyncio.run(sandbox_seed.ensure_worktree(shell, posix(repo), path=path, branch=branch))
    assert git(Path(path), "rev-parse", "--abbrev-ref", "HEAD") == branch


def test_snapshot_seed_skips_rebuildable_dirs(tmp_path: Path) -> None:
    shell = Shell()
    host = tmp_path / "host"
    (host / "src").mkdir(parents=True)
    (host / "src" / "a.py").write_text("print(1)\n", encoding="utf-8")
    (host / "node_modules" / "pkg").mkdir(parents=True)
    (host / "node_modules" / "pkg" / "index.js").write_text("x\n", encoding="utf-8")
    remote = tmp_path / "snap"

    digest, history, _ = asyncio.run(
        sandbox_seed.seed_snapshot(
            shell,
            host,
            repo_path=posix(remote),
            patterns=[],
            max_bytes=1 << 20,
            timeout=60,
        )
    )
    assert history is False
    assert digest == sandbox_seed.digest_of(host)
    assert (remote / "src" / "a.py").read_text(encoding="utf-8") == "print(1)\n"
    assert not (remote / "node_modules").exists()


def test_snapshot_seed_excludes_untracked_secrets(tmp_path: Path) -> None:
    shell = Shell()
    host = tmp_path / "host"
    host.mkdir()
    (host / ".env").write_text("TOKEN=secret\n", encoding="utf-8")
    (host / "secrets").mkdir()
    (host / "secrets" / "prod.yaml").write_text("key: value\n", encoding="utf-8")
    (host / "ok.txt").write_text("ok\n", encoding="utf-8")
    remote = tmp_path / "snap"

    asyncio.run(
        sandbox_seed.seed_snapshot(
            shell,
            host,
            repo_path=posix(remote),
            patterns=[".env", ".env.*", "secrets/**"],
            max_bytes=1 << 20,
            timeout=60,
        )
    )
    assert not (remote / ".env").exists()
    assert not (remote / "secrets" / "prod.yaml").exists()
    assert (remote / "ok.txt").read_text(encoding="utf-8") == "ok\n"


def test_seed_git_bundles_only_current_branch(tmp_path: Path) -> None:
    shell = Shell()
    host = make_repo(tmp_path / "host")
    base = git(host, "rev-parse", "--abbrev-ref", "HEAD")
    git(host, "checkout", "-q", "-b", "other")
    (host / "other.txt").write_text("other\n", encoding="utf-8")
    git(host, "add", "-A")
    git(host, "commit", "-q", "-m", "other")
    git(host, "checkout", "-q", base)
    remote = tmp_path / "sbx"

    asyncio.run(
        sandbox_seed.seed_git(
            shell,
            host,
            repo_path=posix(remote),
            patterns=[],
            max_bytes=64 << 20,
            timeout=120,
        )
    )
    branches = git(remote, "branch", "-a")
    assert "other" not in branches
    assert base in branches


def test_sync_out_does_not_shell_interpret_session_id(tmp_path: Path) -> None:
    shell = Shell()
    repo = make_repo(tmp_path / "sbx")
    (repo / "a.txt").write_text("changed\n", encoding="utf-8")
    marker = tmp_path / "pwned"
    session = f"x'; touch {marker}; #"

    result = asyncio.run(
        sandbox_sync.sync_out(
            shell,
            workdir=posix(repo),
            artifacts=tmp_path / "artifacts",
            reason="manual",
            session_id=session,
            max_bytes=1 << 20,
            timeout=60,
        )
    )
    assert result["committed"] is True
    assert not marker.exists()
    assert git(repo, "log", "-1", "--format=%s") == f"agent: session {session} turn"


def test_sync_out_writes_patch_without_applying(tmp_path: Path) -> None:
    shell = Shell()
    repo = make_repo(tmp_path / "sbx")
    (repo / "README.md").write_text("changed\n", encoding="utf-8")
    artifacts = tmp_path / "artifacts"

    result = asyncio.run(
        sandbox_sync.sync_out(
            shell,
            workdir=posix(repo),
            artifacts=artifacts,
            reason="manual",
            session_id="s-123",
            max_bytes=1 << 20,
            timeout=120,
        )
    )
    assert result["truncated"] is False
    assert result["committed"] is True
    patch = Path(str(result["path"]))
    assert patch.parent == artifacts
    assert patch.name.startswith("manual-s123-")
    assert patch.suffix == ".patch"
    assert "README.md" in patch.read_text(encoding="utf-8")

    assert (repo / "README.md").read_text(encoding="utf-8") == "changed\n"

    clean = asyncio.run(
        sandbox_sync.sync_out(
            shell,
            workdir=posix(repo),
            artifacts=artifacts,
            reason="manual",
            session_id="s-123",
            max_bytes=1 << 20,
            timeout=120,
        )
    )
    assert clean["path"] == ""
    assert len(list(artifacts.iterdir())) == 1


def test_sync_out_truncates_with_stat(tmp_path: Path) -> None:
    shell = Shell()
    repo = make_repo(tmp_path / "sbx")
    (repo / "big.txt").write_text("line\n" * 500, encoding="utf-8")

    result = asyncio.run(
        sandbox_sync.sync_out(
            shell,
            workdir=posix(repo),
            artifacts=tmp_path / "artifacts",
            reason="delete",
            session_id="",
            max_bytes=32,
            timeout=120,
        )
    )
    assert result["truncated"] is True
    assert str(result["path"]).endswith(".patch.partial")
    body = Path(str(result["path"])).read_text(encoding="utf-8")
    assert body.startswith("# truncated: stat follows")
    assert "big.txt" in body


def test_sync_out_without_history(tmp_path: Path) -> None:
    shell = Shell()
    plain = tmp_path / "plain"
    plain.mkdir()
    result = asyncio.run(
        sandbox_sync.sync_out(
            shell,
            workdir=posix(plain),
            artifacts=tmp_path / "artifacts",
            reason="manual",
            session_id="s1",
            max_bytes=1 << 20,
            timeout=60,
        )
    )
    assert result["path"] == ""
    assert result["code"] == "sandbox_history_unavailable"


def test_worktree_idle_gate_and_remove(tmp_path: Path) -> None:
    shell = Shell()
    repo = make_repo(tmp_path / "repo")
    path = posix(tmp_path / "wt")
    asyncio.run(sandbox_seed.ensure_worktree(shell, posix(repo), path=path, branch="agent/x"))
    base = asyncio.run(sandbox_seed.repo_head(shell, posix(repo)))
    assert base
    assert asyncio.run(sandbox_seed.worktree_is_idle(shell, path=path, base_commit=base)) is True

    (tmp_path / "wt" / "README.md").write_text("dirty\n", encoding="utf-8")
    assert asyncio.run(sandbox_seed.worktree_is_idle(shell, path=path, base_commit=base)) is False
    git(Path(path), "add", "-A")
    git(Path(path), "commit", "-q", "-m", "change")
    assert asyncio.run(sandbox_seed.worktree_is_idle(shell, path=path, base_commit=base)) is False

    asyncio.run(
        sandbox_seed.remove_worktree(shell, repo_path=posix(repo), path=path, branch="agent/x")
    )
    assert not (tmp_path / "wt").exists()
