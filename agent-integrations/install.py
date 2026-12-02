#!/usr/bin/env python3
"""Install user-level Agent Mission Control integrations."""
import argparse
from contextlib import ExitStack
import fcntl
import hashlib
import json
import os
from pathlib import Path
import re
import shlex
import shutil
import sqlite3
import stat
import subprocess
import sys
import tempfile
import tomllib
from urllib.parse import urlsplit
from urllib.request import build_opener, HTTPRedirectHandler, ProxyHandler, Request
import uuid

sys.dont_write_bytecode = True

from amc_config import endpoint, read_object

HERE = Path(__file__).resolve().parent
VERSIONS = {"qwen": "0.29.1", "claude": "2.1.220", "codex": "0.171.0",
            "opencode": "1.14.33"}
PROVIDERS = (*VERSIONS, "idea", "gigacode")
EVENTS = ("SessionStart", "UserPromptSubmit", "PostToolUse", "Stop", "SessionEnd")
RUNTIME = ("amc_config.py", "schemas/agent-event.json", "agent-reporter.py", "opencode.mjs")
LEGACY = shlex.join([str(HERE / "agent-reporter.py"), "qwen"])


class Conflict(ValueError):
    pass


def root(variable, fallback):
    return Path(os.environ.get(variable) or fallback).expanduser().absolute()


def paths(args):
    home = Path.home()
    xdg = root("XDG_CONFIG_HOME", home / ".config")
    return {
        "qwen": (args.settings or root("QWEN_HOME", home / ".qwen") / "settings.json").expanduser().absolute(),
        "claude": root("CLAUDE_CONFIG_DIR", home / ".claude") / "settings.json",
        "codex": root("CODEX_HOME", home / ".codex") / "hooks.json",
        "opencode": root("OPENCODE_CONFIG_DIR", xdg / "opencode") / "plugins/leaderos-amc.js",
    }


def discover(agent):
    executable = shutil.which(agent)
    if agent not in VERSIONS:
        return "UNSUPPORTED", "manual integration"
    if not executable:
        return "MISSING", "executable unavailable"
    try:
        output = subprocess.run([executable, "--version"], cwd="/", stdout=subprocess.PIPE,
                                stderr=subprocess.DEVNULL, text=True, timeout=8, check=True).stdout
    except (OSError, subprocess.SubprocessError, UnicodeError):
        return "UNSUPPORTED", "version unavailable"
    version = re.search(r"(?<![\w.])\d+\.\d+\.\d+(?:[-+][\w.-]+)?(?![\w.])", output)
    version = version[0] if version else "unknown"
    return ("SUPPORTED" if version == VERSIONS[agent] else "UNSUPPORTED"), version


def raw(path):
    if path.is_symlink() or (path.exists() and not path.is_file()):
        raise Conflict("expected a regular file")
    try:
        return path.read_bytes()
    except FileNotFoundError:
        return None


def encoded(obj):
    return (json.dumps(obj, ensure_ascii=True, indent=2) + "\n").encode()


def read_json(data):
    return read_object(data) if data is not None else {}


def private(directory):
    directory.mkdir(parents=True, exist_ok=True, mode=0o700)
    info = directory.lstat()
    if not stat.S_ISDIR(info.st_mode) or info.st_uid != os.getuid() or info.st_mode & 0o077:
        raise Conflict("AMC directory must be private and owned by the current user")


def replace(path, data):
    if data is None:
        path.unlink(missing_ok=True)
        return
    path.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
    with tempfile.NamedTemporaryFile(dir=path.parent, delete=False) as file:
        temporary = Path(file.name)
        try:
            file.write(data)
            file.flush()
            os.fsync(file.fileno())
            os.replace(temporary, path)
        finally:
            temporary.unlink(missing_ok=True)


class Transaction:
    def __init__(self):
        self.changes = {}

    def add(self, path, before, after):
        if before != after:
            if path in self.changes:
                raise Conflict("managed paths overlap")
            self.changes[path] = (before, after)

    def commit(self, backups, target):
        applied = []
        try:
            for path, (before, after) in self.changes.items():
                if raw(path) != before:
                    raise Conflict("file changed during operation")
                if path == target and before is not None:
                    private(backups)
                    replace(backups / (uuid.uuid4().hex + ".bak"), before)
                replace(path, after)
                applied.append(path)
        except (OSError, ValueError, KeyboardInterrupt) as error:
            rollback_failed = False
            for path in reversed(applied):
                before, after = self.changes[path]
                try:
                    if raw(path) == after:
                        replace(path, before)
                    else:
                        rollback_failed = True
                except (OSError, ValueError):
                    rollback_failed = True
            if rollback_failed:
                raise Conflict("rollback incomplete; consult private backups") from error
            raise


def hook_groups(agent, argv, *, include_subagents=True):
    timeout = 1500 if agent == "qwen" else 3
    events = (*EVENTS, "SubagentStart", "SubagentStop") if include_subagents else EVENTS
    return {event: {"hooks": [{"type": "command", "command": shlex.join(argv),
                               "timeout": timeout}]} for event in events}


def looks_managed(command, reporter):
    if not isinstance(command, str):
        return False
    try:
        words = shlex.split(command)
    except ValueError:
        return str(reporter) in command or LEGACY in command
    # A checkout-independent path is reserved. Legacy migration recognizes only
    # the exact old installer shape and the exact reporter in this checkout.
    return str(reporter) in words or (
        len(words) >= 2 and Path(words[0]).name == "agent-reporter.py" and words[1] == "qwen"
    )


def json_plan(agent, data, record, argv, remove):
    obj = read_json(data)
    had_hooks = "hooks" in obj
    hooks = obj.get("hooks", {})
    if not isinstance(hooks, dict):
        raise Conflict("invalid hook configuration")
    previous = record.get("groups", {})
    desired = {} if remove else hook_groups(agent, argv)
    legacy = hook_groups("qwen", shlex.split(LEGACY), include_subagents=False) if agent == "qwen" else {}
    legacy_capture = hook_groups("qwen", [*shlex.split(LEGACY), "--capture-content"], include_subagents=False) if legacy else {}
    original = encoded(obj)
    original_events = set(hooks)
    for event, entries in list(hooks.items()):
        if not isinstance(entries, list):
            raise Conflict("invalid hook event entries")
        matches = []
        for index, group in enumerate(entries):
            if (not isinstance(group, dict) or not isinstance(group.get("hooks"), list)
                    or not all(isinstance(hook, dict) for hook in group["hooks"])):
                raise Conflict("invalid hook group")
            if event in previous and group == previous[event]:
                matches.append(index)
            elif not record and event in legacy and group in (legacy[event], legacy_capture[event]):
                if not remove:
                    matches.append(index)
            elif any(looks_managed(hook.get("command"), Path(argv[2])) for hook in group["hooks"]):
                raise Conflict("ambiguous or modified AMC hook")
        if len(matches) > 1:
            raise Conflict("duplicate AMC hook")
        if matches:
            index = matches[0]
            if event in desired:
                entries[index] = desired.pop(event)
            else:
                entries.pop(index)
                if not entries:
                    del hooks[event]
        elif event in previous:
            raise Conflict("owned AMC hook is missing")
    if previous.keys() - original_events:
        raise Conflict("owned AMC event is missing")
    for event, group in desired.items():
        hooks.setdefault(event, []).append(group)
    if hooks:
        obj["hooks"] = hooks
    elif not record.get("had_hooks"):
        obj.pop("hooks", None)
    updated = encoded(obj)
    result = data if updated == original else updated
    if remove and record.get("created") and not obj:
        result = None
    return result, {"groups": hook_groups(agent, argv),
                    "created": record.get("created", data is None),
                    "had_hooks": record.get("had_hooks", had_hooks)}


def codex_check(path, reporter):
    data = raw(path.with_name("config.toml"))
    if data is None:
        return
    config = tomllib.loads(data.decode())
    for groups in config.get("hooks", {}).values():
        for group in groups:
            for hook in group.get("hooks", []):
                if looks_managed(hook.get("command"), reporter):
                    raise Conflict("AMC hook also declared in config.toml")


def opencode_plan(data, record, adapter, remove):
    if data is None and record:
        raise Conflict("owned OpenCode plugin is missing")
    if data is not None and hashlib.sha256(data).hexdigest() != record.get("sha256"):
        raise Conflict("OpenCode plugin path is occupied or modified")
    plugin = ("export { LeaderOSAMC } from " + json.dumps(adapter.as_uri()) + ";\n").encode()
    return (None if remove else plugin), {"sha256": hashlib.sha256(plugin).hexdigest()}


def lock(stack, path):
    path.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
    fd = os.open(path, os.O_CREAT | os.O_NOFOLLOW | os.O_RDWR, 0o600)
    stream = stack.enter_context(os.fdopen(fd, "rb"))
    fcntl.flock(stream, fcntl.LOCK_EX)


def run_provider(args, agent, target, config_dir, data_dir):
    settings = config_dir / "config.json"
    manifest = config_dir / "ownership.json"
    mutation = args.action in ("install", "update", "uninstall") and not args.dry_run
    remove = args.action == "uninstall"
    reporter = data_dir / "agent-reporter.py"
    with ExitStack() as stack:
        if mutation:
            if remove and raw(manifest) is None:
                print(f"{agent}: NOT INSTALLED")
                return
            private(config_dir)
            private(data_dir)
            # The original Qwen installer uses the same settings lock.
            locks = {config_dir / "installer.lock", data_dir / "runtime.lock",
                     target.parent / ".amc-settings.lock"}
            for filename in sorted(locks):
                lock(stack, filename)
        old_manifest = raw(manifest)
        owners = read_json(old_manifest)
        record = owners.get(agent, {})
        if not isinstance(record, dict) or (record and record.get("path") != str(target)):
            raise Conflict("configured target differs from ownership manifest")
        before = raw(target)
        if remove and not record:
            print(f"{agent}: NOT INSTALLED")
            return
        old_config = raw(settings)
        config = read_json(old_config)
        config_updates = {key: value for key, value in {
            "endpoint": args.endpoint, "allow_remote": args.allow_remote,
            "capture_content": args.capture_content,
        }.items() if value is not None}
        config.update(config_updates)
        if not remove:
            # Validate both persisted and effective endpoints.
            endpoint(config, override=False)
            endpoint(config)

        command = [sys.executable, "-B", str(reporter), agent, "--config", str(settings)]
        if agent == "codex":
            codex_check(target, reporter)
        adapter = data_dir / "opencode.mjs"
        if agent == "opencode":
            after, ownership = opencode_plan(before, record, adapter, remove)
        else:
            after, ownership = json_plan(agent, before, record, command, remove)

        if not mutation:
            if args.action in ("status", "doctor"):
                if record and before != after:
                    raise Conflict("installation differs from manifest")
                runtime_files = {name: raw(data_dir / name) for name in RUNTIME} if record else {}
                runtime_ok = all(
                    contents is not None and hashlib.sha256(contents).hexdigest() ==
                    owners.get("_runtime", {}).get(name)
                    for name, contents in runtime_files.items()
                )
                if record and not runtime_ok and args.action == "doctor":
                    print(f"{agent}: reporter, schema or adapter missing or modified")
                if record and agent in {"qwen", "claude"} and read_json(before).get("disableAllHooks") is True:
                    print(f"{agent}: hooks disabled in user settings")
                    return False
                configured = bool(record and runtime_ok and old_config is not None)
                print(f"{agent}: " + ("CONFIGURED" if configured else
                                      "INCOMPLETE" if record else "NOT INSTALLED"))
                if agent == "codex" and configured:
                    print("codex: review hook trust via /hooks")
                return configured
            change = "would change hooks" if before != after else "hooks unchanged"
            print(f"{agent}: {args.action.upper()} {change}")
            if not remove:
                capture = "content opt-in" if config.get("capture_content") is True else "metadata only"
                print(f"{agent}: {capture}")
            return

        transaction = Transaction()
        if not remove:
            for name in RUNTIME:
                source = (HERE / name).read_bytes()
                if name == "opencode.mjs":
                    prefix = "const REPORTER = " + json.dumps([sys.executable, ["-B",
                        str(reporter), "opencode", "--config", str(settings)]]) + ";\n"
                    prefix += "const SETTINGS = " + json.dumps(str(settings)) + ";\n"
                    source = prefix.encode() + source
                destination = data_dir / name
                existing = raw(destination)
                runtime_owner = owners.get("_runtime", {}).get(name)
                if existing is not None and (
                    hashlib.sha256(existing).hexdigest() != runtime_owner
                ):
                    raise Conflict("runtime path is occupied or modified")
                transaction.add(destination, existing, source)
                owners.setdefault("_runtime", {})[name] = hashlib.sha256(source).hexdigest()
            transaction.add(settings, old_config, encoded(config))
            owners[agent] = {"path": str(target), **ownership}
        else:
            del owners[agent]
        transaction.add(target, before, after)
        transaction.add(manifest, old_manifest, encoded(owners))
        transaction.commit(config_dir / "backups", target)
        print(f"{agent}: " + ("UNINSTALLED" if remove else "CONFIGURED"))
        if agent == "codex" and not remove:
            print("codex: review hook trust via /hooks")


class NoRedirect(HTTPRedirectHandler):
    def redirect_request(self, *args, **kwargs):
        return None


def probe(target):
    parts = urlsplit(target)
    url = parts._replace(path="/actuator/health").geturl()
    try:
        with build_opener(ProxyHandler({}), NoRedirect()).open(Request(url), timeout=2) as response:
            healthy = read_object(response.read(16384)).get("status") == "UP"
    except (OSError, ValueError):
        healthy = False
    print("Memory: " + ("REACHABLE" if healthy else "UNREACHABLE or unhealthy"))
    return healthy


def test_event(target):
    session = "amc-doctor-" + uuid.uuid4().hex
    workspace = {"agentType": "amc-doctor", "project": "AMC installer test",
                 "workspaceId": session, "heartbeatSupported": False}
    run = uuid.uuid4().hex
    events = [
        {"eventType": "SESSION_START", "payload": workspace},
        {"eventType": "TASK_START", "runId": run, "payload": {}},
        {"eventType": "TASK_COMPLETE", "runId": run, "payload": {"summary": "Synthetic diagnostic"}},
        {"eventType": "SESSION_END", "payload": {}},
    ]
    # Use the existing reporter and a disposable spool, independently of user history.
    with tempfile.TemporaryDirectory(prefix="amc-doctor-") as directory:
        env = {**os.environ, "AMC_ENDPOINT": target}
        command = [sys.executable, "-B", str(HERE / "agent-reporter.py")]
        for event in events:
            data = encoded({**event, "sessionId": session})
            subprocess.run([*command, "manual", "--capture-content", "--spool", directory],
                           input=data, env=env, check=True, timeout=10, capture_output=True)
        delivery = subprocess.run([*command, "flush", "--spool", directory], env=env, check=True,
                                  timeout=10, capture_output=True, text=True)
        with sqlite3.connect(Path(directory) / "queue.sqlite3") as db:
            if db.execute("SELECT COUNT(*) FROM pending").fetchone()[0]:
                status = re.search(r"HTTP [0-9]{3}", delivery.stderr)
                detail = f" ({status[0]})" if status else ""
                raise Conflict(f"synthetic session {session} delivery incomplete{detail}")
    print(f"Synthetic session delivered: {session}")


def parse():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("action", choices=("detect", "preview", "install", "status", "doctor",
                                          "update", "uninstall"))
    selection = parser.add_mutually_exclusive_group()
    selection.add_argument("--agent", choices=PROVIDERS, action="append")
    selection.add_argument("--all", action="store_true")
    parser.add_argument("--endpoint")
    parser.add_argument("--allow-remote", action=argparse.BooleanOptionalAction, default=None)
    capture = parser.add_mutually_exclusive_group()
    capture.add_argument("--capture-content", dest="capture_content", action="store_true", default=None)
    capture.add_argument("--metadata-only", dest="capture_content", action="store_false")
    parser.add_argument("--dry-run", action="store_true")
    parser.add_argument("--yes", action="store_true", help="explicitly consent to mutation")
    parser.add_argument("--non-interactive", action="store_true")
    parser.add_argument("--test-event", action="store_true")
    parser.add_argument("--settings", type=Path, help="override Qwen settings path")
    parser.add_argument("--config-dir", type=Path)
    parser.add_argument("--data-dir", type=Path)
    args = parser.parse_args()
    if args.test_event and (args.action != "doctor" or args.dry_run):
        parser.error("--test-event requires doctor without --dry-run")
    if args.action in ("install", "update", "uninstall"):
        if not (args.agent or args.all):
            parser.error("select --agent or --all")
        if not (args.yes or args.dry_run):
            if args.non_interactive or not sys.stdin.isatty():
                parser.error("use --yes to consent in non-interactive mode")
            if input(f"Proceed with AMC {args.action}? [y/N] ").strip().lower() not in ("y", "yes"):
                parser.exit(2, "Cancelled.\n")
    return args


def main():
    args = parse()
    os.umask(0o077)
    config_dir = (args.config_dir or root("AMC_CONFIG_DIR",
                  root("XDG_CONFIG_HOME", Path.home() / ".config") / "leaderos-amc")).expanduser().absolute()
    data_dir = (args.data_dir or root("AMC_DATA_DIR",
                root("XDG_DATA_HOME", Path.home() / ".local/share") / "leaderos-amc")).expanduser().absolute()
    failed = False
    targets = paths(args)
    for agent in dict.fromkeys(args.agent or PROVIDERS):
        status, version = discover(agent)
        print(f"{agent}: {status} ({version})")
        if args.action == "detect":
            failed |= bool(args.agent and status != "SUPPORTED")
            continue
        if agent not in targets or (status != "SUPPORTED" and args.action != "uninstall"):
            failed |= bool(args.agent)
            continue
        try:
            configured = run_provider(args, agent, targets[agent], config_dir, data_dir)
            if args.action == "doctor" and args.agent:
                failed |= not configured
        except (OSError, ValueError, TypeError, KeyError, AttributeError) as err:
            # Parse failures may contain source text, so only emit our own messages.
            detail = str(err) if isinstance(err, Conflict) else "invalid or inaccessible configuration"
            print(f"{agent}: ERROR ({detail})", file=sys.stderr)
            failed = True
    if args.action == "doctor":
        try:
            config = read_json(raw(config_dir / "config.json"))
            if args.endpoint is not None:
                config["endpoint"] = args.endpoint
            if args.allow_remote is not None:
                config["allow_remote"] = args.allow_remote
            target = endpoint(config)
            reachable = probe(target)
            if args.test_event:
                test_event(target)
            else:
                failed |= not reachable
        except (OSError, ValueError, sqlite3.Error, subprocess.SubprocessError) as err:
            detail = str(err) if isinstance(err, Conflict) else "invalid endpoint or synthetic delivery failed"
            print(f"Memory: ERROR ({detail})", file=sys.stderr)
            failed = True
    return int(failed)


if __name__ == "__main__":
    sys.exit(main())
