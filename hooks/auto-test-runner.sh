#!/bin/bash
# SPDX-License-Identifier: AGPL-3.0-or-later
# SweetClaude Auto-Test Runner Hook
# PostToolUse — runs relevant tests after source file edits during implementation.

HOOK_IO="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)/lib/hook_io.py"
INPUT=$(cat)
source "$(dirname "$HOOK_IO")/context.sh"
sc_load_context

# Only trigger on Write and Edit
if [[ "$SC_TOOL_NAME" != "Write" && "$SC_TOOL_NAME" != "Edit" ]]; then
  exit 0
fi

# No state at all — skip
if [ -z "$SC_STATE_DIR" ]; then
  exit 0
fi
if [ -z "$SC_YAML" ] && [ -z "$PHASE_FILE" ]; then
  exit 0
fi

# A state file exists but PyYAML cannot read it — the old tdd-state call
# exited non-zero here and the hook stayed out of the way.
if [ "$SC_YAML_AVAILABLE" != "1" ]; then
  exit 0
fi

# Only run during implementation phase, tdd_phase = implementing
if [[ "$PHASE" != "implement" && "$PHASE" != "IMPLEMENT" ]] || [[ "$TDD_PHASE" != "implementing" ]]; then
  exit 0
fi

# Run only when a project source file changed: not tests, docs, config or files outside the project
if [ "$SC_IS_SOURCE_FILE" != "1" ]; then
  exit 0
fi

# An explicit test command in project config wins; otherwise detect one from the project
PROJECT_CONFIG="$SC_STATE_DIR/project.yaml"
TEST_CMD=$(python3 "$HOOK_IO" test-command "$SC_PROJECT_DIR" "$PROJECT_CONFIG")

if [ -z "$TEST_CMD" ]; then
  exit 0
fi

TIMEOUT_SECONDS=$([ -f "$PROJECT_CONFIG" ] && grep "^  timeout_seconds:" "$PROJECT_CONFIG" 2>/dev/null | sed 's/^  timeout_seconds: *//' | tr -d ' "')
case "$TIMEOUT_SECONDS" in
  ''|*[!0-9]*) TIMEOUT_SECONDS=120 ;;
esac

# Run tests under a bound and report a failing or timed-out run as additionalContext
python3 "$HOOK_IO" run-tests "$SC_PROJECT_DIR" "$TEST_CMD" "$TIMEOUT_SECONDS"

exit 0