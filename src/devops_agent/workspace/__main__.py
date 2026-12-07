from __future__ import annotations

import argparse
import json
import sys
from collections.abc import Callable
from dataclasses import asdict
from typing import Any

from devops_agent.config import load_workspace
from devops_agent.workspace import errors
from devops_agent.workspace.service import WorkspaceService


def _service() -> WorkspaceService:
    return WorkspaceService(load_workspace())


def _print(payload: Any) -> None:
    print(json.dumps(payload, ensure_ascii=False, indent=2))


def _build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(prog="workspace", description="工作区管理（SPEC-0021）")
    sub = parser.add_subparsers(dest="command", required=True)

    sub.add_parser("list", help="列出工作区")
    sub.add_parser("status", help="查看详情").add_argument("id")

    create = sub.add_parser("create", help="创建工作区")
    create.add_argument("--name", required=True)
    create.add_argument("--local", default="", help="引用本地目录")
    create.add_argument(
        "--mode",
        default="auto",
        choices=["auto", "worktree", "in_place"],
        help="本地来源落盘方式：auto=git 仓库开工作树，worktree/in_place 强制",
    )
    create.add_argument("--git", default="", help="从远端克隆")
    create.add_argument("--branch", default="")
    create.add_argument("--credential", default="", help="secrets 里的凭据名")
    create.add_argument("--profile", default=None, help="默认权限档位")

    bind = sub.add_parser("bind", help="把会话绑定到工作区")
    bind.add_argument("id")
    bind.add_argument("--session", required=True)

    archive = sub.add_parser("archive", help="归档")
    archive.add_argument("id")

    delete = sub.add_parser("delete", help="删除")
    delete.add_argument("id")
    delete.add_argument("--force", action="store_true")
    delete.add_argument("--keep-memory", action="store_true")
    return parser


def _cmd_list(service: WorkspaceService, args: Any) -> None:
    _print(service.list())


def _cmd_status(service: WorkspaceService, args: Any) -> None:
    _print(service.detail(args.id))


def _cmd_create(service: WorkspaceService, args: Any) -> None:
    if bool(args.local) == bool(args.git):
        raise errors.WorkspaceError(errors.SOURCE_INVALID, "--local 与 --git 必须二选一")
    if args.local:
        workspace = service.create_local(
            args.name, args.local, args.profile, mode=args.mode, branch=args.branch
        )
        _print(asdict(workspace))
        return
    _print(
        asdict(
            service.create_git(
                args.name,
                args.git,
                branch=args.branch,
                credential_ref=args.credential,
                default_profile=args.profile,
            )
        )
    )


def _cmd_bind(service: WorkspaceService, args: Any) -> None:
    _print(asdict(service.bind_session(args.session, args.id)))


def _cmd_archive(service: WorkspaceService, args: Any) -> None:
    _print(asdict(service.archive(args.id)))


def _cmd_delete(service: WorkspaceService, args: Any) -> None:
    _print(service.delete(args.id, force=args.force))


_HANDLERS: dict[str, Callable[[WorkspaceService, Any], None]] = {
    "list": _cmd_list,
    "status": _cmd_status,
    "create": _cmd_create,
    "bind": _cmd_bind,
    "archive": _cmd_archive,
    "delete": _cmd_delete,
}


def main(argv: list[str] | None = None) -> int:
    args = _build_parser().parse_args(argv)
    service = _service()
    try:
        _HANDLERS[args.command](service, args)
    except errors.WorkspaceError as exc:
        print(json.dumps({"error": exc.code, "message": exc.message, **exc.extra}), file=sys.stderr)
        return 2
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
