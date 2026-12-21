#!/usr/bin/env python3
"""Inject a concise Maestro startup reminder."""

import json
import sys


def main() -> int:
    try:
        payload = json.load(sys.stdin)
    except (json.JSONDecodeError, OSError):
        payload = {}
    if not isinstance(payload, dict):
        payload = {}
    workspace = payload.get("cwd")
    paths = payload.get("workspacePaths")
    if not isinstance(workspace, str) and isinstance(paths, list) and paths:
        workspace = paths[0]
    message = (
        "Maestro is active as the architect and coordinator. "
        "Activate the maestro skill before dispatching substantial work. "
        "Use lightweight self-inspection for orientation, delegate heavy exploration, "
        "implementation, debugging, test loops, and plotting, and keep board/run files "
        "in the external Maestro state directory."
    )
    if isinstance(workspace, str) and workspace:
        message += f" Current workspace is {json.dumps(workspace, ensure_ascii=False)}."
    json.dump(
        {"injectSteps": [{"systemMessage": {"systemMessage": message}}]},
        sys.stdout,
    )
    sys.stdout.write("\n")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
