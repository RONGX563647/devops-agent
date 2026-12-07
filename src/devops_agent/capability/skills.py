from __future__ import annotations

import hashlib
import io
import zipfile
from dataclasses import dataclass, field
from pathlib import Path, PurePosixPath

import yaml

from devops_agent.capability.models import CapabilityError

_SCRIPT_SUFFIXES = {".sh", ".bash", ".zsh", ".ps1", ".py", ".js", ".ts", ".rb", ".pl"}


@dataclass(slots=True)
class SkillPayload:
    name: str
    description: str
    required_tools: list[str] = field(default_factory=list)
    files: dict[str, bytes] = field(default_factory=dict)
    manifest: list[dict[str, str]] = field(default_factory=list)
    has_scripts: bool = False
    source: str = "upload"

    def to_spec(self, local_path: str) -> dict[str, object]:
        return {
            "source": self.source,
            "local_path": local_path,
            "entry": "SKILL.md",
            "required_tools": self.required_tools,
            "file_manifest": self.manifest,
            "has_scripts": self.has_scripts,
        }


def _frontmatter(text: str) -> str:
    body = text.lstrip("\ufeff")
    parts = body.split("---", 2)
    if not body.startswith("---") or len(parts) < 3:
        raise CapabilityError("capability_skill_invalid", "SKILL.md 缺少完整 frontmatter")
    return parts[1]


def _meta(text: str) -> dict[str, object]:
    try:
        meta = yaml.safe_load(text) or {}
    except yaml.YAMLError as exc:
        raise CapabilityError(
            "capability_skill_invalid", f"frontmatter 不是合法 YAML: {exc}"
        ) from exc
    if not isinstance(meta, dict):
        raise CapabilityError("capability_skill_invalid", "frontmatter 必须是映射")
    return meta


def _required_tools(meta: dict[str, object]) -> list[str]:
    required = meta.get("required_tools") or []
    if not isinstance(required, list) or any(not isinstance(item, str) for item in required):
        raise CapabilityError("capability_skill_invalid", "required_tools 必须是字符串数组")
    return [str(item) for item in required]


def parse_skill_md(text: str) -> tuple[str, str, list[str]]:
    meta = _meta(_frontmatter(text))
    name = str(meta.get("name") or "").strip()
    description = str(meta.get("description") or "").strip()
    if not name or not description:
        raise CapabilityError("capability_skill_invalid", "SKILL.md 缺少 name 或 description")
    return name, description, _required_tools(meta)


def _safe_relative(name: str) -> str:
    normalized = name.replace("\\", "/")
    while normalized.startswith("./"):
        normalized = normalized[2:]
    path = PurePosixPath(normalized)
    if not normalized or path.is_absolute() or ".." in path.parts:
        raise CapabilityError("capability_skill_invalid", f"技能文件路径非法: {name}")
    if path.parts and (":" in path.parts[0] or path.parts[0].startswith("~")):
        raise CapabilityError("capability_skill_invalid", f"技能文件路径非法: {name}")
    return path.as_posix()


def _payload_from_files(raw: dict[str, bytes], source: str) -> SkillPayload:
    files = {_safe_relative(name): data for name, data in raw.items()}
    if "SKILL.md" not in files:
        raise CapabilityError("capability_skill_invalid", "技能缺少根目录 SKILL.md")
    try:
        text = files["SKILL.md"].decode("utf-8")
    except UnicodeDecodeError as exc:
        raise CapabilityError("capability_skill_invalid", "SKILL.md 不是 UTF-8") from exc
    name, description, required = parse_skill_md(text)
    manifest = [
        {"path": path, "sha256": hashlib.sha256(data).hexdigest()}
        for path, data in sorted(files.items())
    ]
    has_scripts = any(PurePosixPath(path).suffix.lower() in _SCRIPT_SUFFIXES for path in files)
    return SkillPayload(
        name=name,
        description=description,
        required_tools=required,
        files=files,
        manifest=manifest,
        has_scripts=has_scripts,
        source=source,
    )


def load_skill_zip(data: bytes, *, max_bytes: int) -> SkillPayload:
    if len(data) > max_bytes:
        raise CapabilityError("capability_limit_exceeded", "技能压缩包超过体积上限")
    files: dict[str, bytes] = {}
    total = 0
    try:
        with zipfile.ZipFile(io.BytesIO(data)) as archive:
            for info in archive.infolist():
                if info.is_dir():
                    continue
                mode = (info.external_attr >> 16) & 0o170000
                if mode == 0o120000:
                    raise CapabilityError("capability_skill_invalid", "技能包不允许符号链接")
                total += info.file_size
                if total > max_bytes:
                    raise CapabilityError("capability_limit_exceeded", "技能解压后超过体积上限")
                relative = _safe_relative(info.filename)
                files[relative] = archive.read(info)
    except zipfile.BadZipFile as exc:
        raise CapabilityError("capability_skill_invalid", "不是合法的 zip") from exc
    return _payload_from_files(files, "upload")


def load_skill_dir(path: Path, *, max_bytes: int, source: str = "path") -> SkillPayload:
    if not path.is_dir():
        raise CapabilityError("capability_skill_invalid", "技能目录不存在")
    files: dict[str, bytes] = {}
    total = 0
    for item in sorted(path.rglob("*")):
        if not item.is_file() or item.is_symlink():
            continue
        data = item.read_bytes()
        total += len(data)
        if total > max_bytes:
            raise CapabilityError("capability_limit_exceeded", "技能目录超过体积上限")
        files[item.relative_to(path).as_posix()] = data
    return _payload_from_files(files, source)


def write_skill(payload: SkillPayload, root: Path) -> Path:
    target = root / payload.name
    for relative, data in payload.files.items():
        destination = target / relative
        destination.parent.mkdir(parents=True, exist_ok=True)
        destination.write_bytes(data)
    return target


def skill_root(db_path: Path) -> Path:
    return db_path.parent / "capabilities" / "skills"
