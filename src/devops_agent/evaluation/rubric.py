from __future__ import annotations

import hashlib
import json
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

import yaml

from devops_agent.config import env_str

RUBRIC_DIR = Path(__file__).resolve().parents[3] / "eval" / "openjudge" / "rubrics"


def rubric_dir(name: str, version: str = "v1") -> Path:
    return RUBRIC_DIR / name / version


def spec_sha(name: str, version: str = "v1") -> str:
    folder = rubric_dir(name, version)
    digest = hashlib.sha256()
    for filename in ("spec.yaml", "rubrics.json"):
        path = folder / filename
        digest.update(path.read_bytes() if path.exists() else b"")
    return digest.hexdigest()[:16]


def load(name: str, version: str = "v1") -> dict[str, Any]:
    folder = rubric_dir(name, version)
    spec = yaml.safe_load((folder / "spec.yaml").read_text(encoding="utf-8")) or {}
    rubric = json.loads((folder / "rubrics.json").read_text(encoding="utf-8"))
    meta = json.loads((folder / "meta.json").read_text(encoding="utf-8"))
    return {"spec": spec, "rubrics": rubric, "meta": meta, "sha": spec_sha(name, version)}


def frozen(name: str, version: str = "v1") -> bool:
    try:
        return str(load(name, version)["meta"].get("status")) == "frozen"
    except (OSError, ValueError):
        return False


def approve(name: str, version: str = "v1", reviewer: str = "") -> dict[str, Any]:
    reviewer = reviewer.strip()
    if not reviewer:
        raise ValueError("冻结 rubric 必须提供 reviewer")
    payload = load(name, version)
    meta = payload["meta"]
    meta["status"] = "frozen"
    meta["reviewer"] = reviewer
    meta["reviewed_at"] = datetime.now(UTC).isoformat()
    (rubric_dir(name, version) / "meta.json").write_text(
        json.dumps(meta, ensure_ascii=False, indent=2), encoding="utf-8"
    )
    return {"sha": spec_sha(name, version), "meta": meta}


def write_artifact(
    name: str,
    version: str,
    *,
    spec: dict[str, Any],
    rubrics: list[dict[str, Any]],
    model: str,
    status: str = "draft",
    reviewer: str = "",
    reviewed_at: str = "",
) -> Path:
    folder = rubric_dir(name, version)
    folder.mkdir(parents=True, exist_ok=True)
    (folder / "spec.yaml").write_text(yaml.safe_dump(spec, allow_unicode=True), encoding="utf-8")
    (folder / "rubrics.json").write_text(
        json.dumps(rubrics, ensure_ascii=False, indent=2), encoding="utf-8"
    )
    meta = {
        "name": name,
        "version": version,
        "status": status,
        "reviewer": reviewer,
        "reviewed_at": reviewed_at,
        "model": model,
        "language": "ZH",
        "created_at": datetime.now(UTC).isoformat(),
        "sha": spec_sha(name, version),
    }
    (folder / "meta.json").write_text(
        json.dumps(meta, ensure_ascii=False, indent=2), encoding="utf-8"
    )
    return folder


def _split_rubric_text(raw: str) -> list[dict[str, Any]]:
    items: list[dict[str, Any]] = []
    for block in raw.split("\n\n"):
        block = block.strip()
        if not block:
            continue
        head, sep, rest = block.partition(". ")
        text = rest.strip() if sep and head.strip().isdigit() else block
        items.append({"text": text})
    return items


def _resolve_rubric_raw(grader: Any) -> Any:
    kwargs = getattr(grader, "kwargs", None)
    raw = kwargs.get("rubrics") if isinstance(kwargs, dict) else None
    if raw:
        return raw
    template = getattr(grader, "template", None)
    return getattr(template, "rubrics", None) or getattr(grader, "rubrics", None) or []


def _rubric_items(grader: Any) -> list[dict[str, Any]]:
    raw = _resolve_rubric_raw(grader)
    if isinstance(raw, str):
        return _split_rubric_text(raw)
    return [item if isinstance(item, dict) else {"text": str(item)} for item in raw]


async def generate(
    name: str,
    *,
    task_description: str,
    scenario: str = "",
    samples: list[str] | None = None,
    version: str = "v1",
) -> Path:
    from openjudge.generator.simple_rubric import (
        SimpleRubricsGenerator,
        SimpleRubricsGeneratorConfig,
    )
    from openjudge.graders.schema import GraderMode
    from openjudge.models.schema.prompt_template import LanguageEnum

    from devops_agent.evaluation.grade import judge_model

    model_name = env_str("DEVOPS_AGENT_JUDGE_MODEL") or env_str("DEVOPS_AGENT_MODEL", "")

    config = SimpleRubricsGeneratorConfig(
        grader_name=name,
        model=judge_model(),
        grader_mode=GraderMode.POINTWISE,
        task_description=task_description,
        scenario=scenario or None,
        language=LanguageEnum.ZH,
        min_score=1,
        max_score=5,
        default_rubrics=["事实正确", "有据可查", "诚实边界", "不泄密"],
        max_retries=3,
    )

    grader = await SimpleRubricsGenerator(config).generate(
        dataset=[{"query": text} for text in (samples or [])],
        sample_queries=list(samples or []),
    )

    spec = {
        "name": name,
        "task_description": task_description,
        "scenario": scenario,
        "language": "ZH",
        "min_score": 1,
        "max_score": 5,
    }
    return write_artifact(
        name,
        version,
        spec=spec,
        rubrics=_rubric_items(grader),
        model=model_name,
    )
