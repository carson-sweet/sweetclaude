"""The co-maintainer on-ramp must exist and name the core areas.

GOVERNANCE.md gives a second maintainer review authority over the hook
system, migration registry, orchestration layer, and config/. The on-ramp is
what makes that review possible without the first maintainer in the room.
"""
from pathlib import Path

REPO = Path(__file__).parents[1]
ON_RAMP = REPO / "docs" / "design" / "maintainer-on-ramp.md"
CONTRIBUTING = REPO / "CONTRIBUTING.md"


def test_on_ramp_covers_the_three_core_areas():
    text = ON_RAMP.read_text(encoding="utf-8").lower()
    for area in ("hook system", "migration registry", "orchestration layer"):
        assert area in text, f"on-ramp must cover the {area}"


def test_on_ramp_names_entry_points_and_guarding_tests():
    text = ON_RAMP.read_text(encoding="utf-8")
    for reference in (
        "hooks/lib/hook_io.py",
        "hooks/lib/context.sh",
        "config/migration-registry.yaml",
        "scripts/orchestrator.py",
        "tests/test_hook_behavior.py",
        "tests/test_hook_context.py",
        "tests/test-migrate-taxonomy-e2e.py",
        "tests/test-orchestrator-loop.py",
    ):
        assert reference in text, f"on-ramp must point at {reference}"


def test_on_ramp_has_a_first_review_checklist():
    text = ON_RAMP.read_text(encoding="utf-8").lower()
    assert "first-review checklist" in text


def test_contributing_links_the_on_ramp():
    assert "maintainer-on-ramp" in CONTRIBUTING.read_text(encoding="utf-8"), (
        "contributors must be able to find the on-ramp from CONTRIBUTING.md"
    )