"""Release-process docs must match the release process that exists.

5.1.2 removed release receipts and the release gate, and #185 made the README
badge dynamic. GOVERNANCE.md and CONTRIBUTING.md still described the old
world, which is how a future releaser (or co-maintainer) learns the wrong
process.
"""
from pathlib import Path

REPO = Path(__file__).parents[1]
GOVERNANCE = REPO / "GOVERNANCE.md"
CONTRIBUTING = REPO / "CONTRIBUTING.md"


def test_governance_does_not_describe_the_badge_as_static():
    text = GOVERNANCE.read_text(encoding="utf-8")
    assert "badge in `README.md` is static" not in text, (
        "the README badge has been a dynamic shields.io badge since #185"
    )
    assert "dynamic" in text.lower(), (
        "GOVERNANCE.md must say what the badge actually is"
    )


def test_contributing_does_not_tell_releasers_to_bump_the_badge():
    text = CONTRIBUTING.read_text(encoding="utf-8")
    assert "the version badge near the top of `README.md`" not in text, (
        "the badge tracks the latest GitHub release; there is nothing to bump"
    )


def test_contributing_runs_the_behavioral_suites_through_ci():
    text = CONTRIBUTING.read_text(encoding="utf-8")
    assert "behavioral.yml" in text, (
        "the release checklist must point at the behavioral workflow so the "
        "paid suites are one command, not a local-only ritual"
    )