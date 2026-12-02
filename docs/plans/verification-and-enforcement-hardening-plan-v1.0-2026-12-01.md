# Verification and Enforcement Hardening Plan

**Version:** 1.0

**Date:** 2026-12-01

**Source:** Recommendations in `docs/reviews/sweetclaude-review-swot-v1.0-2026-12-01.md` (5.1.5 release review and project SWOT).

**Tracking:** Epic EP-006 with stories ISSUE-301 through ISSUE-305.

**Goal:** Close the gap between the discipline SweetClaude markets and the discipline that is verified automatically, then reduce the cost and key-person risk of the enforcement layer.

## How this relates to work already in flight

Several recommendations extend work that already exists. Do not duplicate it.

- EP-005 "Close the known unknowns" (active) owns observational verification: ISSUE-275 scored the behavioral contracts for the first time (done), ISSUE-279 measures the rubric judge against a real model backend (open), ISSUE-296 adds contracts for six uncovered rule sections (open), ISSUE-297 scores mechanically-observable rules from transcript artifacts (open). Recommendation 1 is the CI automation layer that makes those results repeatable; it depends on EP-005 and should not re-implement scoring.
- ISSUE-299 (open, EP-004) builds a harness that extracts and executes code blocks from skills. The 5.1.5 test already uses that pattern for the bootstrap decision block. Recommendation 2 should reuse whatever harness ISSUE-299 lands rather than inventing a second extraction helper.
- ISSUE-300 (open) is about bootstrap token cost per session, measured in dollars. Recommendation 3 is about hook process latency, measured in wall-clock milliseconds. They are adjacent and should share a measurement harness, but neither blocks the other.
- `docs/testing/behavioral-e2e/` already holds dated routing evidence and a routing review. Recommendation 1 formalizes that ad hoc practice into CI.

## Sequencing

Recommendation 2 first: it is small, self-contained, and removes the only findings from the 5.1.5 release. Recommendation 1 second because it is the differentiator and everything else in the verification story depends on it. Recommendation 4 third because release evidence reuses the CI plumbing from recommendation 1. Recommendation 3 fourth, after the behavioral CI safety net exists, because it refactors the enforcement layer and needs that net to catch regressions. Recommendation 5 runs continuously alongside the others and is a standing priority, not a phase.

Each story is independently shippable. No story requires another story in this epic to be merged first, except where noted.

## Recommendation 1 — Behavioral regression CI

**Story:** ISSUE-301. **Effort:** l. **Depends on:** EP-005 for contract coverage and judge calibration; can start with the 16 contracts and 33 routing cases that exist today.

**Objective:** The behavioral judge and routing suite run without a human remembering to run them, and every release states whether they ran.

**Implementation steps:**

1. Read `scripts/behavioral_judge.py`, `scripts/routing_behavior.py`, `tests/behavioral/routing_cases.yaml`, and the existing evidence under `docs/testing/behavioral-e2e/` to learn the current invocation, required environment, and cost per run. Record the per-run dollar cost before designing the schedule.
2. Add `.github/workflows/behavioral.yml` with three triggers: `workflow_dispatch` with a model-version input, a weekly schedule, and a reusable `workflow_call` so the release workflow can invoke it. Use the same SHA-pinning and least-privilege conventions as `test.yml` and `release.yml`.
3. Split the suite into a deterministic tier and a judged tier. The routing suite and any mechanical scorers landed by ISSUE-297 are deterministic and may gate. The model-judged contracts report scores with run-to-run variance and must not fail a build on a single sample. Record the split in the workflow and in `docs/testing/behavioral-e2e/README.md`.
4. Write results to `docs/testing/behavioral-e2e/` as model-version-tagged artifacts (for example `routing-<version>-<model>.json` and a judge summary), following the naming already used there. Upload the same files as workflow artifacts.
5. Cap cost: read the API key from repository secrets, set a per-run budget, and fail closed with a clear message when the secret is absent so forks do not fail mysteriously.
6. Extend `tests/test_ci_workflows.py` to assert the new workflow exists, is SHA-pinned, declares the schedule, and separates the gating tier from the reporting tier. This keeps the workflow itself under the repo's existing CI contract tests.
7. Wire `release.yml` to reference the most recent behavioral report for the tagged version and to state in the release notes whether the paid suites ran, replacing the current ad hoc "not run" sentence in release commits.

**Acceptance criteria:** see ISSUE-301. **Risks:** judge flakiness eroding trust (mitigated by the tier split), API cost (mitigated by the cap and weekly cadence), and EP-005 slippage (mitigated by starting with existing contracts).

## Recommendation 2 — Harden the 5.1.5 update-offer guard

**Story:** ISSUE-302. **Effort:** s. **Depends on:** nothing. Do this first.

**Objective:** The bootstrap update-offer guard's fallback paths are tested, and its fail-open behavior on non-semver versions is a documented decision rather than an accident.

**Implementation steps:**

1. In `tests/test_bootstrap_update_offer.py`, add cases that point `CLAUDE_PLUGIN_ROOT` at a directory with no `package.json`, and at a `package.json` containing malformed JSON. Both must produce `DECISION=prompt` via the `installed_version` fallback, proving the `except Exception` branch at `skills/bootstrap/SKILL.md:472-473` works.
2. Add a case where `available` is not `x.y.z` (for example `5.10`, which YAML parses as a float, or `5.2`). Decide and document the intended behavior. Either assert the current fail-open-to-old-behavior with a comment explaining why it is safe, or tighten `semver_key` to handle short versions. Record the decision in the test name.
3. Change `json.load(open(package_json))` at `skills/bootstrap/SKILL.md:471` to use a context manager.
4. If ISSUE-299 has landed its skill-code extraction harness by then, move the `_decision_block()` helper onto it; otherwise leave the local helper and note the duplication for ISSUE-299 to absorb.
5. Run `python3 -m pytest tests/test_bootstrap_update_offer.py -q` and the bootstrap-related tests.

**Acceptance criteria:** see ISSUE-302. **Risks:** none beyond touching a skill that is loaded every session; keep the change to the guard and its tests.

## Recommendation 3 — Consolidate hook state resolution and cut process fan-out

**Story:** ISSUE-303. **Effort:** l. **Depends on:** recommendation 1's safety net is preferred before merging the fan-out change; the centralization itself can start any time.

**Objective:** One implementation of state resolution, and measurably fewer processes spawned per tool call, with identical allow/deny behavior.

**Implementation steps:**

1. Characterize before changing. Run `tests/test_hook_behavior.py`, `tests/hooks/`, `tests/test_hook_protocol_contract_extra.py`, and the hook-related suites to establish a green baseline. Add characterization cases for any hook whose state-resolution path is not covered, especially the legacy `${PROJECT_DIR}-sweetclaude/state` fallback that only `auto-test-runner.sh` currently honors.
2. Measure the current cost. Add a small benchmark script under `scripts/` (or a test-only helper) that feeds a representative Write/Edit payload through each matching hook and counts subprocess spawns and wall-clock time. Record the baseline in the story. Coordinate the harness with ISSUE-300 so token cost and latency share one measurement entry point.
3. Centralize state resolution in `hooks/lib/hook_io.py`: one subcommand that returns the resolved state directory (`.sweetclaude/state` with the legacy fallback), the canonical phase and `tdd_phase` from `sweetclaude.yaml` with the `phase.yaml` mirror fallback, and the guardian flag. Replace the copy-pasted blocks in `tdd-prewrite-guardian.sh`, `auto-test-runner.sh`, `test-guardian.sh`, `wip-limit.sh`, the story gates, and `state-regenerator.sh` with calls to it.
4. Cut process fan-out. The largest win is collapsing the multiple `hook_io.py` invocations per hook into one call that returns all needed fields as JSON, and having each hook parse once. Evaluate a resident helper only if the one-call-per-hook change does not meet the latency target; a daemon adds lifecycle risk and should be justified by measurement.
5. Re-run the full hook behavior and protocol suites after each step. Any allow/deny change is a regression unless the story explicitly records it as an intended fix.
6. Record before/after process counts and latency in the story and in a short evidence file under `.sweetclaude/` or `docs/`, following the repo's evidence conventions.

**Acceptance criteria:** see ISSUE-303. **Risks:** this is the enforcement layer, so a subtle behavior change could silently weaken TDD or WIP gates. Mitigations: characterization first, behavior-identical refactors in small commits, and the behavioral CI from recommendation 1 running before merge.

## Recommendation 4 — Release evidence in CI and the governance correction

**Story:** ISSUE-304. **Effort:** m. **Depends on:** recommendation 1's workflow patterns; can reuse its artifact-upload approach.

**Objective:** Every tagged release carries its evidence bundle, and the governance document describes the badge that actually exists.

**Implementation steps:**

1. Extend `.github/workflows/release.yml` to generate an evidence bundle on tag: `docs_claims_check.py` output, upgrade-path verification, and the live-enforcement suite where secrets and budget allow. Always-run evidence must not depend on paid secrets; paid evidence is marked skipped when unavailable rather than silently absent.
2. Attach the bundle to the GitHub release and commit it under `docs/release-evidence/<version>/`, restoring the practice that stopped after 5.1.1. Decide explicitly whether to commit the untracked `docs/release-evidence/5.1.2/` directory or remove it, and record the decision.
3. Correct `GOVERNANCE.md:59`: the README badge is a dynamic shields.io badge tracking the latest GitHub release (since #185), so the manual bump instruction is wrong. State what is actually required at release time, which is nothing for the badge.
4. Run `python3 scripts/docs_claims_check.py` and the release/manifest tests after the edits.

**Acceptance criteria:** see ISSUE-304. **Risks:** committing from CI requires write permission in the release job, which already has `contents: write`; keep the commit scoped to the evidence directory and make it idempotent like the release creation step.

## Recommendation 5 — Co-maintainer on-ramp

**Story:** ISSUE-305. **Effort:** s. **Depends on:** nothing. Runs continuously and outranks feature work.

**Objective:** A second person can review the three areas that currently require full framework knowledge, without the maintainer hand-holding every review.

**Implementation steps:**

1. Write a contributor on-ramp document (under `docs/` and linked from `CONTRIBUTING.md`) covering the three areas GOVERNANCE.md names: the hook system, the migration registry, and the orchestration layer. For each, list the entry-point files, the invariants that must not break, the test suites that guard them, and a first-review checklist.
2. Link the on-ramp from `CONTRIBUTING.md` and from GitHub issue #7 (the co-maintainer search). Reference the target-state review rules in `GOVERNANCE.md` so a prospective co-maintainer sees the actual ownership split.
3. Label at least five open issues `good-first-issue` where the change is isolated and does not require the full framework, so there is an entry path below the co-maintainer bar.
4. Keep the document current: add a line to the release checklist so the on-ramp is reviewed when the hook, migration, or orchestration surfaces change.

**Acceptance criteria:** see ISSUE-305. **Risks:** low. The main failure mode is writing the document and not linking it where contributors actually look, which the acceptance criteria cover.

## Verification for the epic as a whole

The epic is complete when all five completion criteria in EP-006 are met and each has evidence recorded on its story: a CI run URL for the behavioral and release-evidence work, a passing test run for the bootstrap hardening, before/after measurements for the hook work, and a published on-ramp link for the co-maintainer work. No criterion may be marked done on the strength of code reading alone, consistent with EP-005's standard that claims require observation.