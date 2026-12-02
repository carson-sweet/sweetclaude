# Verification and Enforcement Hardening Plan — Revision

**Version:** 1.1

**Date:** 2026-12-01

**Supersedes:** v1.0 (same date). Recommendation 4 is re-scoped; all other recommendations stand unchanged.

## Why this revision exists

Implementing Recommendation 4 surfaced a fact the plan missed: SweetClaude 5.1.2 deliberately removed the release receipt system and the release gate. `scripts/release_gate.py`, `scripts/release_evidence_local.py`, the receipt validators, and the `release` manifest section are gone by decision, and `CONTRIBUTING.md` states the current policy: releasing depends on the unit, live enforcement, routing, and docs-claims suites being run, with no receipt or evidence gate.

The v1.0 recommendation to generate and commit an evidence bundle in CI would have resurrected a deliberately removed system. It is withdrawn.

## Recommendation 4 (re-scoped) — Correct the release docs and make the paid suites one command

**Story:** ISSUE-304. **Status:** implemented 2026-12-01.

**Objective:** The release documentation describes the release process that exists, and the paid suites are cheap enough to actually run before a release.

**What was done:**

1. `GOVERNANCE.md:59` now says the README badge is a dynamic shields.io badge that updates on publish, replacing the instruction to hand-edit a static badge.
2. `CONTRIBUTING.md` step 2 no longer lists the badge among the version bumps, and step 3 points at `.github/workflows/behavioral.yml` (delivered by ISSUE-301) for the paid suites, noting that release notes reference the latest report.
3. `tests/test_release_process_docs.py` pins all three doc facts: the governance badge description, the absence of a badge bump step, and the behavioral-workflow reference in the release checklist.
4. The untracked `docs/release-evidence/5.1.2/` directory is output of the retired receipt system. The recorded decision is to remove it, pending owner confirmation because deletion is destructive.

**Acceptance criteria:** see ISSUE-304, which carries the re-scope and the per-item status.

## Unchanged

Recommendations 1, 2, 3, and 5, the sequencing, and the epic-level verification standard are unchanged from v1.0.