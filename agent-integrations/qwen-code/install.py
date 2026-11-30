#!/usr/bin/env python3
"""Preview, append or remove the AMC entries in Qwen Code settings."""
import argparse
import fcntl
import json
import os
from pathlib import Path
import shlex
import tempfile

HERE = Path(__file__).resolve().parent
REPORTER = str(HERE.parent / "agent-reporter.py")
COMMAND = shlex.join([REPORTER, "qwen"])
EXAMPLE = json.loads((HERE / "config.example.json").read_text())["hooks"]


def merged(settings, remove, capture):
    updated = json.loads(json.dumps(settings))
    hooks = updated.setdefault("hooks", {})
    for event, example in EXAMPLE.items():
        entries = hooks.get(event, [])
        template = dict(example[0]["hooks"][0])
        template["command"] = COMMAND
        variants = (template, {**template, "command": COMMAND + " --capture-content"})
        if remove:
            # Remove only groups installed by this script. Preserve mixed groups.
            remaining = [group for group in entries if group not in ({"hooks": [hook]} for hook in variants)]
            if remaining:
                hooks[event] = remaining
            else:
                hooks.pop(event, None)
        elif not any(group in entries for group in ({"hooks": [hook]} for hook in variants)):
            hooks[event] = [*entries, {"hooks": [variants[capture]]}]
    if not hooks and "hooks" not in settings:
        updated.pop("hooks", None)
    return updated


def apply(settings_path, remove, capture):
    original = settings_path.read_bytes() if settings_path.exists() else None
    settings = json.loads(original) if original is not None else {}
    updated = merged(settings, remove, capture)
    if updated == settings:
        print("Qwen settings already match the requested AMC configuration.")
        return
    if original is not None:
        with tempfile.NamedTemporaryFile(prefix="settings.amc-backup-", dir=settings_path.parent, delete=False) as backup:
            backup.write(original)
            print("Backup saved to", backup.name)
    with tempfile.NamedTemporaryFile(dir=settings_path.parent, mode="w", delete=False) as temporary:
        json.dump(updated, temporary, ensure_ascii=False, indent=2)
        temporary.write("\n")
        temporary.flush()
        os.fsync(temporary.fileno())
    os.replace(temporary.name, settings_path)
    print("Updated", settings_path)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("action", choices=["preview", "install", "uninstall"])
    parser.add_argument("--settings", type=Path,
                        default=Path(os.environ.get("QWEN_HOME") or Path.home() / ".qwen") / "settings.json")
    parser.add_argument("--capture-content", action="store_true")
    args = parser.parse_args()
    target = args.settings.expanduser().resolve()
    if args.action == "preview":
        print("Settings:", target)
        print("Hooks:", ", ".join(EXAMPLE))
        print("Command:", COMMAND + (" --capture-content" if args.capture_content else ""))
        return
    target.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
    os.umask(0o077)
    with (target.parent / ".amc-settings.lock").open("a") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX)
        apply(target, args.action == "uninstall", args.capture_content)


if __name__ == "__main__":
    main()
