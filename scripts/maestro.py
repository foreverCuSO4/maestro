#!/usr/bin/env python3
"""Coordinate Codex and Qoder sessions without writing state into workspaces."""

from __future__ import annotations

import argparse
import copy
import datetime as dt
import hashlib
import json
import os
from pathlib import Path
import re
import shlex
import subprocess
import sys
from typing import Any


PLUGIN_ROOT = Path(__file__).resolve().parents[1]
DEFAULT_CONFIG = PLUGIN_ROOT / "maestro.default.json"
SESSION_RE = re.compile(r"(?:session[_ -]?id|thread[_ -]?id)[\"']?\s*[:=]\s*[\"']?([0-9a-fA-F-]{8,})")
UUID_RE = re.compile(r"\b[0-9a-fA-F]{8}-[0-9a-fA-F-]{27,}\b")


def deep_merge(base: dict[str, Any], override: dict[str, Any]) -> dict[str, Any]:
    result = copy.deepcopy(base)
    for key, value in override.items():
        if isinstance(value, dict) and isinstance(result.get(key), dict):
            result[key] = deep_merge(result[key], value)
        else:
            result[key] = copy.deepcopy(value)
    return result


def apply_patch(base: dict[str, Any], patch: dict[str, Any]) -> dict[str, Any]:
    """Deep-merge patch into base, deleting keys whose patch value is None."""
    result = copy.deepcopy(base)
    for key, value in patch.items():
        if value is None:
            result.pop(key, None)
        elif isinstance(value, dict) and isinstance(result.get(key), dict):
            result[key] = apply_patch(result[key], value)
        else:
            result[key] = copy.deepcopy(value)
    return result


def user_config_path() -> Path:
    return Path.home() / ".gemini/config/maestro.json"


def workspace_config_path(workspace: Path) -> Path:
    return workspace.resolve() / ".agents/maestro.json"


def validate_config(config: dict[str, Any]) -> list[str]:
    errors: list[str] = []
    harnesses = config.get("harnesses", {})
    models = config.get("models", {})
    routing = config.get("routing", {})

    if not isinstance(harnesses, dict):
        return ["'harnesses' must be an object"]
    if not isinstance(models, dict):
        return ["'models' must be an object"]
    if not isinstance(routing, dict):
        return ["'routing' must be an object"]

    for harness_name, harness in harnesses.items():
        if not isinstance(harness, dict):
            errors.append(f"harness {harness_name!r} must be an object")
            continue
        if not harness.get("exec_template"):
            errors.append(f"harness {harness_name!r} is missing 'exec_template'")

    for model_name, model in models.items():
        if not isinstance(model, dict):
            errors.append(f"model {model_name!r} must be an object")
            continue
        harness_name = model.get("harness")
        if not harness_name or harness_name not in harnesses:
            errors.append(f"model {model_name!r} references unknown harness {harness_name!r}")
        efforts = model.get("efforts")
        if efforts is not None and (not isinstance(efforts, list) or not all(isinstance(e, str) for e in efforts)):
            errors.append(f"model {model_name!r} field 'efforts' must be a list of strings")
            efforts = None
        default_effort = model.get("default_effort")
        if default_effort is not None and efforts and default_effort not in efforts:
            errors.append(
                f"model {model_name!r} default_effort {default_effort!r} is not in efforts {', '.join(efforts)}"
            )
        fallback = model.get("fallback")
        if fallback is not None and fallback not in models:
            errors.append(f"model {model_name!r} references unknown fallback model {fallback!r}")

    for task_type, route in routing.items():
        if not isinstance(route, dict):
            errors.append(f"routing {task_type!r} must be an object")
            continue
        model_name = route.get("model")
        if not model_name or model_name not in models:
            errors.append(f"routing {task_type!r} references unknown model {model_name!r}")
            continue
        model = models[model_name]
        efforts = model.get("efforts") if isinstance(model, dict) else None
        effort = route.get("effort")
        if effort is not None and isinstance(efforts, list) and efforts and effort not in efforts:
            errors.append(
                f"routing {task_type!r} effort {effort!r} is not supported by {model_name!r} ({', '.join(efforts)})"
            )

    return errors


def read_json(path: Path) -> dict[str, Any]:
    if not path.is_file():
        return {}
    with path.open(encoding="utf-8") as handle:
        value = json.load(handle)
    return value if isinstance(value, dict) else {}


def load_config(workspace: Path) -> dict[str, Any]:
    config = read_json(DEFAULT_CONFIG)
    config = deep_merge(config, read_json(user_config_path()))
    config = deep_merge(config, read_json(workspace_config_path(workspace)))
    return config


def state_root(args: argparse.Namespace) -> Path:
    override = getattr(args, "state_dir", None)
    return Path(override).expanduser() if override else Path(os.environ.get("PLUGIN_DATA", "~/.local/state/maestro")).expanduser()


def board_dir(workspace: Path, root: Path) -> Path:
    resolved = workspace.resolve()
    slug = re.sub(r"[^A-Za-z0-9._-]+", "-", resolved.name).strip("-") or "workspace"
    digest = hashlib.sha256(str(resolved).encode("utf-8")).hexdigest()[:8]
    path = root / "boards" / f"{slug}-{digest}"
    (path / "runs").mkdir(parents=True, exist_ok=True)
    board = path / "board.md"
    if not board.exists():
        board.write_text(f"# Maestro board\n\nWorkspace: `{resolved}`\n\n", encoding="utf-8")
    return path


def brief_from_args(args: argparse.Namespace) -> str:
    if getattr(args, "brief_stdin", False):
        return sys.stdin.read()
    return str(getattr(args, "brief", ""))


def shell_value(value: Any) -> str:
    return shlex.quote(str(value))


def in_git_worktree(workspace: Path) -> bool:
    result = subprocess.run(
        ["git", "-C", str(workspace), "rev-parse", "--is-inside-work-tree"],
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
        check=False,
        text=True,
    )
    return result.returncode == 0


def task_slug(value: str) -> str:
    return re.sub(r"[^A-Za-z0-9._-]+", "-", value).strip("-")[:80] or "task"


def resolve_dispatch(config: dict[str, Any], args: argparse.Namespace) -> tuple[str, dict[str, Any], dict[str, Any], str, str]:
    routing = config.get("routing", {})
    models = config.get("models", {})
    if getattr(args, "task_type", None):
        route = routing.get(args.task_type)
        if not isinstance(route, dict):
            raise ValueError(f"Unknown task type: {args.task_type}")
        model_name = args.model or route.get("model")
    else:
        route = {}
        model_name = args.model
    if not model_name or model_name not in models:
        raise ValueError(f"Unknown model: {model_name}")
    model = models[model_name]
    harness_name = model.get("harness")
    harness = config.get("harnesses", {}).get(harness_name)
    if not isinstance(harness, dict):
        raise ValueError(f"Missing harness configuration: {harness_name}")
    effort = args.effort or route.get("effort") or model.get("default_effort") or "medium"
    efforts = model.get("efforts")
    if efforts and effort not in efforts:
        raise ValueError(f"Unsupported effort {effort!r} for {model_name}; choose from {', '.join(efforts)}")
    sandbox = args.sandbox or route.get("sandbox") or harness.get("default_sandbox", "read-only")
    return model_name, model, harness, str(effort), str(sandbox)


def build_command(
    config: dict[str, Any],
    workspace: Path,
    model_name: str,
    model: dict[str, Any],
    harness: dict[str, Any],
    effort: str,
    sandbox: str,
    prompt: str,
    output_file: Path,
    operation: str = "exec",
    session_id: str | None = None,
) -> str:
    skip = ""
    if harness.get("auto_skip_git_check") and not in_git_worktree(workspace):
        skip = " --skip-git-repo-check"
    values = {
        "bin": shell_value(harness.get("bin", "")),
        "model": shell_value(model_name),
        "effort": shell_value(effort),
        "sandbox": shell_value(sandbox),
        "workspace": shell_value(workspace),
        "output_file": shell_value(output_file),
        "prompt": shell_value(prompt),
        "session_id": shell_value(session_id or ""),
        "skip_git_repo_check": shell_value("--skip-git-repo-check") if skip else "",
        "reasoning_config": shell_value(f"model_reasoning_effort={effort}"),
        "sandbox_config": shell_value(f"sandbox_mode={sandbox}"),
        "effort_flag": f"--reasoning-effort {shell_value(effort)}",
    }
    template_key = "exec_template" if operation == "dispatch" else f"{operation}_template"
    template = harness.get(template_key) or harness.get("exec_template")
    if not template:
        raise ValueError(f"Missing {template_key} for harness")
    return str(template).format(**values)


def detect_session_id(output: str) -> str | None:
    match = SESSION_RE.search(output)
    if match:
        return match.group(1)
    match = UUID_RE.search(output)
    return match.group(0) if match else None


def append_board(board: Path, text: str) -> None:
    with board.open("a", encoding="utf-8") as handle:
        handle.write(text.rstrip() + "\n\n")


def run_operation(args: argparse.Namespace, operation: str) -> int:
    workspace = Path(args.workspace).expanduser().resolve()
    if not workspace.is_dir():
        raise ValueError(f"Workspace does not exist: {workspace}")
    config = load_config(workspace)
    root = board_dir(workspace, state_root(args))
    model_name = args.model
    if operation == "dispatch":
        model_name, model, harness, effort, sandbox = resolve_dispatch(config, args)
    else:
        models = config.get("models", {})
        model_name = model_name or "gpt-6.2-sol"
        model = models.get(model_name)
        if not isinstance(model, dict):
            raise ValueError(f"Unknown model: {model_name}")
        harness = config.get("harnesses", {}).get(model.get("harness"), {})
        effort = args.effort or model.get("default_effort") or "medium"
        sandbox = args.sandbox or harness.get("default_sandbox", "read-only")
        if model.get("efforts") and effort not in model["efforts"]:
            raise ValueError(f"Unsupported effort {effort!r} for {model_name}")
    prompt = brief_from_args(args)
    if not prompt.strip():
        raise ValueError("A non-empty brief is required")
    task_name = getattr(args, "task", None) or operation
    timestamp = dt.datetime.now(dt.timezone.utc).strftime("%Y%m%dT%H%M%SZ")
    out_file = root / "runs" / f"{timestamp}_{task_slug(task_name)}.md"
    command = build_command(
        config,
        workspace,
        model_name,
        model,
        harness,
        str(effort),
        str(sandbox),
        prompt,
        out_file,
        operation=operation,
        session_id=getattr(args, "session_id", None),
    )
    if args.dry_run:
        print(command)
        return 0
    completed = subprocess.run(command, shell=True, cwd=str(workspace), text=True, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, check=False)
    output = completed.stdout or ""
    out_file.write_text(
        f"# Maestro run\n\n- Workspace: `{workspace}`\n- Model: `{model_name}`\n- Effort: `{effort}`\n- Sandbox: `{sandbox}`\n- Exit code: `{completed.returncode}`\n- Command: `{command}`\n\n## Brief\n\n{prompt.rstrip()}\n\n## Output\n\n{output}",
        encoding="utf-8",
    )
    session_id = detect_session_id(output)
    record = f"## {timestamp} {task_name}\n\n- Operation: `{operation}`\n- Model: `{model_name}`\n- Effort: `{effort}`\n- Sandbox: `{sandbox}`\n- Exit code: `{completed.returncode}`\n- Run: `{out_file}`"
    if session_id:
        record += f"\n- Session ID: `{session_id}`"
    append_board(root / "board.md", record)
    print(f"exit_code={completed.returncode}")
    print(f"out_file={out_file}")
    if session_id:
        print(f"session_id={session_id}")
    return completed.returncode


def cmd_roster(args: argparse.Namespace) -> int:
    workspace = Path(args.workspace).expanduser().resolve()
    config = load_config(workspace)
    root = board_dir(workspace, state_root(args))
    print(json.dumps({"harnesses": config.get("harnesses", {}), "models": config.get("models", {}), "routing": config.get("routing", {}), "board_path": str(root)}, indent=2, sort_keys=True))
    return 0


def cmd_board(args: argparse.Namespace) -> int:
    workspace = Path(args.workspace).expanduser().resolve()
    root = board_dir(workspace, state_root(args))
    board = root / "board.md"
    if args.board_action == "show":
        print(board.read_text(encoding="utf-8"))
    elif args.board_action == "note":
        text = sys.stdin.read() if args.text_stdin else args.text
        if not text or not text.strip():
            raise ValueError("A non-empty note is required")
        append_board(board, f"## Note\n\n{text}")
        print(f"board_path={board}")
    elif args.board_action == "set-task":
        append_board(board, f"## Current task\n\n{args.task}")
        print(f"board_path={board}")
    return 0


def resolve_config_target(args: argparse.Namespace) -> tuple[Path, Path | None]:
    workspace = Path(args.workspace).expanduser().resolve() if getattr(args, "workspace", None) else None
    if args.scope == "user":
        return user_config_path(), workspace
    if workspace is None:
        raise ValueError("--workspace is required when --scope is 'workspace'")
    if not workspace.is_dir():
        raise ValueError(f"Workspace does not exist: {workspace}")
    return workspace_config_path(workspace), workspace


def cmd_config(args: argparse.Namespace) -> int:
    if args.config_action == "path":
        target, _ = resolve_config_target(args)
        print(target)
        return 0

    if args.config_action == "validate":
        workspace = Path(args.workspace).expanduser().resolve() if args.workspace else None
        config = load_config(workspace) if workspace else deep_merge(read_json(DEFAULT_CONFIG), read_json(user_config_path()))
        errors = validate_config(config)
        if errors:
            for err in errors:
                print(f"maestro: invalid config: {err}", file=sys.stderr)
            return 2
        print("valid")
        return 0

    if args.config_action == "merge":
        target, workspace = resolve_config_target(args)
        raw_patch = sys.stdin.read() if args.patch_stdin else args.patch
        if not raw_patch or not raw_patch.strip():
            raise ValueError("A non-empty JSON patch is required")
        patch = json.loads(raw_patch)
        if not isinstance(patch, dict):
            raise ValueError("Config patch must be a JSON object")

        current_layer = read_json(target)
        updated_layer = apply_patch(current_layer, patch)

        merged = read_json(DEFAULT_CONFIG)
        if args.scope == "user":
            merged = deep_merge(merged, updated_layer)
            if workspace is not None:
                merged = deep_merge(merged, read_json(workspace_config_path(workspace)))
        else:
            merged = deep_merge(merged, read_json(user_config_path()))
            merged = deep_merge(merged, updated_layer)

        errors = validate_config(merged)
        if errors:
            raise ValueError("Invalid resulting configuration:\n- " + "\n- ".join(errors))

        rendered = json.dumps(updated_layer, indent=2, ensure_ascii=False) + "\n"
        if args.dry_run:
            print(rendered, end="")
            return 0

        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_text(rendered, encoding="utf-8")
        print(f"config_path={target}")
        return 0

    raise ValueError(f"Unknown config action: {args.config_action}")


def add_state_arg(parser: argparse.ArgumentParser) -> None:
    parser.add_argument("--state-dir", help="Override the external Maestro state directory")


def add_brief_args(parser: argparse.ArgumentParser) -> None:
    group = parser.add_mutually_exclusive_group(required=True)
    group.add_argument("--brief")
    group.add_argument("--brief-stdin", action="store_true")


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description=__doc__)
    add_state_arg(parser)
    sub = parser.add_subparsers(dest="command", required=True)

    roster = sub.add_parser("roster")
    roster.add_argument("--workspace", required=True)
    add_state_arg(roster)
    roster.set_defaults(func=cmd_roster)

    board = sub.add_parser("board")
    board.add_argument("board_action", choices=["show", "note", "set-task"])
    board.add_argument("--workspace", required=True)
    add_state_arg(board)
    board.add_argument("--text")
    board.add_argument("--text-stdin", action="store_true")
    board.add_argument("--task")
    board.set_defaults(func=cmd_board)

    dispatch = sub.add_parser("dispatch")
    dispatch.add_argument("--workspace", required=True)
    dispatch_group = dispatch.add_mutually_exclusive_group(required=True)
    dispatch_group.add_argument("--task-type")
    dispatch_group.add_argument("--model")
    dispatch.add_argument("--effort")
    dispatch.add_argument("--sandbox")
    dispatch.add_argument("--task")
    add_brief_args(dispatch)
    dispatch.add_argument("--dry-run", action="store_true")
    add_state_arg(dispatch)
    dispatch.set_defaults(func=lambda args: run_operation(args, "dispatch"))

    config_cmd = sub.add_parser("config")
    config_sub = config_cmd.add_subparsers(dest="config_action", required=True)

    config_path = config_sub.add_parser("path")
    config_path.add_argument("--scope", choices=["user", "workspace"], required=True)
    config_path.add_argument("--workspace")
    config_path.set_defaults(func=cmd_config)

    config_validate = config_sub.add_parser("validate")
    config_validate.add_argument("--workspace")
    config_validate.set_defaults(func=cmd_config)

    config_merge = config_sub.add_parser("merge")
    config_merge.add_argument("--scope", choices=["user", "workspace"], required=True)
    config_merge.add_argument("--workspace")
    patch_group = config_merge.add_mutually_exclusive_group(required=True)
    patch_group.add_argument("--patch")
    patch_group.add_argument("--patch-stdin", action="store_true")
    config_merge.add_argument("--dry-run", action="store_true")
    config_merge.set_defaults(func=cmd_config)

    for name, operation in (("resume", "resume"), ("fork", "fork")):
        command = sub.add_parser(name)
        command.add_argument("--workspace", required=True)
        command.add_argument("--session-id", required=True)
        command.add_argument("--model")
        command.add_argument("--effort")
        command.add_argument("--sandbox")
        command.add_argument("--task")
        add_brief_args(command)
        command.add_argument("--dry-run", action="store_true")
        add_state_arg(command)
        command.set_defaults(func=lambda args, op=operation: run_operation(args, op))
    return parser


def main(argv: list[str] | None = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)
    try:
        return int(args.func(args))
    except (OSError, ValueError, json.JSONDecodeError) as exc:
        print(f"maestro: {exc}", file=sys.stderr)
        return 2


if __name__ == "__main__":
    raise SystemExit(main())
