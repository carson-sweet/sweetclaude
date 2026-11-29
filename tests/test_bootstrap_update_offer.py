import json
import re
import subprocess
import sys
from pathlib import Path

import pytest
import yaml

REPO = Path(__file__).resolve().parents[1]
BOOTSTRAP = REPO / "skills" / "bootstrap" / "SKILL.md"


def _decision_block() -> str:
    text = BOOTSTRAP.read_text(encoding="utf-8")
    start = text.index("Read `framework.update.available`")
    match = re.search(r"```bash\n(.*?)```", text[start:], re.DOTALL)
    return match.group(1)


def _run(tmp_path, *, project_installed, running, available, declined=None):
    state = tmp_path / ".sweetclaude" / "state"
    state.mkdir(parents=True)
    (state / "sweetclaude.yaml").write_text(yaml.safe_dump({
        "framework": {
            "installed_version": project_installed,
            "update": {"available": available, "declined": declined},
        }
    }))
    plugin_root = tmp_path / "plugin"
    plugin_root.mkdir()
    (plugin_root / "package.json").write_text(json.dumps({"version": running}))
    result = subprocess.run(
        ["bash", "-c", _decision_block()],
        cwd=tmp_path,
        env={"CLAUDE_PLUGIN_ROOT": str(plugin_root), "PATH": f"{Path(sys.executable).parent}:/usr/bin:/bin"},
        capture_output=True,
        text=True,
    )
    assert result.returncode == 0, result.stderr
    return result.stdout.strip()


@pytest.mark.parametrize("project_installed", ["5.1.2", "5.1.4"])
def test_older_recorded_version_is_not_offered_to_newer_running_plugin(tmp_path, project_installed):
    assert _run(tmp_path, project_installed=project_installed, running="5.1.4", available="5.1.3") == "DECISION=silent"


def test_same_version_is_not_offered(tmp_path):
    assert _run(tmp_path, project_installed="5.1.4", running="5.1.4", available="5.1.4") == "DECISION=silent"


def test_newer_version_is_offered(tmp_path):
    assert _run(tmp_path, project_installed="5.1.3", running="5.1.3", available="5.1.4") == "DECISION=prompt"


def test_newer_version_is_offered_when_running_version_unreadable(tmp_path):
    assert _run(tmp_path, project_installed="5.1.3", running="", available="5.1.4") == "DECISION=prompt"


def test_decline_rule_still_applies(tmp_path):
    assert _run(tmp_path, project_installed="5.1.3", running="5.1.3", available="5.1.4", declined="5.1.4") == "DECISION=silent_declined|5"
