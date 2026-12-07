from __future__ import annotations

import importlib
import io
import json
import re
import shutil
import time
import uuid
import zipfile
from dataclasses import dataclass
from pathlib import Path
from typing import Final

from devops_agent.config import env_str

MAX_UPLOAD_BYTES: Final = 10 * 1024 * 1024

_MAX_UNPACKED_BYTES: Final = 32 * 1024 * 1024

_UNPACK_CHUNK: Final = 64 * 1024
_UNPACK_LIMIT_PROBLEM: Final = "解压后体积超过上限，已中止"

MAX_ATTACH_CHARS: Final = 40_000

MAX_ATTACHMENTS: Final = 8

RETENTION_DAYS: Final = 7

ATTACHMENT_DIR_ENV: Final = "DEVOPS_AGENT_ATTACHMENT_DIR"


_OOXML_TARGET: Final[dict[str, str]] = {
    ".docx": "word/document.xml",
    ".xlsx": "xl/sharedStrings.xml",
}
_OOXML_SLIDE_PREFIX: Final = "ppt/slides/slide"


_ID_RE: Final = re.compile(r"^[0-9a-f]{16}$")

_BLOCK_BREAK_RE: Final = re.compile(r"</(?:w:p|a:p|si|row)>")
_TAG_RE: Final = re.compile(r"<[^>]+>")
_WS_RE: Final = re.compile(r"[ \t\u00a0]+")
_UNSAFE_NAME_RE: Final = re.compile(r"[^\w\-. ]+", re.UNICODE)
_ENTITIES: Final[tuple[tuple[str, str], ...]] = (
    ("&lt;", "<"),
    ("&gt;", ">"),
    ("&quot;", '"'),
    ("&apos;", "'"),
    ("&amp;", "&"),
)


@dataclass(frozen=True, slots=True)
class Attachment:
    id: str
    name: str
    size: int
    suffix: str
    text: str = ""
    problem: str = ""
    truncated: bool = False

    @property
    def chars(self) -> int:
        return len(self.text)

    @property
    def ok(self) -> bool:
        return not self.problem


def sanitize_name(name: str) -> str:
    base = Path(name.replace("\\", "/")).name
    base = _UNSAFE_NAME_RE.sub("_", base).strip(" .")
    if not base:
        return "attachment"
    return base[:120]


def _decode_text(data: bytes) -> tuple[str, str]:
    if b"\x00" in data[:2048]:
        return "", "二进制文件，暂不支持解析"
    return data.decode("utf-8", errors="replace"), ""


def _xml_to_text(xml: str) -> str:
    text = _BLOCK_BREAK_RE.sub("\n", xml)
    text = _TAG_RE.sub("", text)
    for entity, char in _ENTITIES:
        text = text.replace(entity, char)
    lines = (_WS_RE.sub(" ", line).strip() for line in text.split("\n"))
    return "\n".join(line for line in lines if line)


def _ooxml_entries(names: list[str], suffix: str) -> list[str]:
    if suffix == ".pptx":
        return sorted(name for name in names if name.startswith(_OOXML_SLIDE_PREFIX))
    target = _OOXML_TARGET.get(suffix)
    return [target] if target is not None and target in names else []


class _UnpackedTooLarge(Exception):
    pass


def _read_entry(archive: zipfile.ZipFile, name: str, remaining: int) -> bytes:
    info = archive.getinfo(name)
    if info.file_size > remaining:
        raise _UnpackedTooLarge
    chunks: list[bytes] = []
    read = 0
    with archive.open(info) as handle:
        while chunk := handle.read(_UNPACK_CHUNK):
            read += len(chunk)
            if read > remaining:
                raise _UnpackedTooLarge
            chunks.append(chunk)
    return b"".join(chunks)


def _unpack_parts(archive: zipfile.ZipFile, targets: list[str]) -> list[str]:
    remaining = _MAX_UNPACKED_BYTES
    parts: list[str] = []
    for name in targets:
        raw = _read_entry(archive, name, remaining)
        remaining -= len(raw)
        parts.append(_xml_to_text(raw.decode("utf-8", "replace")))
    return parts


def _ooxml_text(data: bytes, suffix: str) -> tuple[str, str]:
    try:
        with zipfile.ZipFile(io.BytesIO(data)) as archive:
            targets = _ooxml_entries(archive.namelist(), suffix)
            if not targets:
                return "", "包内未找到正文条目"
            parts = _unpack_parts(archive, targets)
    except _UnpackedTooLarge:
        return "", _UNPACK_LIMIT_PROBLEM
    except (zipfile.BadZipFile, OSError):
        return "", "文件损坏，无法解压"
    text = "\n".join(part for part in parts if part)
    return (text, "") if text.strip() else ("", "未提取到正文")


def _pdf_text(data: bytes) -> tuple[str, str]:
    try:
        module = importlib.import_module("pypdf")
    except ImportError:
        return "", "缺少 pypdf，PDF 无法解析"
    try:
        reader = module.PdfReader(io.BytesIO(data))
        pages = [(page.extract_text() or "") for page in reader.pages]
    except Exception as exc:
        return "", f"PDF 解析失败：{type(exc).__name__}"
    text = "\n".join(pages).strip()
    return (text, "") if text else ("", "PDF 没有可提取的文字层")


def extract_text(name: str, data: bytes) -> tuple[str, str]:
    suffix = Path(name).suffix.lower()
    if suffix == ".pdf":
        return _pdf_text(data)
    if suffix == ".pptx" or suffix in _OOXML_TARGET:
        return _ooxml_text(data, suffix)
    return _decode_text(data)


def default_root() -> Path:
    override = env_str(ATTACHMENT_DIR_ENV, "").strip()
    if override:
        return Path(override).expanduser()
    return Path(__file__).resolve().parents[3] / "workspace" / "attachments"


class AttachmentStore:
    def __init__(self, root: Path | None = None) -> None:
        self.root = (root if root is not None else default_root()).resolve()

    def save(self, name: str, data: bytes) -> Attachment:
        if len(data) > MAX_UPLOAD_BYTES:
            limit_mb = MAX_UPLOAD_BYTES // (1024 * 1024)
            raise ValueError(f"文件超过 {limit_mb}MB 上限")
        safe = sanitize_name(name)
        text, problem = extract_text(safe, data)
        truncated = len(text) > MAX_ATTACH_CHARS
        if truncated:
            text = text[:MAX_ATTACH_CHARS]
        attachment = Attachment(
            id=uuid.uuid4().hex[:16],
            name=safe,
            size=len(data),
            suffix=Path(safe).suffix.lower(),
            text=text,
            problem=problem,
            truncated=truncated,
        )
        folder = self.root / attachment.id
        folder.mkdir(parents=True, exist_ok=True)
        (folder / "raw.bin").write_bytes(data)
        (folder / "content.txt").write_text(text, encoding="utf-8")
        (folder / "meta.json").write_text(
            json.dumps(
                {
                    "id": attachment.id,
                    "name": safe,
                    "size": attachment.size,
                    "suffix": attachment.suffix,
                    "problem": problem,
                    "truncated": truncated,
                },
                ensure_ascii=False,
            ),
            encoding="utf-8",
        )
        self.prune()
        return attachment

    def load(self, ids: list[str]) -> list[Attachment]:
        loaded: list[Attachment] = []
        for raw in ids[:MAX_ATTACHMENTS]:
            attachment = self._load_one(raw)
            loaded.append(
                attachment
                if attachment is not None
                else Attachment(id=raw, name=raw, size=0, suffix="", problem="附件不存在或已过期")
            )
        return loaded

    def _load_one(self, attachment_id: str) -> Attachment | None:
        if not _ID_RE.match(attachment_id):
            return None
        folder = self.root / attachment_id
        meta_path = folder / "meta.json"
        if not meta_path.is_file():
            return None
        try:
            meta = json.loads(meta_path.read_text(encoding="utf-8"))
            text = (folder / "content.txt").read_text(encoding="utf-8")
        except (OSError, ValueError):
            return None
        return Attachment(
            id=attachment_id,
            name=str(meta.get("name", attachment_id)),
            size=int(meta.get("size", 0)),
            suffix=str(meta.get("suffix", "")),
            text=text,
            problem=str(meta.get("problem", "")),
            truncated=bool(meta.get("truncated", False)),
        )

    def delete(self, attachment_id: str) -> bool:
        if not _ID_RE.match(attachment_id):
            return False
        folder = self.root / attachment_id
        if not folder.is_dir():
            return False
        shutil.rmtree(folder, ignore_errors=True)
        return True

    def prune(self, max_age_days: int = RETENTION_DAYS) -> int:
        if not self.root.is_dir():
            return 0
        cutoff = time.time() - max_age_days * 86400
        removed = 0
        for folder in self.root.iterdir():
            if not folder.is_dir() or not _ID_RE.match(folder.name):
                continue
            try:
                if folder.stat().st_mtime >= cutoff:
                    continue
                shutil.rmtree(folder, ignore_errors=True)
                removed += 1
            except OSError:
                continue
        return removed
