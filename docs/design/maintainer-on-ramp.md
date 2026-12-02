# Maintainer On-Ramp

**Version:** 1.0

**Date:** 2026-12-01

**Audience:** A contributor working toward co-maintainer review authority over the three areas `GOVERNANCE.md` reserves for both maintainers: the hook system, the migration registry, and the orchestration layer. Read `CONTRIBUTING.md` first for the ordinary contribution path; this document is the next step.

## How to use this document

Each area below lists its entry-point files, the invariants that must not break, and the test suites that guard them. Work through one area at a time. A first review in an area should be a change small enough to hold in your head, with the area's tests run before and after.

## Hook system

The enforcement layer: shell hooks that allow, deny, or annotate tool calls, plus one Python helper that does the parsing.

Entry points:

- `hooks/hooks.json` — which hook runs on which event and matcher. Start here to see the surface.
- `hooks/lib/hook_io.py` — the stdin protocol, decision output, test-target classification, TDD state, and the `hook-context` command that returns project, state, phase, and tool-call facts in one call.
- `hooks/lib/context.sh` — the one-line loader every refactored hook uses to read `hook-context`.
- `hooks/tdd-prewrite-guardian.sh`, `hooks/test-guardian.sh`, `hooks/auto-test-runner.sh`, `hooks/wip-limit.sh` — the guards most likely to affect a session.
- `docs/design/hook-protocol.md` — the verified stdin/stdout protocol. Read this before changing any hook's I/O.

Invariants:

- Hooks fail open. A missing file, missing PyYAML, or unreadable state allows the call; the only deliberate denial on a state-read failure is `test-guardian.sh` protecting test files, which says so in its message.
- One context call per hook. Do not add new `field`/`project-dir`/`tdd-state` calls; extend `hook-context` instead. `tests/test_hook_context.py` pins the per-call process budget.
- Allow/deny behavior is a contract. The behavior suites must pass unchanged before and after any refactor.
- Test files are immutable during implementation, and source writes require test evidence. Do not weaken either rule to make a test pass.

Guarding tests:

- `tests/test_hook_behavior.py` and `tests/test_hook_behavior_remaining.py` execute hooks against fixture project states.
- `tests/test_hook_protocol_contract_extra.py` and `tests/test_hook_path_spaces.py` pin the protocol and path handling.
- `tests/test_hook_context.py` pins the shared context and the process fan-out budgets.
- `tests/hooks/` holds shell suites for the artifact guardian, mode gates, skill tracker, prewrite guardian, and WIP limit. Run them with `bash tests/hooks/<name>.sh`.

## Migration registry

The declared path from one state schema to the next, and the machinery that snapshots, migrates, and rolls back.

Entry points:

- `config/migration-registry.yaml` — the pre-declared migrations. A wrong entry here causes update failures, which is why `GOVERNANCE.md` reserves it for both maintainers.
- `scripts/migrations/runner.py` — the migration runner.
- `scripts/migrate-to-sweetclaude-yaml.py` and `scripts/migrate-project-artifacts.py` — the taxonomy and artifact migrations.
- `scripts/cache.py` — rebuilds the roadmap cache from the Markdown source of truth; run it after any product-artifact change.

Invariants:

- Migrations are declared before they run. Do not add an inline migration to a skill or to `update`.
- Snapshot before mutating, and keep a rollback path. `scripts/migrations/run_snapshot.py` and `scripts/migrations/run_rollback.py` exist for a reason.
- Markdown files are the source of truth; the SQLite cache is derived. Never hand-edit the cache.
- Recovery routing comes before migration. A project in a bad state goes to `recover`, not `migrate`.

Guarding tests:

- `tests/test-migrate-taxonomy-e2e.py`, `tests/test-migrate-taxonomy-execute.py`, `tests/test-migrate-taxonomy-plan.py`, and the other `tests/test-migrate-taxonomy-*.py` suites.
- `tests/test_cache_taxonomy.py` and the cache suites.
- `tests/test-migrate-taxonomy-verify.py` for post-migration verification; run the whole `tests/` suite before proposing a registry change.

## Orchestration layer

The loop that picks work, runs workflow steps, checks postconditions, and records receipts.

Entry points:

- `scripts/orchestrator.py`, `scripts/orchestrator_loop.py`, `scripts/orchestrator_actions.py`, `scripts/orchestrator_checks.py` — the loop, its actions, and its checks.
- `config/orchestrator-defaults.yaml` — defaults the loop reads.
- `skill-library/build/orchestrator/SKILL.md` — the workflow that drives it.
- `scripts/control_receipts.py` and `scripts/postcondition_verify.py` — the evidence the loop writes and verifies.

Invariants:

- The loop is bounded. Process-control ledgers and stop dispositions exist to prevent runaway caucus/correction cycles; do not bypass them.
- Postconditions are verified, not assumed. A step that cannot produce its evidence has not completed.
- The orchestrator reads canonical state. Do not add a second source of truth for work status.

Guarding tests:

- `tests/test-orchestrator.py`, `tests/test-orchestrator-loop.py`, `tests/test-orchestrator-actions.py`, `tests/test-orchestrator-checks.py`.
- `tests/orchestrator-loop.feature` and `tests/orchestrator-actions.feature` describe the intended behavior.

## First-review checklist

Before approving a change in any of these areas:

- The area's guarding tests ran and passed, before and after the change.
- No invariant above was weakened. If one was, the change needs both maintainers and a written rationale.
- `python3 scripts/docs_claims_check.py` passes, so docs still reference real files.
- The diff contains no secrets, credentials, or API keys. If it does, stop and flag it.
- The change is one concern, with a conventional commit message and a clear statement of what behavior changed.
- For hook changes: the process fan-out budget in `tests/test_hook_context.py` still holds.

## Entry path

Start with a `good-first-issue` label outside these three areas, then take a small change inside one of them. `GOVERNANCE.md` describes the target-state review split; this document is how you get ready for it.