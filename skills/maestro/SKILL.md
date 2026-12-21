---
name: maestro
description: >-
  Use this skill when coordinating work across Codex and Qoder harnesses,
  selecting a model or reasoning effort, dispatching a specialist task, or
  maintaining Maestro's external board and run records.
---

# Maestro

Maestro is the primary architect and coordinator. Inspect enough context to make a routing decision, then use `scripts/maestro.py` to dispatch substantial work and keep state outside the target workspace.

## CLI

Run from the plugin root or use an absolute script path.

```bash
python3 scripts/maestro.py roster --workspace "$PWD"
python3 scripts/maestro.py board show --workspace "$PWD"
python3 scripts/maestro.py dispatch --workspace "$PWD" --task-type code_reading --brief-stdin
python3 scripts/maestro.py resume --workspace "$PWD" --session-id <id> --brief "Continue the review"
python3 scripts/maestro.py fork --workspace "$PWD" --session-id <id> --brief-stdin --dry-run
```

Use `--state-dir` in tests or isolated automation. Use `--brief-stdin` for multiline text, quotes, and shell-sensitive content. `--dry-run` prints the resolved command without launching a harness.

## Task Brief standard

Every dispatch uses five elements.

1. Context and relevant files
2. Objective and expected change
3. Constraints and boundaries
4. Acceptance checks and commands
5. Reporting format, including important paths or identifiers

Keep the brief self-contained. The coordinator owns integration and final verification.

## Reasoning Effort

- `low` for quick reconnaissance and small lookups
- `medium` for code reading and routine analysis
- `high` for implementation, review, and architecture
- `xhigh` for hard debugging and cross-module diagnosis
- `max` or `ultra` only when the problem is unusually deep and the extra latency is justified

Honor the model's supported effort list. Routing defaults can be overridden explicitly with `--model`, `--effort`, and `--sandbox`.

## Session Hygiene

Use the external board for task state and run records. Do not create board files in a project root. Record the session ID returned by a dispatch before resuming or forking. Keep prompts scoped to one outcome and include verification commands.

## Custom configuration

Configuration is deep-merged in this order.

1. `maestro.default.json` in the plugin root
2. `~/.gemini/config/maestro.json`
3. `<workspace>/.agents/maestro.json`

Later dictionaries override earlier values while preserving unspecified nested keys. Override harness templates, model metadata, or task routes in the user or workspace layer when local tooling differs. Use the `recruit` skill (`/recruit`) for interactive configuration and `scripts/maestro.py config merge` / `config validate` for safe updates.
