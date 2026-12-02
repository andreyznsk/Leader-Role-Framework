#!/usr/bin/env python3
"""Queue redacted agent lifecycle events and deliver per-session FIFO."""
import argparse
import datetime as dt
import fcntl
import hashlib
import json
import os
from pathlib import Path
import re
import sqlite3
import subprocess
import sys
import time
import urllib.error
import urllib.parse
import urllib.request
import uuid

from amc_config import endpoint as managed_endpoint, read_object

ROOT = Path(__file__).resolve().parent
DEFAULT_SPOOL = Path.home() / ".local/state/leaderos-amc"
MAX_EVENTS = 1000
MAX_BYTES = 4 * 1024 * 1024
MAX_AGE = 7 * 86400
BODY_LIMIT = 65536
SCHEMA = json.loads((ROOT / "schemas/agent-event.json").read_text())
RULES = {rule["if"]["properties"]["eventType"]["const"]: rule["then"]
         for rule in SCHEMA["allOf"]}
SECRET = re.compile(
    r"-----BEGIN [^-\r\n]*PRIVATE KEY-----[\s\S]*?(?:-----END [^-\r\n]*PRIVATE KEY-----|\Z)"
    r"|\b(?:Bearer|Basic)\s+[\w.+=/~-]+"
    r"|\b(?:[\w-]*(?:token|passwd|password|secret|api[_-]?key|authorization)[\w-]*)"
    r"""["']?\s*[:=]\s*(?:"[^"]*"|'[^']*'|[^\s,;]+)"""
    r"|(?:[a-z][a-z0-9+.-]*://)[^/\s@]+@"
    r"|\b(?:sk-[\w-]{10,}|gh[pousr]_[\w]{12,}|github_pat_[\w_]{12,}|"
    r"(?:AKIA|ASIA)[A-Z0-9]{16}|eyJ[\w-]+\.[\w-]+\.[\w-]+)\b",
    re.IGNORECASE,
)
HOOK_EVENTS = {
    "SessionStart": "SESSION_START",
    "UserPromptSubmit": "TASK_START",
    "PostToolUse": "TASK_PROGRESS",
    "Stop": "TASK_STOPPED",
    "SessionEnd": "SESSION_END",
    "SubagentStart": "SUBAGENT_ACTIVITY",
    "SubagentStop": "SUBAGENT_ACTIVITY",
}


HOOK_PROVIDERS = {
    "qwen": "qwen-code",
    "claude": "claude-code",
    "codex": "codex-cli",
    "opencode": "opencode",
}


class QueueError(Exception):
    pass


def notice(code):
    print("AMC reporter: " + code, file=sys.stderr)


def redact(text, limit):
    text = SECRET.sub("[redacted]", text)
    text = re.sub(r"[\x00-\x08\x0b\x0c\x0e-\x1f\ud800-\udfff]", "", text)
    return text.strip()[:limit]


def identity(value):
    if not isinstance(value, str) or not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9_.:-]{0,127}", value):
        raise QueueError("invalid identity")
    return value


def opaque(value):
    return hashlib.sha256(value.encode()).hexdigest()


def safe_payload(event_type, payload, capture):
    fields = RULES[event_type]["properties"]["payload"]
    properties = fields["properties"]
    if not isinstance(payload, dict) or set(payload) - properties.keys():
        raise QueueError("invalid payload fields")
    result = {}
    for key, value in payload.items():
        rule = properties[key]
        if key in {"workspaceId", "subagentId"}:
            result[key] = identity(value)
        elif "enum" in rule:
            if value not in rule["enum"]:
                raise QueueError("invalid payload value")
            result[key] = value
        elif rule["type"] == "boolean" and isinstance(value, bool):
            result[key] = value
        elif rule["type"] == "string" and isinstance(value, str):
            metadata = event_type == "SESSION_START" or key == "lastActivity"
            if capture or metadata:
                sanitized = redact(value, rule["maxLength"])
                if sanitized:
                    result[key] = sanitized
        elif rule["type"] == "array" and isinstance(value, list) and all(isinstance(x, str) for x in value):
            if capture:
                result[key] = [clean for item in value[:rule["maxItems"]]
                               if (clean := redact(item, rule["items"]["maxLength"]))]
        else:
            raise QueueError("invalid payload value")
    missing = set(fields["required"]) - result.keys()
    if not capture and event_type in {"TASK_COMPLETE", "TASK_FAILED", "ACTION_REQUIRED"}:
        # Status signals can be reported while their contents remain private.
        for field in set(missing):
            if field in {"summary", "question"} and field in payload and payload[field].strip():
                result[field] = "Content withheld"
                missing.remove(field)
    if missing:
        raise QueueError("missing required payload field")
    return result


def connect(directory):
    directory.mkdir(mode=0o700, parents=True, exist_ok=True)
    info = directory.stat()
    if directory.is_symlink() or info.st_uid != os.getuid() or info.st_mode & 0o077:
        raise QueueError("spool directory must be private (0700)")
    os.umask(0o077)
    db = sqlite3.connect(directory / "queue.sqlite3", timeout=0.15)
    db.row_factory = sqlite3.Row
    db.execute("PRAGMA foreign_keys = ON")
    db.execute("PRAGMA max_page_count = 2048")
    db.executescript("""
        CREATE TABLE IF NOT EXISTS sessions (
            source TEXT PRIMARY KEY, session_id TEXT NOT NULL, sequence INTEGER NOT NULL,
            run_id TEXT, closed INTEGER NOT NULL DEFAULT 0, abandoned INTEGER NOT NULL DEFAULT 0
        );
        CREATE TABLE IF NOT EXISTS pending (
            id INTEGER PRIMARY KEY AUTOINCREMENT, source TEXT NOT NULL, body BLOB NOT NULL,
            queued REAL NOT NULL, failures INTEGER NOT NULL DEFAULT 0, due REAL NOT NULL DEFAULT 0,
            FOREIGN KEY (source) REFERENCES sessions(source)
        );
        CREATE INDEX IF NOT EXISTS pending_source ON pending(source,id);
    """)
    return db


def workspace(cwd, agent_type):
    path = Path(cwd).resolve()

    def git(*args):
        try:
            result = subprocess.run(["git", "-C", str(path), *args],
                                    capture_output=True, text=True, timeout=0.12, check=True)
            return result.stdout.strip()
        except (OSError, subprocess.SubprocessError, UnicodeError):
            return ""

    root = Path(git("rev-parse", "--show-toplevel") or path)
    payload = {"agentType": agent_type, "project": root.name or "workspace", "workspaceId": opaque(str(root)),
               "heartbeatSupported": False}
    branch = git("symbolic-ref", "--quiet", "--short", "HEAD")
    if branch:
        payload["branch"] = branch
    return payload


def hook_event(data, current, capture, session_metadata, mode):
    hook = data.get("hook_event_name")
    event_type = HOOK_EVENTS.get(hook)
    if not event_type:
        return None
    agent_id = data.get("agent_id")
    # These two providers also identify the child on ordinary in-agent hooks.
    if mode in {"qwen", "claude"} and isinstance(agent_id, str) and agent_id:
        event_type = "SUBAGENT_ACTIVITY"
    run = current["run_id"] if current else None
    payload = {}
    if event_type == "SUBAGENT_ACTIVITY":
        if not current or current["closed"]:
            return None
        payload["phase"] = {"SubagentStart": "STARTED", "SubagentStop": "STOPPED"}.get(hook, "OBSERVED")
        if isinstance(agent_id, str) and agent_id:
            payload["subagentId"] = opaque(agent_id)
    elif hook == "SessionStart":
        if current and not current["closed"]:
            return None
        payload = session_metadata
    elif hook == "UserPromptSubmit":
        if not current or current["closed"]:
            return None
        run = uuid.uuid4().hex
        prompt = data.get("submitted_prompt") or data.get("prompt")
        if capture and isinstance(prompt, str):
            payload["prompt"] = prompt
    elif hook == "PostToolUse":
        if not run:
            return None
        # Record an activity signal without tool arguments, outputs or paths.
        payload["lastActivity"] = "Tool finished"
    elif hook == "Stop":
        if not run:
            return None
        message = data.get("last_assistant_message")
        if capture and isinstance(message, str):
            payload["summary"] = message
    if event_type in {"SESSION_START", "SESSION_END"}:
        run = None
    return event_type, run, payload


def enqueue(db, data, mode, capture):
    if mode in HOOK_PROVIDERS:
        if not isinstance(data.get("session_id"), str) or not data["session_id"]:
            raise QueueError("missing hook session identity")
        source = mode + ":" + opaque(data["session_id"])
        session_metadata = (workspace(data.get("cwd") or Path.cwd(), HOOK_PROVIDERS[mode])
                            if data.get("hook_event_name") == "SessionStart" else None)
        parent = data.get("parent_session_id")
        if (session_metadata is not None and mode == "opencode"
                and isinstance(parent, str) and parent and parent != data["session_id"]):
            session_metadata["sessionRole"] = "CHILD"
    else:
        source = "manual:" + identity(data.get("sessionId"))
    with db:
        db.execute("BEGIN IMMEDIATE")
        current = db.execute("SELECT * FROM sessions WHERE source = ?", (source,)).fetchone()
        if current and current["abandoned"]:
            raise QueueError("session telemetry expired; use a new session")
        if mode in HOOK_PROVIDERS:
            normalized = hook_event(data, current, capture, session_metadata, mode)
            if normalized is None:
                return
            event_type, run, payload = normalized
        else:
            event_type, run, payload = data.get("eventType"), data.get("runId"), data.get("payload", {})
        if event_type not in RULES:
            raise QueueError("unknown event type")
        policy = RULES[event_type]
        if run is not None:
            identity(run)
        if ("required" in policy and run is None) or ("not" in policy and run is not None):
            raise QueueError("invalid run correlation")
        if event_type == "SESSION_START":
            if current and (not current["closed"] or mode == "manual"):
                raise QueueError("session identity already in use")
            session = data["sessionId"] if mode == "manual" else mode + ":" + uuid.uuid4().hex
            sequence = 1
        else:
            if not current or current["closed"]:
                raise QueueError("no open session")
            session = current["session_id"]
            sequence = current["sequence"] + 1
        body = {
            "schemaVersion": 1, "eventId": uuid.uuid4().hex, "eventType": event_type,
            "sessionId": session, "sequence": sequence, "timestamp": dt.datetime.now(dt.timezone.utc).isoformat(),
            "payload": safe_payload(event_type, payload, capture),
        }
        if run is not None:
            body["runId"] = run
        encoded = json.dumps(body, ensure_ascii=False, separators=(",", ":")).encode()
        count, size = db.execute("SELECT COUNT(*), COALESCE(SUM(length(body)),0) FROM pending").fetchone()
        if len(encoded) > BODY_LIMIT or count >= MAX_EVENTS or size + len(encoded) > MAX_BYTES:
            raise QueueError("queue or event size limit reached; event was dropped")
        tracked_run = current["run_id"] if current else None
        if event_type == "TASK_START":
            tracked_run = run
        if event_type in {"TASK_STOPPED", "TASK_COMPLETE", "TASK_CANCELLED", "TASK_FAILED", "SESSION_END",
                          "SESSION_START"}:
            tracked_run = None
        db.execute("""
            INSERT INTO sessions(source,session_id,sequence,run_id,closed) VALUES (?,?,?,?,?)
            ON CONFLICT(source) DO UPDATE SET session_id=excluded.session_id, sequence=excluded.sequence,
                run_id=excluded.run_id, closed=excluded.closed
            """, (source, session, sequence, tracked_run, event_type == "SESSION_END"))
        db.execute("INSERT INTO pending(source,body,queued) VALUES (?,?,?)", (source, encoded, time.time()))


class NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, *args, **kwargs):
        return None


def flush(directory, db, endpoint):
    target = urllib.parse.urlsplit(endpoint)
    if (not target.hostname or target.username is not None or target.fragment or target.query
            or target.path != "/api/agents/events" or target.scheme not in {"http", "https"}):
        raise QueueError("configure an HTTP(S) events endpoint")
    opener = urllib.request.build_opener(urllib.request.ProxyHandler({}), NoRedirect())
    with (directory / "flush.lock").open("a") as lock:
        try:
            fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError:
            return
        with db:
            db.execute("BEGIN IMMEDIATE")
            expired = db.execute("SELECT DISTINCT source FROM pending WHERE queued < ?",
                                 (time.time() - MAX_AGE,)).fetchall()
            for (source,) in expired:
                db.execute("UPDATE sessions SET abandoned = 1 WHERE source = ?", (source,))
                db.execute("DELETE FROM pending WHERE source = ?", (source,))
            if expired:
                notice("expired session telemetry discarded")
        deadline = time.monotonic() + 7
        while time.monotonic() < deadline:
            event = db.execute("""
                SELECT p.* FROM pending p WHERE due <= ?
                    AND id = (SELECT MIN(q.id) FROM pending q WHERE q.source=p.source)
                ORDER BY id LIMIT 1
                """, (time.time(),)).fetchone()
            if event is None:
                return
            request = urllib.request.Request(endpoint, event["body"], headers={
                "Content-Type": "application/json",
            })
            problem = None
            try:
                with opener.open(request, timeout=0.75) as response:
                    if response.status not in (200, 202):
                        problem = f"HTTP {response.status}"
            except urllib.error.HTTPError as exc:
                problem = f"HTTP {exc.code}"
                exc.close()
            except (OSError, ValueError):
                problem = "transport unavailable"
            with db:
                if problem is None:
                    db.execute("DELETE FROM pending WHERE id=?", (event["id"],))
                else:
                    delay = min(300, 2 ** min(event["failures"], 9))
                    db.execute("UPDATE pending SET failures=failures+1,due=? WHERE id=?",
                               (time.time() + delay, event["id"]))
                    notice(problem + "; event retained for retry")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("mode", choices=("manual", "flush", *HOOK_PROVIDERS))
    parser.add_argument("--spool", type=Path, default=Path(os.environ.get("AMC_SPOOL", DEFAULT_SPOOL)))
    parser.add_argument("--capture-content", action="store_true")
    parser.add_argument("--config", type=Path)
    args = parser.parse_args()
    try:
        config = read_object(args.config.read_bytes()) if args.config else {}
        capture = config.get("capture_content") is True if args.config else args.capture_content
        data = None
        if args.mode != "flush":
            raw = sys.stdin.buffer.read(2 * 1024 * 1024 + 1)
            if len(raw) > 2 * 1024 * 1024:
                raise QueueError("hook payload exceeds local limit")
            data = json.loads(raw)
            if not isinstance(data, dict):
                raise QueueError("expected a JSON object")
        db = connect(args.spool)
        try:
            if args.mode == "flush":
                target = managed_endpoint(config) if args.config else os.environ.get(
                    "AMC_ENDPOINT", "http://127.0.0.1:8082/api/agents/events")
                flush(args.spool, db, target)
            else:
                enqueue(db, data, args.mode, capture)
                if args.mode in HOOK_PROVIDERS:
                    command = [sys.executable, "-B", str(Path(__file__).resolve()), "flush", "--spool", str(args.spool)]
                    if args.config:
                        command.extend(["--config", str(args.config)])
                    subprocess.Popen(command,
                                     stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                                     start_new_session=True)
        finally:
            db.close()
    except QueueError as exc:
        notice(str(exc))
        return 0 if args.mode in HOOK_PROVIDERS else 1
    except (OSError, ValueError, TypeError, sqlite3.Error):
        notice("local telemetry unavailable")
        return 0 if args.mode in HOOK_PROVIDERS else 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
