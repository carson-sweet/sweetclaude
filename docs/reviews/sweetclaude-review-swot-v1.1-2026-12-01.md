# SweetClaude 5.1.5 Release Review and Project SWOT — Correction

**Version:** 1.1

**Date:** 2026-12-01

**Supersedes:** v1.0 (same date). One finding was wrong; everything else in v1.0 stands unchanged.

## Correction

v1.0 said the release-evidence practice had "lapsed" and recommended restoring evidence generation in CI. That was wrong. SweetClaude 5.1.2 deliberately removed the release receipt system — `scripts/release_gate.py`, `scripts/release_evidence_local.py`, the receipt validators, and the `release` manifest section — and the release gate with it. The CHANGELOG states: "Releases no longer generate, commit, or validate receipts." The committed evidence directories for 5.1.0 and 5.1.1 are remnants of that removed system, and the untracked `docs/release-evidence/5.1.2/` directory is leftover output from it.

The current release policy, documented in `CONTRIBUTING.md`, is that releasing depends on the suites being run: the unit suite, the live enforcement suite, the routing suite, and the docs-claims check. There is no receipt or evidence gate, by decision.

## Corrected recommendation 4

Do not generate release receipts in CI. Instead:

- Correct the stale release docs. `GOVERNANCE.md:59` described the README badge as static and `CONTRIBUTING.md` step 2 told releasers to bump it; the badge has been a dynamic shields.io badge since #185. Both are fixed, pinned by `tests/test_release_process_docs.py`.
- Make the paid suites one command. The release checklist now points at `.github/workflows/behavioral.yml` (delivered by ISSUE-301), and the release notes reference the latest behavioral report and state when the paid suites did not run.
- Remove the untracked `docs/release-evidence/5.1.2/` directory after owner confirmation, since it belongs to the retired format.

## What this changes in the SWOT

The "release-evidence lapse" weakness is withdrawn. The underlying observation that 5.1.5 shipped without running the paid suites remains true, and it is now addressed by making those suites a CI workflow rather than a local ritual. The opportunity "evidence as a product feature" is narrowed to the capability ledger, which is current, and does not extend to resurrecting release receipts.

All other findings, strengths, weaknesses, opportunities, threats, and recommendations in v1.0 are unchanged.