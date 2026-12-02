"""CI workflow contracts (ISSUE-236): pytest runs on pull requests.

The repo's only prior workflow was tag-triggered and ran no tests, so
regressions surfaced only at local full-suite runs (ISSUE-233 Cluster A went
undetected from 2026-06-21 to 2026-07-13). These tests pin the PR-time gate.
"""
import re
from pathlib import Path

import pytest
import yaml

WORKFLOW = Path(__file__).parents[1] / ".github" / "workflows" / "test.yml"


def _load():
    assert WORKFLOW.is_file(), "PR test workflow .github/workflows/test.yml missing"
    return yaml.safe_load(WORKFLOW.read_text(encoding="utf-8"))


def test_workflow_triggers_on_prs_to_release_branches():
    data = _load()
    on = data.get("on") or data.get(True)
    assert on, "workflow must declare triggers"
    pr = on.get("pull_request")
    assert pr is not None, "workflow must trigger on pull_request"
    branches = pr.get("branches", [])
    assert "main" in branches
    assert "beta-4.x" not in branches, "beta channel is retired (ISSUE-241)"


def test_workflow_runs_on_pushes_to_main():
    data = _load()
    on = data.get("on") or data.get(True)
    push = on.get("push")
    assert push is not None, (
        "workflow must run on pushes to main so direct release-prep commits "
        "get the same test coverage as pull requests"
    )
    branches = push.get("branches", [])
    assert "main" in branches


def test_workflow_runs_pytest_over_tests_dir():
    text = WORKFLOW.read_text(encoding="utf-8")
    assert re.search(r"pytest\s+tests/", text), (
        "workflow must run pytest over tests/"
    )


def test_workflow_installs_playwright_browsers():
    text = WORKFLOW.read_text(encoding="utf-8")
    assert "playwright install" in text, (
        "the UI suite needs chromium — install it, never silently skip"
    )


def test_workflow_actions_are_sha_pinned():
    text = WORKFLOW.read_text(encoding="utf-8")
    uses = re.findall(r"uses:\s*(\S+)", text)
    assert uses, "workflow must use at least checkout"
    for ref in uses:
        assert re.match(r"^[\w./-]+@[0-9a-f]{40}$", ref), (
            f"action not SHA-pinned: {ref}"
        )


def test_workflow_permissions_least_privilege():
    data = _load()
    perms = data.get("permissions")
    assert perms == {"contents": "read"}, (
        "top-level permissions must be contents: read only"
    )


def test_workflow_pins_python_311():
    text = WORKFLOW.read_text(encoding="utf-8")
    assert re.search(r"python-version:\s*['\"]?3\.11", text), (
        "CI must match local dev Python 3.11"
    )


def test_workflow_runs_ruff_lint():
    text = WORKFLOW.read_text(encoding="utf-8")
    assert re.search(r"ruff check", text), (
        "workflow must run the ruff lint gate before the suite"
    )


def test_requirements_dev_pins_ruff():
    reqs = (Path(__file__).parents[1] / "requirements-dev.txt").read_text(encoding="utf-8")
    assert re.search(r"^ruff==\d", reqs, re.MULTILINE), (
        "requirements-dev.txt must pin ruff so CI and local runs match"
    )


RELEASE_WORKFLOW = Path(__file__).parents[1] / ".github" / "workflows" / "release.yml"


def test_workflow_runs_docs_claims_repo_check_on_prs():
    text = WORKFLOW.read_text(encoding="utf-8")
    assert "scripts/docs_claims_check.py" in text, (
        "user-facing docs must carry only resolvable claims — run the "
        "docs-claims checker on every PR"
    )


def test_release_workflow_reruns_docs_claims_check_at_tag_time():
    text = RELEASE_WORKFLOW.read_text(encoding="utf-8")
    assert "scripts/docs_claims_check.py" in text, (
        "the tagged commit's docs must be re-checked at release time"
    )


@pytest.mark.parametrize(
    "workflow",
    sorted((Path(__file__).parents[1] / ".github" / "workflows").glob("*.yml")),
    ids=lambda p: p.name,
)
def test_workflow_files_are_valid_yaml(workflow):
    data = yaml.safe_load(workflow.read_text(encoding="utf-8"))
    assert isinstance(data, dict) and "jobs" in data, (
        f"{workflow.name} must be valid YAML with a jobs section"
    )


BEHAVIORAL_WORKFLOW = Path(__file__).parents[1] / ".github" / "workflows" / "behavioral.yml"
BEHAVIORAL_README = Path(__file__).parents[1] / "docs" / "testing" / "behavioral-e2e" / "README.md"


def _load_behavioral():
    assert BEHAVIORAL_WORKFLOW.is_file(), "behavioral workflow .github/workflows/behavioral.yml missing"
    return yaml.safe_load(BEHAVIORAL_WORKFLOW.read_text(encoding="utf-8"))


def _behavioral_steps():
    data = _load_behavioral()
    steps = []
    for job in (data.get("jobs") or {}).values():
        steps.extend(job.get("steps") or [])
    return steps


def test_behavioral_workflow_triggers_on_dispatch_schedule_and_call():
    data = _load_behavioral()
    on = data.get("on") or data.get(True)
    assert on, "behavioral workflow must declare triggers"
    assert "workflow_dispatch" in on, "manual runs must be possible"
    assert "schedule" in on, "the suites must run without a human remembering"
    assert "workflow_call" in on, "the release workflow must be able to invoke it"


def test_behavioral_workflow_actions_are_sha_pinned():
    text = BEHAVIORAL_WORKFLOW.read_text(encoding="utf-8")
    uses = re.findall(r"uses:\s*(\S+)", text)
    assert uses, "behavioral workflow must use at least checkout"
    for ref in uses:
        assert re.match(r"^[\w./-]+@[0-9a-f]{40}$", ref), (
            f"action not SHA-pinned: {ref}"
        )


def test_behavioral_workflow_permissions_least_privilege():
    data = _load_behavioral()
    assert data.get("permissions") == {"contents": "read"}, (
        "top-level permissions must be contents: read only"
    )


def test_behavioral_workflow_installs_python_dependencies():
    text = BEHAVIORAL_WORKFLOW.read_text(encoding="utf-8")
    assert re.search(r"pip install[^\n]*\bpyyaml\b", text), (
        "routing_behavior.py imports yaml — the workflow must install PyYAML"
    )
    assert re.search(r"pip install[^\n]*\bopenai\b", text), (
        "the judged tier needs the openai backend"
    )


def test_behavioral_workflow_fails_closed_without_api_key():
    text = BEHAVIORAL_WORKFLOW.read_text(encoding="utf-8")
    assert "secrets.ANTHROPIC_API_KEY" in text, (
        "the paid routing suite must authenticate with a repository secret"
    )
    assert "::error::" in text and "ANTHROPIC_API_KEY" in text, (
        "a missing key must stop the run with a clear message, not fail mysteriously"
    )


def test_behavioral_workflow_runs_routing_with_a_cost_cap_and_transcripts():
    text = BEHAVIORAL_WORKFLOW.read_text(encoding="utf-8")
    assert "scripts/routing_behavior.py" in text
    assert "--run-budget" in text, "the suite must carry a spend cap"
    assert "--transcripts" in text, (
        "the judge needs the session transcripts the routing run captures"
    )


def test_behavioral_workflow_writes_judge_report_as_jsonl():
    text = BEHAVIORAL_WORKFLOW.read_text(encoding="utf-8")
    assert "json.dumps(json.load" in text, (
        "behavioral_judge.py --format json is pretty-printed; compact it so "
        "the .jsonl artifact is one object per line"
    )


def test_behavioral_workflow_judge_tier_is_report_only():
    steps = _behavioral_steps()
    judge_steps = [s for s in steps if "scripts/behavioral_judge.py" in (s.get("run") or "")]
    assert judge_steps, "the judged tier must run behavioral_judge.py"
    for step in judge_steps:
        assert step.get("continue-on-error") is True, (
            "the model-judged tier reports and never gates"
        )
    routing_steps = [s for s in steps if "scripts/routing_behavior.py" in (s.get("run") or "")]
    assert routing_steps, "the deterministic tier must run routing_behavior.py"
    for step in routing_steps:
        assert step.get("continue-on-error") is not True, (
            "the deterministic routing tier is the gating tier"
        )


def test_behavioral_workflow_uploads_evidence_artifacts():
    text = BEHAVIORAL_WORKFLOW.read_text(encoding="utf-8")
    assert "actions/upload-artifact" in text
    assert "docs/testing/behavioral-e2e" in text, (
        "routing evidence must be written where the repo already keeps it"
    )


def test_behavioral_readme_documents_the_ci_tiers():
    text = BEHAVIORAL_README.read_text(encoding="utf-8")
    assert "deterministic" in text.lower(), "README must name the gating tier"
    assert "judged" in text.lower(), "README must name the reporting tier"
    assert "model-version" in text.lower() or "model version" in text.lower(), (
        "README must explain model-version-tagged reports"
    )


def test_release_workflow_references_behavioral_evidence():
    text = RELEASE_WORKFLOW.read_text(encoding="utf-8")
    assert "docs/testing/behavioral-e2e" in text, (
        "release notes must reference the behavioral report for the tagged version"
    )
