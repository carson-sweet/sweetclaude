#!/bin/bash
# SPDX-License-Identifier: AGPL-3.0-or-later
# SweetClaude Test Guardian Hook
# PreToolUse — blocks Write, Edit, NotebookEdit and Bash writes to test files during implementation phase.

HOOK_IO="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)/lib/hook_io.py"
INPUT=$(cat)
source "$(dirname "$HOOK_IO")/context.sh"
sc_load_context

FILE="$SC_FILE_PATH"
TOOL="$SC_TOOL_NAME"

# Only check operations that can write a file
if [[ "$TOOL" != "Write" && "$TOOL" != "Edit" && "$TOOL" != "NotebookEdit" && "$TOOL" != "Bash" ]]; then
  exit 0
fi

# Neither state file — SweetClaude isn't active, allow
if [ -z "$SC_YAML" ] && [ -z "$PHASE_FILE" ]; then
  exit 0
fi

PROJECT_DIR="$SC_PROJECT_DIR"

# Check john-wick mode locked files
JW_STATE="$PROJECT_DIR/.sweetclaude/state/john-wick.yaml"
if [ -f "$JW_STATE" ]; then
  IS_JW_LOCKED="$SC_JOHN_WICK_LOCKED"
  # The context could not read the lock file — fall back to grep
  if [ "$IS_JW_LOCKED" = "unknown" ]; then
    IS_JW_LOCKED=""
    REAL_PROJECT_DIR=$(realpath "$PROJECT_DIR" 2>/dev/null || echo "$PROJECT_DIR")
    REAL_FILE=$(realpath "$FILE" 2>/dev/null || echo "$FILE")
    REL_FILE="${REAL_FILE#$REAL_PROJECT_DIR/}"
    if [ "$REL_FILE" != "$REAL_FILE" ] && grep -qF -- "- $REL_FILE" "$JW_STATE" 2>/dev/null; then
      IS_JW_LOCKED=1
    fi
  fi
  if [ -n "$FILE" ] && [ "$IS_JW_LOCKED" = "1" ]; then
    python3 "$HOOK_IO" deny "This file is locked by John Wick mode (locked at pipeline step IP5). Test files are immutable for the remainder of the pipeline. To unlock: inspect .sweetclaude/state/john-wick.yaml locked_test_files and get explicit user approval."
    exit 0
  fi
fi

# Project-relative test files this call would write. Whether a file is a test is
# a property of where it sits in the project, not where the project sits on disk
# (ISSUE-282).
TEST_TARGETS=$(printf '%s' "$INPUT" | python3 "$HOOK_IO" test-targets)
if [ -z "$TEST_TARGETS" ]; then
  exit 0
fi

# Phase and tdd_phase came from sweetclaude.yaml, canonical, with the
# phase.yaml mirror as fallback. A state read failure is a denial, not a pass.
if [ "$SC_YAML_AVAILABLE" != "1" ]; then
  python3 "$HOOK_IO" deny "Test files are protected during implementation, but the protection cannot read SweetClaude state because PyYAML is not installed for python3. Install it with: python3 -m pip install pyyaml"
  exit 0
fi

# Only block during implementation phase when tdd_phase is "implementing"
if [[ "$PHASE" != "implement" && "$PHASE" != "IMPLEMENT" ]] || [[ "$TDD_PHASE" != "implementing" ]]; then
  exit 0
fi

BLOCKED_TARGETS=""
while IFS= read -r target; do
  [ -z "$target" ] && continue
  if [ -n "$SC_RELEASED_FILES" ] && printf '%s\n' "$SC_RELEASED_FILES" | grep -qFx -- "$target"; then
    continue
  fi
  BLOCKED_TARGETS="${BLOCKED_TARGETS}${target}"$'\n'
done <<< "$TEST_TARGETS"

if [ -n "$BLOCKED_TARGETS" ]; then
  FIRST_TARGET="${BLOCKED_TARGETS%%$'\n'*}"
  RECORD_SCRIPT="$(dirname "$0")/../scripts/record-event.sh"
  [ -x "$RECORD_SCRIPT" ] && bash "$RECORD_SCRIPT" tdd_guardian_block "file=$FIRST_TARGET" "tool=$TOOL"
  python3 "$HOOK_IO" deny "Test files are immutable during implementation. Fix your code, not the tests. If the test is genuinely wrong, ask the user for explicit approval to modify it."
  exit 0
fi

exit 0