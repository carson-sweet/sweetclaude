#!/usr/bin/env python3
# SPDX-License-Identifier: AGPL-3.0-or-later
# SweetClaude hook I/O helper. Reads the Claude Code hook payload from stdin and
# emits the outputs documented in docs/design/hook-protocol.md.
#
# CLI (stdin carries the payload JSON for field and project-dir):
#   hook_io.py field tool_input.file_path [default]
#   hook_io.py project-dir
#   hook_io.py deny REASON
#   hook_io.py context EVENT TEXT
#   hook_io.py block REASON
#   hook_io.py rel-path FILE            (project dir from stdin payload)
#   hook_io.py flag-root PROJECT_DIR
#   hook_io.py run-tests PROJECT_DIR COMMAND TIMEOUT_SECONDS
#   hook_io.py wip-limit                (PreToolUse payload on stdin; denies a fourth activation)
#   hook_io.py test-targets             (PreToolUse payload on stdin; prints test files being written)
#   hook_io.py tdd-state SC_YAML PHASE_YAML   (prints phase, tdd_phase, released files; exit 3 without PyYAML)
#   hook_io.py detect-test-command PROJECT_DIR
#   hook_io.py configured-test-command CONFIG_YAML   (prints testing.test_command)
#   hook_io.py is-source-file FILE      (payload on stdin; exit 0 for a project source file that tests cover)
#   hook_io.py preflight-exempt         (PreToolUse payload on stdin; exit 0 for the remedy of the preflight denial)
#   hook_io.py tdd-commit-gate          (PreToolUse payload on stdin; emits deny when R-251's commit gate applies)

from __future__ import annotations

import importlib.util
import json
import os
import pathlib
import re
import shlex
import signal
import subprocess
import sys

OUTPUT_TAIL_BYTES = 32 * 1024
NO_TESTS_COLLECTED_EXIT = 5


def read_input(stream=None) -> dict:
    stream = stream or sys.stdin
    try:
        data = json.loads(stream.read())
    except (ValueError, OSError):
        return {}
    return data if isinstance(data, dict) else {}


def get_field(data: dict, dotted: str, default: str = "") -> str:
    value = data
    for part in dotted.split("."):
        if not isinstance(value, dict) or part not in value:
            return default
        value = value[part]
    if value is None:
        return default
    if isinstance(value, bool):
        return "true" if value else "false"
    if isinstance(value, (dict, list)):
        return json.dumps(value)
    return str(value)


def project_dir(data: dict) -> str:
    return os.environ.get("CLAUDE_PROJECT_DIR") or str(data.get("cwd") or "") or os.getcwd()


def relative_path(file: str, project: str) -> str:
    real_project = os.path.realpath(project)
    directory, base = os.path.split(file)
    real_file = os.path.join(os.path.realpath(directory or "."), base)
    prefix = real_project.rstrip("/") + "/"
    return real_file[len(prefix):] if real_file.startswith(prefix) else file


def flag_root(project: str) -> str:
    try:
        result = subprocess.run(["git", "-C", project, "rev-parse", "--show-toplevel"],
                                capture_output=True, text=True, timeout=30)
        top = result.stdout.strip()
        if result.returncode == 0 and top:
            return top
    except (OSError, subprocess.SubprocessError):
        pass
    return project.rstrip("/") or "/"


GIT_OPTIONS_WITH_VALUE = {"-c", "-C", "--git-dir", "--work-tree", "--namespace", "--exec-path", "--super-prefix", "--config-env"}
COMMAND_SEPARATORS = {"&&", "||", ";", "|", "&", "\n"}


def is_git_commit(command: str) -> bool:
    lexer = shlex.shlex(command, posix=True, punctuation_chars=True)
    lexer.whitespace = " \t\r"
    lexer.whitespace_split = True
    try:
        tokens = list(lexer)
    except ValueError:
        return False
    at_start = True
    index = 0
    while index < len(tokens):
        token = tokens[index]
        index += 1
        if token in COMMAND_SEPARATORS or token == "\n":
            at_start = True
            continue
        if not at_start:
            continue
        at_start = False
        if token != "git":
            continue
        while index < len(tokens) and tokens[index] not in COMMAND_SEPARATORS:
            option = tokens[index]
            if option in GIT_OPTIONS_WITH_VALUE:
                index += 2
            elif option.startswith("-"):
                index += 1
            else:
                break
        if index < len(tokens) and tokens[index] == "commit":
            return True
    return False


def run_tests(project: str, command: str, timeout_seconds: int) -> dict | None:
    proc = subprocess.Popen(["bash", "-c", command], cwd=project, stdout=subprocess.PIPE,
                            stderr=subprocess.STDOUT, start_new_session=True)
    try:
        out, _ = proc.communicate(timeout=timeout_seconds)
    except subprocess.TimeoutExpired:
        try:
            os.killpg(proc.pid, signal.SIGKILL)
        except OSError:
            pass
        out, _ = proc.communicate()
        tail = out[-OUTPUT_TAIL_BYTES:].decode("utf-8", errors="replace")
        return context_output("PostToolUse",
                              f"Tests timed out after {timeout_seconds}s running: {command}\n{tail}")
    if proc.returncode == 0:
        return None
    tail = out[-OUTPUT_TAIL_BYTES:].decode("utf-8", errors="replace")
    if proc.returncode == NO_TESTS_COLLECTED_EXIT:
        return context_output("PostToolUse", f"No tests collected (exit {proc.returncode}) running: {command}\n{tail}")
    return context_output("PostToolUse", f"Tests failed (exit {proc.returncode}) running: {command}\n{tail}")


HEREDOC_OPERATOR = re.compile(r"(?<!<)<<(?!<)-?\s*(?:'([^']*)'|\"([^\"]*)\"|\\?([A-Za-z0-9_]+))")


def heredoc_delimiters(line: str, quote: str) -> tuple[list[str], str]:
    delimiters: list[str] = []
    index = 0
    while index < len(line):
        char = line[index]
        if quote == "'":
            if char == "'":
                quote = ""
        elif quote == '"':
            if char == "\\":
                index += 1
            elif char == '"':
                quote = ""
        elif char == "\\":
            index += 1
        elif char in "'\"":
            quote = char
        elif line.startswith("<<", index):
            match = HEREDOC_OPERATOR.match(line, index)
            if match:
                delimiters.append(match.group(1) or match.group(2) or match.group(3))
                index = match.end()
                continue
            index += 2 if not line.startswith("<<<", index) else 3
            continue
        index += 1
    return delimiters, quote


def strip_heredoc_bodies(command: str) -> str:
    kept = []
    pending: list[str] = []
    quote = ""
    for line in command.split("\n"):
        if pending:
            if line.strip() == pending[0]:
                pending.pop(0)
            continue
        kept.append(line)
        found, quote = heredoc_delimiters(line, quote)
        pending.extend(found)
    return " ; ".join(kept)


def tokenize_shell(command: str) -> list[str]:
    lexer = shlex.shlex(strip_heredoc_bodies(command), posix=True, punctuation_chars=True)
    lexer.whitespace_split = True
    try:
        return list(lexer)
    except ValueError:
        return [token.strip("'\"") for token in re.findall(r"""&>>|&>|>>|>\||>|[;&|()]+|[^\s;&|()<>]+""", command)]


TEST_DIRECTORIES = {"test", "tests", "__tests__", "spec", "specs"}
DOCUMENTATION_SUFFIXES = (".md", ".rst", ".adoc")


def is_test_path(relative: str) -> bool:
    if relative.endswith(".feature"):
        return True
    if relative.endswith(DOCUMENTATION_SUFFIXES):
        return False
    segments = relative.split("/")
    name = segments[-1]
    return (any(segment in TEST_DIRECTORIES for segment in segments[:-1])
            or name.startswith("test_")
            or any(marker in name for marker in (".test.", ".spec.", "_test.", "_spec.")))


REDIRECT_OPERATORS = {">", ">>", "&>", "&>>", ">|"}
SEGMENT_SEPARATORS = {"&&", "||", ";", "|", "&", "(", ")", "|&", ";;"}
SHELL_INTERPRETERS = {"bash", "sh", "zsh", "dash"}
MAX_SHELL_NESTING = 2


def command_segments(tokens: list[str]) -> list[list[str]]:
    segments: list[list[str]] = [[]]
    for token in tokens:
        if token in SEGMENT_SEPARATORS:
            segments.append([])
        else:
            segments[-1].append(token)
    return [segment for segment in segments if segment]


def redirect_targets(segment: list[str]) -> tuple[list[str], list[str]]:
    words: list[str] = []
    targets: list[str] = []
    skip_next = False
    for index, token in enumerate(segment):
        if skip_next:
            skip_next = False
            continue
        if token in REDIRECT_OPERATORS:
            if index + 1 < len(segment):
                targets.append(segment[index + 1])
            skip_next = True
        elif token in {"<", "<<", "<<<", ">&", "<&"}:
            skip_next = True
        else:
            words.append(token)
    return words, targets


def sed_in_place_targets(args: list[str]) -> list[str]:
    in_place = False
    has_script_option = False
    positional: list[str] = []
    index = 0
    while index < len(args):
        arg = args[index]
        index += 1
        if arg.startswith("--"):
            if arg.startswith("--in-place"):
                in_place = True
            elif arg in {"--expression", "--file"}:
                has_script_option = True
                index += 1
            elif arg.startswith(("--expression=", "--file=")):
                has_script_option = True
        elif arg in {"-e", "-f"}:
            has_script_option = True
            index += 1
        elif arg.startswith("-") and len(arg) > 1:
            in_place = in_place or "i" in arg[1:]
        elif arg:
            positional.append(arg)
    if not in_place:
        return []
    return positional if has_script_option else positional[1:]


def copy_destinations(args: list[str], base: str) -> list[str]:
    operands: list[str] = []
    target_directory = ""
    index = 0
    while index < len(args):
        arg = args[index]
        index += 1
        if arg in {"-t", "--target-directory"} and index < len(args):
            target_directory = args[index]
            index += 1
        elif arg.startswith("--target-directory="):
            target_directory = arg.split("=", 1)[1]
        elif arg.startswith("-") and len(arg) > 1:
            continue
        else:
            operands.append(arg)
    if target_directory:
        return [os.path.join(target_directory, os.path.basename(source)) for source in operands]
    if len(operands) < 2:
        return []
    destination = operands[-1]
    absolute = destination if os.path.isabs(destination) else os.path.join(base, destination)
    if destination.endswith("/") or os.path.isdir(absolute):
        return [os.path.join(destination, os.path.basename(source)) for source in operands[:-1]]
    return [destination]


def operand_paths(args: list[str]) -> list[str]:
    operands: list[str] = []
    options_ended = False
    index = 0
    while index < len(args):
        arg = args[index]
        index += 1
        if not options_ended and arg == "--":
            options_ended = True
        elif not options_ended and arg in {"-t", "--target-directory"}:
            index += 1
        elif not options_ended and arg.startswith("-") and len(arg) > 1:
            continue
        else:
            operands.append(arg)
    return operands


def git_path_writes(args: list[str]) -> list[str]:
    index = 0
    while index < len(args) and args[index].startswith("-"):
        index += 2 if args[index] in GIT_OPTIONS_WITH_VALUE else 1
    if index >= len(args):
        return []
    subcommand, rest = args[index], args[index + 1:]
    if subcommand == "checkout":
        return rest[rest.index("--") + 1:] if "--" in rest else []
    if subcommand in {"restore", "rm"}:
        paths: list[str] = []
        position = 0
        while position < len(rest):
            arg = rest[position]
            position += 1
            if arg in {"-s", "--source"}:
                position += 1
            elif arg != "--" and not arg.startswith("-"):
                paths.append(arg)
        return paths
    return []


def written_paths(command: str, base: str, nesting: int = 0) -> list[str]:
    paths: list[str] = []
    for segment in command_segments(tokenize_shell(command)):
        words, targets = redirect_targets(segment)
        paths.extend(targets)
        while words and re.match(r"^[A-Za-z_][A-Za-z0-9_]*=", words[0]):
            words = words[1:]
        if not words:
            continue
        name = os.path.basename(words[0])
        args = words[1:]
        if name == "tee":
            paths.extend(arg for arg in args if not arg.startswith("-"))
        elif name == "sed":
            paths.extend(sed_in_place_targets(args))
        elif name in {"cp", "mv", "install"}:
            paths.extend(copy_destinations(args, base))
            if name == "mv":
                paths.extend(operand_paths(args))
        elif name in {"rm", "unlink", "rmdir"}:
            paths.extend(operand_paths(args))
        elif name == "git":
            paths.extend(git_path_writes(args))
        elif name in SHELL_INTERPRETERS and nesting < MAX_SHELL_NESTING and "-c" in args:
            position = args.index("-c")
            if position + 1 < len(args):
                paths.extend(written_paths(args[position + 1], base, nesting + 1))
    return [path for path in paths if path and path != "/dev/null" and not path.startswith("&")]


def test_targets(data: dict) -> list[str]:
    project = project_dir(data)
    tool = str(data.get("tool_name") or "")
    tool_input = data.get("tool_input") if isinstance(data.get("tool_input"), dict) else {}
    if tool in {"Write", "Edit", "NotebookEdit"}:
        target = str(tool_input.get("file_path") or tool_input.get("notebook_path") or "")
        if not target:
            return []
        relative = relative_path(target, project)
        return [relative] if is_test_path(relative) else []
    if tool != "Bash":
        return []
    base = str(data.get("cwd") or project)
    found: list[str] = []
    for path in written_paths(str(tool_input.get("command") or ""), base):
        if "$" in path or path.startswith("~"):
            relative = path
        else:
            absolute = path if os.path.isabs(path) else os.path.join(base, path)
            relative = relative_path(os.path.normpath(absolute), project)
            if os.path.isabs(relative):
                continue
        names_test_directory = os.path.isdir(os.path.join(project, relative)) and is_test_path(relative.rstrip("/") + "/x")
        if (is_test_path(relative) or names_test_directory) and relative not in found:
            found.append(relative)
    return found


def tdd_state(sc_yaml: str, phase_yaml: str) -> tuple[str, str, list[str]]:
    import yaml

    def load(path: str) -> dict:
        try:
            with open(path, encoding="utf-8") as handle:
                data = yaml.safe_load(handle) or {}
            return data if isinstance(data, dict) else {}
        except (OSError, yaml.YAMLError):
            return {}

    canonical = load(sc_yaml) if sc_yaml else {}
    mirror = load(phase_yaml) if phase_yaml else {}
    active = (canonical.get("work") or {}).get("active") or {}
    phase = active.get("phase") or mirror.get("phase") or ""
    tdd = active.get("tdd_phase") or mirror.get("tdd_phase") or ""
    released = [str(item) for item in (active.get("tdd_released_files") or [])]
    return str(phase), str(tdd), released


def hook_context(data: dict) -> dict:
    """Everything a hook needs about the project and this tool call, in one call.

    Replaces the per-hook sequence of field, project-dir, state-file and
    tdd-state lookups. State resolution keeps the legacy fallback the older
    hooks use, and a missing PyYAML falls back to the phase.yaml grep the
    prewrite guardian has always used.
    """
    project = project_dir(data)
    tool = str(data.get("tool_name") or "")
    tool_input = data.get("tool_input") if isinstance(data.get("tool_input"), dict) else {}
    target = str(tool_input.get("file_path") or tool_input.get("notebook_path") or "")
    rel = relative_path(target, project) if target else ""

    state_dir = ""
    for candidate in (os.path.join(project, ".sweetclaude", "state"), f"{project}-sweetclaude/state"):
        if os.path.isdir(candidate):
            state_dir = candidate
            break
    sc_yaml = os.path.join(state_dir, "sweetclaude.yaml") if state_dir else ""
    phase_file = os.path.join(state_dir, "phase.yaml") if state_dir else ""
    if sc_yaml and not os.path.isfile(sc_yaml):
        sc_yaml = ""
    if phase_file and not os.path.isfile(phase_file):
        phase_file = ""

    phase = ""
    tdd = ""
    released: list[str] = []
    yaml_available = True
    try:
        phase, tdd, released = tdd_state(sc_yaml, phase_file)
    except ImportError:
        yaml_available = False
        if phase_file:
            try:
                with open(phase_file, encoding="utf-8", errors="replace") as handle:
                    for line in handle:
                        match = re.match(r"^phase:\s*(\S+)", line)
                        if match:
                            phase = match.group(1).strip("'\"").lower()
                            break
            except OSError:
                pass

    jw_locked: bool | None = False
    jw_path = os.path.join(project, ".sweetclaude", "state", "john-wick.yaml")
    if os.path.isfile(jw_path):
        jw_locked = None
        try:
            import yaml
            with open(jw_path, encoding="utf-8") as handle:
                jw_state = yaml.safe_load(handle) or {}
            locked = jw_state.get("locked_test_files") or []
            target_real = os.path.realpath(os.path.abspath(target)) if target else ""
            resolved = [
                os.path.realpath(path if os.path.isabs(path) else os.path.join(project, path))
                for path in locked
            ]
            jw_locked = bool(target_real) and target_real in resolved
        except Exception:
            jw_locked = None

    return {
        "project_dir": project,
        "tool_name": tool,
        "file_path": target,
        "rel_path": rel,
        "state_dir": state_dir,
        "sc_yaml": sc_yaml,
        "phase_file": phase_file,
        "phase": phase,
        "tdd_phase": tdd,
        "released_files": released,
        "guardian_enabled": bool(state_dir) and os.path.isfile(os.path.join(state_dir, "guardian-enabled")),
        "yaml_available": yaml_available,
        "is_source_file": bool(rel) and is_source_file(rel),
        "is_git_commit": is_git_commit(str(tool_input.get("command") or "")),
        "preflight_exempt": preflight_exempt(data),
        "john_wick_locked": jw_locked,
    }


def test_command(project: str, config_path: str) -> str:
    if config_path and os.path.isfile(config_path):
        configured = configured_test_command(config_path)
        if configured:
            return configured
    return detect_test_command(project)


PYTEST_SECTIONS = {
    "pyproject.toml": re.compile(r"^\s*\[tool\.pytest(\.|\])", re.MULTILINE),
    "setup.cfg": re.compile(r"^\s*\[(tool:)?pytest\]", re.MULTILINE),
    "tox.ini": re.compile(r"^\s*\[pytest\]", re.MULTILINE),
}


def detect_test_command(project: str) -> str:
    def read(name: str) -> str:
        try:
            with open(os.path.join(project, name), encoding="utf-8", errors="replace") as handle:
                return handle.read()
        except OSError:
            return ""

    if any(os.path.isfile(os.path.join(project, name)) for name in ("pytest.ini", "conftest.py")) \
            or any(section.search(read(name)) for name, section in PYTEST_SECTIONS.items()):
        return "python3 -m pytest -q"
    try:
        scripts = (json.loads(read("package.json")) or {}).get("scripts") or {}
    except ValueError:
        scripts = {}
    script = scripts.get("test") if isinstance(scripts, dict) else None
    if isinstance(script, str) and script.strip() and "no test specified" not in script:
        return "npm test --silent"
    return ""


def configured_test_command(config_path: str) -> str:
    try:
        with open(config_path, encoding="utf-8") as handle:
            text = handle.read()
    except OSError:
        return ""
    try:
        import yaml
        data = yaml.safe_load(text)
    except ImportError:
        match = re.search(r"^  test_command:[ \t]*(.*?)[ \t]*$", text, re.MULTILINE)
        value = match.group(1) if match else ""
        return value[1:-1] if len(value) > 1 and value[0] == value[-1] and value[0] in "'\"" else value
    except yaml.YAMLError:
        return ""
    sections = [value for value in data.values() if isinstance(value, dict)] if isinstance(data, dict) else []
    for section in sections:
        command = section.get("test_command")
        if isinstance(command, str):
            return command.strip()
    return ""


NON_SOURCE_DIRECTORIES = {"docs", ".sweetclaude", "config", ".github"}
NON_SOURCE_SUFFIXES = (".md", ".rst", ".adoc", ".txt", ".yaml", ".yml")


def is_source_file(relative: str) -> bool:
    if not relative or os.path.isabs(relative) or relative.split("/")[0] in NON_SOURCE_DIRECTORIES | {".."}:
        return False
    return not relative.endswith(NON_SOURCE_SUFFIXES) and not is_test_path(relative)


PREFLIGHT_REMEDY_COMMANDS = {"mkdir", "touch"}
SHELL_METACHARACTERS = set("$`;&|<>()\n*?[]{}~")


def within_sweetclaude_state(path: str, project: str, base: str) -> bool:
    absolute = path if os.path.isabs(path) else os.path.join(base, path)
    target = os.path.realpath(absolute)
    root = os.path.realpath(project)
    return (target == os.path.join(root, ".sweetclaude-skip")
            or target == os.path.join(root, ".sweetclaude")
            or target.startswith(os.path.join(root, ".sweetclaude") + os.sep))


def preflight_exempt(data: dict) -> bool:
    tool = str(data.get("tool_name") or "")
    tool_input = data.get("tool_input") if isinstance(data.get("tool_input"), dict) else {}
    project = project_dir(data)
    base = str(data.get("cwd") or project)
    if tool == "Skill":
        return str(tool_input.get("skill") or "").startswith("sweetclaude:")
    if tool in {"Write", "Edit", "NotebookEdit"}:
        target = str(tool_input.get("file_path") or tool_input.get("notebook_path") or "")
        return bool(target) and within_sweetclaude_state(target, project, base)
    if tool != "Bash":
        return False
    try:
        tokens = shlex.split(str(tool_input.get("command") or ""))
    except ValueError:
        return False
    if len(tokens) < 2 or tokens[0] not in PREFLIGHT_REMEDY_COMMANDS:
        return False
    operands = [token for token in tokens[1:] if not token.startswith("-")]
    if not operands or any(SHELL_METACHARACTERS & set(token) for token in tokens):
        return False
    return all(within_sweetclaude_state(operand, project, base) for operand in operands)


ISSUE_FILE = re.compile(r"^(ISSUE-\d+)-.*\.md$", re.IGNORECASE)
FRONTMATTER_STATUS = re.compile(r"^status:\s*[\"']?([\w-]+)", re.MULTILINE | re.IGNORECASE)
FRONTMATTER_BLOCK = re.compile(r"^---\r?\n(.*?)\r?\n---[ \t]*(?:\r?\n|$)", re.DOTALL)
ACTIVE_STATUSES = {"active", "in_progress"}
BOLD_STATUS = re.compile(r"^\*\*Status:\*\*\s*([\w-]+)", re.MULTILINE | re.IGNORECASE)


def issue_status(content: str) -> str:
    frontmatter = FRONTMATTER_BLOCK.match(content)
    match = FRONTMATTER_STATUS.search(frontmatter.group(1)) if frontmatter else BOLD_STATUS.search(content)
    return match.group(1).lower() if match else ""


def load_artifact_impl():
    path = os.path.join(os.path.dirname(os.path.abspath(__file__)), os.pardir, "sc-artifact-impl.py")
    spec = importlib.util.spec_from_file_location("sc_artifact_impl", path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def active_issue_ids(impl, product_base) -> set[str]:
    active: set[str] = set()
    for path in impl._artifact_files(product_base, "issue", "ISSUE"):
        match = ISSUE_FILE.match(path.name)
        try:
            content = path.read_text(encoding="utf-8")
        except OSError:
            continue
        if match and issue_status(content) in ACTIVE_STATUSES:
            active.add(match.group(1).upper())
    return active


def bash_activated_issue(command: str) -> str | None:
    tokens = tokenize_shell(command)
    for index, token in enumerate(tokens):
        name = os.path.basename(token)
        if name == "sc_artifact_write" and index + 2 < len(tokens):
            issue_id, payload_json = tokens[index + 1], tokens[index + 2]
        elif name == "sc-artifact-impl.py" and index + 6 < len(tokens) and tokens[index + 1] == "write":
            issue_id, payload_json = tokens[index + 5], tokens[index + 6]
        elif name == "sc_artifact_create" and index + 2 < len(tokens):
            issue_id, payload_json = "", tokens[index + 2]
        elif name == "sc-artifact-impl.py" and index + 6 < len(tokens) and tokens[index + 1] == "create":
            issue_id, payload_json = "", tokens[index + 6]
        else:
            continue
        try:
            fields = json.loads(payload_json)
        except ValueError:
            continue
        if isinstance(fields, dict) and str(fields.get("status", "")).lower() in ACTIVE_STATUSES:
            return issue_id.upper()
    return None


def edited_content(path: str, tool_input: dict) -> str:
    try:
        with open(path, encoding="utf-8") as handle:
            current = handle.read()
    except OSError:
        return str(tool_input.get("new_string") or "")
    old, new = str(tool_input.get("old_string") or ""), str(tool_input.get("new_string") or "")
    return current.replace(old, new) if tool_input.get("replace_all") else current.replace(old, new, 1)


def wip_limit_denial(data: dict) -> str | None:
    project = project_dir(data)
    gates_path = os.path.join(project, ".sweetclaude", "state", "effective-gates.yaml")
    if not os.path.isfile(gates_path):
        return None
    try:
        import yaml
        with open(gates_path, encoding="utf-8") as handle:
            gates = yaml.safe_load(handle) or {}
        if gates.get("mode", "flow") != "kanban":
            return None
        limit = int(gates.get("wip_limit", 3))
        impl = load_artifact_impl()
    except Exception:
        return None
    tool = str(data.get("tool_name") or "")
    tool_input = data.get("tool_input") if isinstance(data.get("tool_input"), dict) else {}
    product_base = impl.resolve_product_base(pathlib.Path(project))
    issue_id: str | None = None
    if tool == "Bash":
        issue_id = bash_activated_issue(str(tool_input.get("command") or ""))
    elif tool in {"Write", "Edit"}:
        path = str(tool_input.get("file_path") or "")
        match = ISSUE_FILE.match(os.path.basename(path))
        within_issues = any(os.path.realpath(path).startswith(str(directory.resolve()) + os.sep)
                            for directory in impl._search_dirs(product_base, "issue"))
        if match and within_issues:
            content = str(tool_input.get("content") or "") if tool == "Write" else edited_content(path, tool_input)
            if issue_status(content) in ACTIVE_STATUSES:
                issue_id = match.group(1).upper()
    if issue_id is None:
        return None
    active = active_issue_ids(impl, product_base)
    if issue_id in active or len(active) < limit:
        return None
    return (f"WIP limit reached ({len(active)}/{limit} items active). "
            "Complete or move an item before starting new work.")


TDD_CYCLE_PHASES = frozenset({"writing_tests", "implementing", "refactoring"})
STORY_BRANCH = re.compile(r"^(?:issue-\d+|story)/", re.IGNORECASE)
RED_COMMIT_SUBJECT = re.compile(r"^\s*test: RED\b")
COMMIT_VALUE_LONGS = {"--message", "--file", "--template", "--fixup", "--squash", "--author",
                      "--date", "--cleanup", "--untracked-files", "--gpg-sign", "--trailer"}
COMMIT_VALUE_SHORTS = set("mFtcCuS")
ADD_VALUE_LONGS = {"--pathspec-from-file"}
ADD_INTERACTIVE_LONGS = {"--patch", "--interactive", "--edit"}
ADD_INTERACTIVE_SHORTS = set("pie")


def git_lines(project: str, *args: str) -> list[str] | None:
    try:
        result = subprocess.run(["git", "-C", project, *args], capture_output=True, text=True, timeout=20)
    except (OSError, subprocess.SubprocessError):
        return None
    if result.returncode != 0:
        return None
    return [line for line in result.stdout.splitlines() if line]


def git_option_args(args: list[str]) -> tuple[str, list[str]]:
    index = 0
    while index < len(args) and args[index] != "--" and args[index].startswith("-"):
        index += 2 if args[index] in GIT_OPTIONS_WITH_VALUE else 1
    if index >= len(args):
        return "", []
    return args[index], args[index + 1:]


def parse_command_options(args: list[str], value_longs: set[str], value_shorts: set[str]) -> tuple[list[str], list[str]]:
    options: list[str] = []
    operands: list[str] = []
    index = 0
    literal = False
    while index < len(args):
        token = args[index]
        index += 1
        if literal:
            operands.append(token)
        elif token == "--":
            literal = True
        elif token.startswith("--"):
            name = token.split("=", 1)[0]
            options.append(name)
            if name in value_longs and "=" not in token:
                index += 1
        elif token.startswith("-") and len(token) > 1:
            options.append(token)
            if "=" not in token and value_shorts & set(token[1:]):
                index += 1
        else:
            operands.append(token)
    return options, operands


def short_flags(options: list[str], letter: str) -> bool:
    return any(not token.startswith("--") and len(token) > 1 and letter in token[1:] and "=" not in token
               for token in options)


def resolve_spec_path(project: str, base: str, path: str) -> list[str]:
    if any(character in path for character in "*?[") or "$" in path or path.startswith("~"):
        return []
    absolute = os.path.normpath(path if os.path.isabs(path) else os.path.join(base, path))
    relative = relative_path(absolute, project)
    if relative == absolute:
        return []
    if os.path.isdir(absolute):
        spec = "" if relative in ("", ".") else relative
        if spec:
            entries = git_lines(project, "ls-files", "--cached", "--others", "--exclude-standard", "--", spec)
        else:
            entries = git_lines(project, "ls-files", "--cached", "--others", "--exclude-standard")
        return entries or []
    if os.path.isfile(absolute):
        return [relative]
    return []


def commit_candidate_paths(data: dict, project: str, command: str) -> list[str]:
    base = str(data.get("cwd") or project)
    rels: list[str] = []
    staged = git_lines(project, "diff", "--cached", "--name-only", "--diff-filter=AM")
    if staged:
        rels.extend(staged)
    for segment in command_segments(tokenize_shell(command)):
        words, _ = redirect_targets(segment)
        while words and re.match(r"^[A-Za-z_][A-Za-z0-9_]*=", words[0]):
            words = words[1:]
        if not words or os.path.basename(words[0]) != "git":
            continue
        subcommand, rest = git_option_args(words[1:])
        if subcommand == "add":
            options, paths = parse_command_options(rest, ADD_VALUE_LONGS, set())
            if (any(name in ADD_INTERACTIVE_LONGS for name in options)
                    or any(not name.startswith("--") and ADD_INTERACTIVE_SHORTS & set(name[1:])
                           for name in options if len(name) > 1)):
                continue
            if "--all" in options or short_flags(options, "A"):
                entries = git_lines(project, "ls-files", "--cached", "--others", "--exclude-standard")
                if entries:
                    rels.extend(entries)
            elif "--update" in options or short_flags(options, "u"):
                entries = git_lines(project, "diff", "--name-only", "--diff-filter=AM")
                if entries:
                    rels.extend(entries)
            for path in paths:
                rels.extend(resolve_spec_path(project, base, path))
        elif subcommand == "commit":
            options, paths = parse_command_options(rest, COMMIT_VALUE_LONGS, COMMIT_VALUE_SHORTS)
            if "--all" in options or short_flags(options, "a"):
                entries = git_lines(project, "diff", "HEAD", "--name-only", "--diff-filter=AM")
                if entries:
                    rels.extend(entries)
            for path in paths:
                rels.extend(resolve_spec_path(project, base, path))
    return list(dict.fromkeys(rels))


def tdd_commit_gate_denial(data: dict) -> str | None:
    if str(data.get("tool_name") or "") != "Bash":
        return None
    tool_input = data.get("tool_input") if isinstance(data.get("tool_input"), dict) else {}
    command = str(tool_input.get("command") or "")
    if not is_git_commit(command):
        return None
    project = project_dir(data)
    state = os.path.join(project, ".sweetclaude", "state")
    sc_yaml = os.path.join(state, "sweetclaude.yaml")
    phase_yaml = os.path.join(state, "phase.yaml")
    legacy = project.rstrip("/") + "-sweetclaude/state"
    if not os.path.isfile(sc_yaml):
        alternative = os.path.join(legacy, "sweetclaude.yaml")
        if os.path.isfile(alternative):
            sc_yaml = alternative
    if not os.path.isfile(phase_yaml):
        alternative = os.path.join(legacy, "phase.yaml")
        if os.path.isfile(alternative):
            phase_yaml = alternative
    if not os.path.isfile(sc_yaml) and not os.path.isfile(phase_yaml):
        return None
    try:
        phase, cycle, _released = tdd_state(sc_yaml, phase_yaml)
    except ImportError:
        return ("The TDD commit gate cannot read the SweetClaude state because PyYAML is not "
                "installed for python3. Install it with: python3 -m pip install pyyaml")
    if phase.lower() != "implement" or cycle not in TDD_CYCLE_PHASES:
        return None
    branch = git_lines(project, "rev-parse", "--abbrev-ref", "HEAD")
    if not branch or not STORY_BRANCH.match(branch[0]):
        return None
    subjects = git_lines(project, "log", "--format=%s")
    if subjects is not None and any(RED_COMMIT_SUBJECT.match(subject) for subject in subjects):
        return None
    sources = sorted({rel for rel in commit_candidate_paths(data, project, command) if is_source_file(rel)})
    if not sources:
        return None
    return ("TDD commit gate: committing implementation before the RED tests. This story branch has no "
            "commit with subject 'test: RED - ...' and the commit would add the source file "
            f"'{sources[0]}'. Write the failing tests and commit them first as "
            "'test: RED - <story> failing tests' (bash \"${CLAUDE_PLUGIN_ROOT}/hooks/git-checkpoint.sh\" does "
            "this), then implement. If this story is a Level 0 hotfix, clear the cycle marker with "
            "'python3 ${CLAUDE_PLUGIN_ROOT}/scripts/tdd_phase.py clear --project-dir <dir>' and commit "
            "test and fix together.")


def deny_output(reason: str) -> dict:
    return {"hookSpecificOutput": {
        "hookEventName": "PreToolUse",
        "permissionDecision": "deny",
        "permissionDecisionReason": reason,
    }}


def allow_output(reason: str = "") -> dict:
    output = {"hookEventName": "PreToolUse", "permissionDecision": "allow"}
    if reason:
        output["permissionDecisionReason"] = reason
    return {"hookSpecificOutput": output}


def context_output(event: str, text: str) -> dict:
    return {"hookSpecificOutput": {"hookEventName": event, "additionalContext": text}}


def block_output(reason: str) -> dict:
    return {"decision": "block", "reason": reason}


def emit(output: dict) -> None:
    sys.stdout.write(json.dumps(output) + "\n")


def main(argv: list[str]) -> int:
    command = argv[0] if argv else ""
    if command == "field" and len(argv) >= 2:
        sys.stdout.write(get_field(read_input(), argv[1], argv[2] if len(argv) > 2 else ""))
        return 0
    if command == "project-dir":
        sys.stdout.write(project_dir(read_input()))
        return 0
    if command == "deny" and len(argv) == 2:
        emit(deny_output(argv[1]))
        return 0
    if command == "allow":
        emit(allow_output(argv[1] if len(argv) > 1 else ""))
        return 0
    if command == "context" and len(argv) == 3:
        emit(context_output(argv[1], argv[2]))
        return 0
    if command == "block" and len(argv) == 2:
        emit(block_output(argv[1]))
        return 0
    if command == "rel-path" and len(argv) == 2:
        sys.stdout.write(relative_path(argv[1], project_dir(read_input())))
        return 0
    if command == "hook-context":
        ctx = hook_context(read_input())
        for key in ("project_dir", "tool_name", "file_path", "rel_path", "state_dir",
                    "sc_yaml", "phase_file", "phase", "tdd_phase"):
            sys.stdout.write(f"{key}={ctx[key]}\n")
        for key in ("guardian_enabled", "yaml_available", "is_source_file",
                    "is_git_commit", "preflight_exempt"):
            sys.stdout.write(f"{key}={1 if ctx[key] else 0}\n")
        jw = ctx["john_wick_locked"]
        sys.stdout.write(f"john_wick_locked={'unknown' if jw is None else (1 if jw else 0)}\n")
        for item in ctx["released_files"]:
            sys.stdout.write(f"released={item}\n")
        return 0
    if command == "test-command" and len(argv) == 3:
        sys.stdout.write(test_command(argv[1], argv[2]))
        return 0
    if command == "is-git-commit":
        return 0 if is_git_commit(get_field(read_input(), "tool_input.command")) else 1
    if command == "flag-root" and len(argv) == 2:
        sys.stdout.write(flag_root(argv[1]))
        return 0
    if command == "run-tests" and len(argv) == 4:
        output = run_tests(argv[1], argv[2], int(argv[3]))
        if output:
            emit(output)
        return 0
    if command == "wip-limit":
        reason = wip_limit_denial(read_input())
        if reason:
            emit(deny_output(reason))
        return 0
    if command == "test-targets":
        sys.stdout.write("\n".join(test_targets(read_input())))
        return 0
    if command == "tdd-state" and len(argv) == 3:
        try:
            phase, tdd, released = tdd_state(argv[1], argv[2])
        except ImportError:
            return 3
        sys.stdout.write("\n".join([phase, tdd, *released]))
        return 0
    if command == "detect-test-command" and len(argv) == 2:
        sys.stdout.write(detect_test_command(argv[1]))
        return 0
    if command == "configured-test-command" and len(argv) == 2:
        sys.stdout.write(configured_test_command(argv[1]))
        return 0
    if command == "is-source-file" and len(argv) == 2:
        return 0 if is_source_file(relative_path(argv[1], project_dir(read_input()))) else 1
    if command == "preflight-exempt":
        return 0 if preflight_exempt(read_input()) else 1
    if command == "tdd-commit-gate":
        reason = tdd_commit_gate_denial(read_input())
        if reason:
            emit(deny_output(reason))
        return 0
    sys.stderr.write("usage: hook_io.py field|project-dir|deny|allow|context|block|rel-path|flag-root|run-tests|wip-limit|test-targets|tdd-state|detect-test-command|configured-test-command|test-command|is-source-file|preflight-exempt|tdd-commit-gate|hook-context\n")
    return 2


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
