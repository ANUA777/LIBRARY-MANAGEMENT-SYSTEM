import json
import re
import sys

PROTECTED = re.compile(
    r"(^|[/\\])(?:\.sdlc|\.env(?:\.[^/\\]*)?|"
    r"[^/\\]*\.pem|[^/\\]*\.key|"
    r"secrets\.[^/\\]+|credentials\.[^/\\]+|"
    r"(?:framework-)?approve\.py)(?=$|[/\\])",
    re.I,
)

DESTRUCTIVE = re.compile(
    r"\bgit\s+(?:push\b.*(?:--force|-f\b)|"
    r"reset\s+--hard|clean\b)",
    re.I,
)


def protected(path):
    return bool(PROTECTED.search(str(path)))


def evaluate(data):
    name = data.get("tool_name", "").lower()
    args = data.get("tool_input", {})

    if name in ("ask_user", "askuserquestion"):
        return None

    if name in ("view", "read"):
        path = args.get("path", args.get("file_path"))
        if not path or protected(path):
            return "Protected or unidentified read target"
        return None

    if name in ("apply_patch", "edit", "write"):
        if isinstance(args, str):
            patch = args
        elif isinstance(args, dict):
            patch = args.get("patch", args.get("input", ""))
        else:
            return "Unknown edit payload"

        paths = re.findall(
            r"^\*\*\* (?:Add File|Update File|"
            r"Delete File|Move to):\s*(.+)$",
            patch,
            re.M,
        )

        if isinstance(args, dict):
            path = args.get("file_path", args.get("path"))
            if path:
                paths.append(path)

        if not paths:
            return "Unable to identify edit targets"

        if any(protected(path.strip()) for path in paths):
            return "Protected edit target"

        return None

    if name in ("powershell", "bash", "terminal"):
        command = args.get("command", "")

        if not command:
            return "Unknown terminal command"

        if DESTRUCTIVE.search(command):
            return "Destructive Git operation"

        if re.search(
            r"\.sdlc\b|approve\.py|"
            r"\.env\b|\.pem\b|\.key\b|"
            r"secrets\.|credentials\.",
            command,
            re.I,
        ):
            return "Protected terminal operation"

        return None

    # Preserve native permissions for other identified tools.
    if name:
        return None

    return "Unrecognized hook payload"


def main():
    try:
        data = json.load(sys.stdin)
        reason = evaluate(data)

        if reason:
            print(json.dumps({
                "hookSpecificOutput": {
                    "hookEventName": "PreToolUse",
                    "permissionDecision": "deny",
                    "permissionDecisionReason": reason
                }
            }))

        return 0

    except Exception:
        return 2


if __name__ == "__main__":
    sys.exit(main())
