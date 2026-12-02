"""One hook-context call replaces the per-hook state/phase resolution.

The enforcement hooks each re-resolved the project dir, state dir, phase and
tdd_phase with several cold python3 processes per tool call. hook_context
returns all of it in one call, and the fan-out budgets below pin the number of
python3 processes a representative Write/Edit may spawn. Behavior must not
change: the hook behavior and protocol suites are the characterization tests.
"""
from __future__ import annotations

import json
import subprocess
import sys
from pathlib import Path

import pytest
import yaml

REPO = Path(__file__).parents[1]
HOOKS = REPO / "hooks"
sys.path.insert(0, str(HOOKS / "lib"))

import hook_io  # noqa: E402

REAL_PYTHON = sys.executable


@pytest.fixture(autouse=True)
def _no_project_env(monkeypatch):
    monkeypatch.delenv("CLAUDE_PROJECT_DIR", raising=False)

SHIM = """#!/bin/bash
echo x >> "$HOOK_FANOUT_COUNT"
exec {real} "$@"
"""


def _project(tmp_path: Path, *, phase="IMPLEMENT", tdd_phase="implementing", guardian=True, test_command=True):
    project = tmp_path / "project"
    state = project / ".sweetclaude" / "state"
    state.mkdir(parents=True)
    (state / "sweetclaude.yaml").write_text(yaml.safe_dump({
        "schema_version": 2,
        "work": {"active": {"id": "ISSUE-1", "phase": phase, "tdd_phase": tdd_phase}},
    }), encoding="utf-8")
    if guardian:
        (state / "guardian-enabled").touch()
    if test_command:
        (state / "project.yaml").write_text(yaml.safe_dump({
            "testing": {"test_command": "true", "timeout_seconds": 10},
        }), encoding="utf-8")
    subprocess.run(["git", "init", "-q", "-b", "main", str(project)], capture_output=True, timeout=30)
    return project


def _payload(project: Path, tool: str, file_path: Path) -> dict:
    return {
        "tool_name": tool,
        "tool_input": {"file_path": str(file_path)},
        "cwd": str(project),
    }


def _count_python_spawns(tmp_path: Path, hook: str, payload: dict, project: Path) -> int:
    bindir = tmp_path / "bin"
    bindir.mkdir(exist_ok=True)
    count = tmp_path / "count"
    shim = bindir / "python3"
    shim.write_text(SHIM.format(real=REAL_PYTHON), encoding="utf-8")
    shim.chmod(0o755)
    env = {
        "PATH": f"{bindir}:{Path(REAL_PYTHON).parent}:/usr/bin:/bin",
        "HOME": str(tmp_path),
        "CLAUDE_PROJECT_DIR": str(project),
        "HOOK_FANOUT_COUNT": str(count),
    }
    subprocess.run(["bash", str(HOOKS / hook)], input=json.dumps(payload),
                   capture_output=True, text=True, env=env, timeout=60)
    return len(count.read_text().splitlines()) if count.exists() else 0


# --- hook_context unit behavior -------------------------------------------

def test_context_reads_canonical_state(tmp_path):
    project = _project(tmp_path)
    ctx = hook_io.hook_context({
        "tool_name": "Write",
        "tool_input": {"file_path": str(project / "src" / "app.py")},
        "cwd": str(project),
    })
    assert ctx["project_dir"] == str(project)
    assert ctx["state_dir"] == str(project / ".sweetclaude" / "state")
    assert ctx["phase"] == "IMPLEMENT"
    assert ctx["tdd_phase"] == "implementing"
    assert ctx["guardian_enabled"] is True
    assert ctx["rel_path"] == "src/app.py"
    assert ctx["is_source_file"] is True


def test_context_falls_back_to_phase_yaml(tmp_path):
    project = tmp_path / "project"
    state = project / ".sweetclaude" / "state"
    state.mkdir(parents=True)
    (state / "phase.yaml").write_text(yaml.safe_dump({"phase": "design", "tdd_phase": "red"}), encoding="utf-8")
    ctx = hook_io.hook_context({"tool_name": "Write", "tool_input": {"file_path": str(project / "a.py")}, "cwd": str(project)})
    assert ctx["phase"] == "design"
    assert ctx["tdd_phase"] == "red"


def test_context_finds_legacy_state_dir(tmp_path):
    project = tmp_path / "project"
    project.mkdir()
    legacy = tmp_path / "project-sweetclaude" / "state"
    legacy.mkdir(parents=True)
    (legacy / "phase.yaml").write_text(yaml.safe_dump({"phase": "implement"}), encoding="utf-8")
    ctx = hook_io.hook_context({"tool_name": "Write", "tool_input": {"file_path": str(project / "a.py")}, "cwd": str(project)})
    assert ctx["state_dir"] == str(legacy)
    assert ctx["phase"] == "implement"


def test_context_reports_git_commit_and_preflight_exemption(tmp_path):
    project = _project(tmp_path)
    commit = hook_io.hook_context({
        "tool_name": "Bash",
        "tool_input": {"command": "git add . && git commit -m x"},
        "cwd": str(project),
    })
    assert commit["is_git_commit"] is True
    assert commit["preflight_exempt"] is False
    remedy = hook_io.hook_context({
        "tool_name": "Bash",
        "tool_input": {"command": "mkdir -p .sweetclaude/state"},
        "cwd": str(project),
    })
    assert remedy["preflight_exempt"] is True


# --- process fan-out budgets ----------------------------------------------

@pytest.mark.parametrize(
    ("hook", "tool", "relative", "budget"),
    [
        ("tdd-prewrite-guardian.sh", "Write", "tests/test_x.py", 2),
        ("test-guardian.sh", "Write", "src/app.py", 2),
        ("test-guardian.sh", "Write", "tests/test_x.py", 3),
        ("auto-test-runner.sh", "Edit", "src/app.py", 3),
        ("artifact-guardian.sh", "Bash", None, 1),
    ],
)
def test_hook_spawns_at_most_budget_python_processes(tmp_path, hook, tool, relative, budget):
    project = _project(tmp_path)
    if tool == "Bash":
        payload = {"tool_name": "Bash", "tool_input": {"command": "ls"}, "cwd": str(project)}
    else:
        target = project / relative
        target.parent.mkdir(parents=True, exist_ok=True)
        payload = _payload(project, tool, target)
    assert _count_python_spawns(tmp_path, hook, payload, project) <= budget