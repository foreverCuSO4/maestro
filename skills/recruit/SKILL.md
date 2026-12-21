---
name: recruit
description: >-
  Interactively recruit, configure, update, or remove Maestro worker models,
  harnesses, and task routing rules through conversation with the user.
  Use when the user invokes /recruit or asks to add, edit, or inspect Maestro
  workers, models, harnesses, or routing without manually editing JSON.
---

# Maestro Recruit (`/recruit`)

Guide the user through configuring Maestro workers (harnesses, models, and task routing) interactively, then validate and persist the configuration using `scripts/maestro.py config`.

## Workflow

### 1. Inspect current setup

Before asking questions, inspect the active configuration so you do not ask for information that is already known:

```bash
python3 scripts/maestro.py roster --workspace "$PWD"
```

If the user mentions adding a new CLI harness or changing a binary path, check what is installed locally (for example `command -v codex qodercn claude gemini`) so you can suggest real paths instead of guessing.

### 2. Gather requirements interactively

Adapt to what the user already stated in their `/recruit` message. Never re-ask details they already gave; only ask concise follow-up questions for missing or ambiguous items. Prefer structured choices (`ask_question` when available) or short bullet questions.

Cover these decisions as needed:

1. **Scope** (required before writing):
   - `user`: `~/.gemini/config/maestro.json` (applies across all workspaces)
   - `workspace`: `<workspace>/.agents/maestro.json` (applies only to the current project)
2. **Harness**:
   - Reuse an existing harness (e.g., `codex`, `qodercn`) or define a new one.
   - A new harness must define at least `exec_template` (and optionally `bin`, `resume_template`, `fork_template`, `default_sandbox`, `auto_skip_git_check`).
   - Available template placeholders: `{bin}`, `{model}`, `{effort}`, `{sandbox}`, `{workspace}`, `{output_file}`, `{prompt}`, `{session_id}`, `{skip_git_repo_check}`, `{reasoning_config}`, `{sandbox_config}`, `{effort_flag}`.
3. **Model metadata**:
   - Model identifier (exact name passed to the harness CLI)
   - `harness`: which harness runs this model
   - `efforts` (optional list, e.g. `["low", "medium", "high"]`) and `default_effort`
   - `fallback` (optional, must reference an existing model)
   - `best_for` (list of short descriptions of what this worker excels at)
4. **Task routing (`routing`)**:
   - Ask whether this worker should take over any existing task types (e.g., `quick_recon`, `code_reading`, `feature_impl`, `hard_debug`, `code_review`, `plotting`) or be assigned to a new custom `task_type`.
   - Confirm per-route `effort` (if supported by the model) and `sandbox` (e.g., `read-only` or `workspace-write`) when relevant.

If the user wants to **remove** a previously added override from the chosen layer, set that key to `null` in the JSON patch (note: built-in defaults in `maestro.default.json` are preserved unless overridden).

### 3. Preview and confirm

Build a minimal JSON patch containing only the changes for the chosen scope, and preview the resulting layer file with `--dry-run`:

```bash
cat <<'EOF' | python3 scripts/maestro.py config merge \
  --scope workspace \
  --workspace "$PWD" \
  --patch-stdin \
  --dry-run
{
  "models": {
    "example-model": {
      "harness": "codex",
      "efforts": ["low", "medium", "high"],
      "default_effort": "medium",
      "best_for": ["fast code review"]
    }
  },
  "routing": {
    "code_review": {
      "model": "example-model",
      "effort": "high",
      "sandbox": "read-only"
    }
  }
}
EOF
```

Show the user:
- The target config file path (`user` vs `workspace`)
- A concise summary of the worker, harness, and routing changes

Wait for user confirmation before writing the file.

### 4. Persist and verify

After the user confirms:

1. Apply the patch without `--dry-run`:

```bash
cat <<'EOF' | python3 scripts/maestro.py config merge \
  --scope workspace \
  --workspace "$PWD" \
  --patch-stdin
{ ... }
EOF
```

2. Verify the merged roster and dry-run at least one affected route or model:

```bash
python3 scripts/maestro.py config validate --workspace "$PWD"
python3 scripts/maestro.py dispatch \
  --workspace "$PWD" \
  --task-type <task_type> \
  --brief "Recruit verification dry-run" \
  --dry-run
```

3. Report the saved config path, what was configured, and the verified dry-run command to the user.

## Guardrails

- Never edit `maestro.default.json` directly when configuring a user's workers; always write to `user` or `workspace` scope via `scripts/maestro.py config merge`.
- Never write unvalidated JSON directly to disk; `config merge` validates harness references, model references, fallback models, and supported effort levels before saving.
- Do not fabricate CLI flags for an unfamiliar harness—ask the user or check `--help` on the installed binary first.
