#!/usr/bin/env bash
# Shared hook context loader. One python3 call per hook.
# Requires INPUT and HOOK_IO set by the caller.

sc_load_context() {
  SC_PROJECT_DIR=""
  SC_TOOL_NAME=""
  SC_FILE_PATH=""
  SC_REL_PATH=""
  SC_STATE_DIR=""
  SC_YAML=""
  PHASE_FILE=""
  PHASE=""
  TDD_PHASE=""
  SC_GUARDIAN_ENABLED=0
  SC_YAML_AVAILABLE=1
  SC_IS_SOURCE_FILE=0
  SC_IS_GIT_COMMIT=0
  SC_PREFLIGHT_EXEMPT=0
  SC_JOHN_WICK_LOCKED=0
  SC_RELEASED_FILES=""
  local key value
  while IFS='=' read -r key value; do
    case "$key" in
      project_dir) SC_PROJECT_DIR="$value" ;;
      tool_name) SC_TOOL_NAME="$value" ;;
      file_path) SC_FILE_PATH="$value" ;;
      rel_path) SC_REL_PATH="$value" ;;
      state_dir) SC_STATE_DIR="$value" ;;
      sc_yaml) SC_YAML="$value" ;;
      phase_file) PHASE_FILE="$value" ;;
      phase) PHASE="$value" ;;
      tdd_phase) TDD_PHASE="$value" ;;
      guardian_enabled) SC_GUARDIAN_ENABLED="$value" ;;
      yaml_available) SC_YAML_AVAILABLE="$value" ;;
      is_source_file) SC_IS_SOURCE_FILE="$value" ;;
      is_git_commit) SC_IS_GIT_COMMIT="$value" ;;
      preflight_exempt) SC_PREFLIGHT_EXEMPT="$value" ;;
      john_wick_locked) SC_JOHN_WICK_LOCKED="$value" ;;
      released) SC_RELEASED_FILES="${SC_RELEASED_FILES}${value}"$'\n' ;;
    esac
  done < <(printf '%s' "$INPUT" | python3 "$HOOK_IO" hook-context)
}