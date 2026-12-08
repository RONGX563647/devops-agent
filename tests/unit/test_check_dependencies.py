from __future__ import annotations

import importlib.util
import sys
from pathlib import Path
from types import ModuleType

import pytest

ROOT = Path(__file__).resolve().parents[2]


def _load(name: str) -> ModuleType:
    path = ROOT / "scripts" / f"{name}.py"
    spec = importlib.util.spec_from_file_location(name, path)
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    sys.modules[name] = module
    spec.loader.exec_module(module)
    return module


check_dependencies = _load("check_dependencies")


def test_export_reads_the_lockfile_with_every_audited_extra(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    seen: list[list[str]] = []

    def fake_run(argv: list[str], cwd: Path) -> tuple[int, str, str]:
        seen.append(argv)
        target = Path(argv[argv.index("-o") + 1])
        target.write_text("pytest==8.0.0\n", encoding="utf-8")
        return 0, "", ""

    monkeypatch.setattr(check_dependencies, "_run", fake_run)
    path = check_dependencies._export_requirements(ROOT)
    try:
        argv = seen[0]
        assert argv[:2] == ["uv", "export"]
        assert "--frozen" in argv
        assert "--no-emit-project" in argv
        assert path.read_text(encoding="utf-8") == "pytest==8.0.0\n"
        extras = [argv[index + 1] for index, token in enumerate(argv) if token == "--extra"]
        assert extras == list(check_dependencies.AUDITED_EXTRAS)
    finally:
        path.unlink(missing_ok=True)


def test_export_failure_surfaces_as_scan_error(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(
        check_dependencies, "_run", lambda argv, cwd: (1, "", "uv: command not found")
    )
    with pytest.raises(check_dependencies.DependencyScanError, match="uv export"):
        check_dependencies._export_requirements(ROOT)


def test_scan_python_audits_the_exported_lock_without_resolution(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    seen: list[list[str]] = []

    def fake_run(argv: list[str], cwd: Path) -> tuple[int, str, str]:
        seen.append(argv)
        if argv[0] == "uv":
            target = Path(argv[argv.index("-o") + 1])
            target.write_text("urllib3==2.0.0\n", encoding="utf-8")
            return 0, "", ""
        payload = '{"dependencies": [{"name": "urllib3", "vulns": [{"id": "GHSA-1"}]}]}'
        return 0, payload, ""

    monkeypatch.setattr(check_dependencies, "_run", fake_run)
    findings = check_dependencies.scan_python(ROOT)
    assert findings == [("urllib3", "GHSA-1")]
    audit = seen[1]
    assert "--no-deps" in audit
    assert "--disable-pip" in audit
    requirements = Path(audit[audit.index("-r") + 1])
    assert not requirements.exists()


def test_scan_python_reports_missing_pip_audit(monkeypatch: pytest.MonkeyPatch) -> None:
    def fake_run(argv: list[str], cwd: Path) -> tuple[int, str, str]:
        if argv[0] == "uv":
            Path(argv[argv.index("-o") + 1]).write_text("", encoding="utf-8")
            return 0, "", ""
        return 1, "", "No module named pip_audit"

    monkeypatch.setattr(check_dependencies, "_run", fake_run)
    with pytest.raises(check_dependencies.DependencyScanError, match="pip-audit"):
        check_dependencies.scan_python(ROOT)


def test_scan_npm_reports_missing_npm(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    web = tmp_path / "web"
    web.mkdir()
    (web / "package-lock.json").write_text("{}", encoding="utf-8")
    monkeypatch.setattr(check_dependencies.shutil, "which", lambda name: None)
    with pytest.raises(check_dependencies.DependencyScanError, match="npm"):
        check_dependencies.scan_npm(tmp_path)


def test_scan_npm_runs_audit_against_the_public_registry(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    web = tmp_path / "web"
    web.mkdir()
    (web / "package-lock.json").write_text("{}", encoding="utf-8")
    seen: list[list[str]] = []

    def fake_run(argv: list[str], cwd: Path) -> tuple[int, str, str]:
        seen.append(argv)
        payload = (
            '{"vulnerabilities": {"react-router": '
            '{"via": [{"url": "https://github.com/advisories/GHSA-x"}]}}}'
        )
        return 1, payload, ""

    monkeypatch.setattr(check_dependencies.shutil, "which", lambda name: "/usr/bin/npm")
    monkeypatch.setattr(check_dependencies, "_run", fake_run)
    findings = check_dependencies.scan_npm(tmp_path)
    assert findings == [("react-router", "GHSA-x")]
    assert seen[0][:3] == [
        "/usr/bin/npm",
        "audit",
        f"--registry={check_dependencies.NPM_REGISTRY}",
    ]
