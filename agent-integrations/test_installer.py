"""Installer transaction and end-to-end tests with disposable configuration."""
from concurrent.futures import ThreadPoolExecutor
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import json
import os
from pathlib import Path
import shlex
import shutil
import socket
import subprocess
import sys
import tempfile
import threading
import time
import unittest
from unittest.mock import patch

import install

HERE = Path(__file__).resolve().parent


class MemoryStub(BaseHTTPRequestHandler):
    def log_message(self, *_):
        pass

    def do_GET(self):
        if self.path == "/actuator/health":
            self.send_response(200)
            self.end_headers()
            self.wfile.write(b'{"status":"UP"}')
        else:
            self.send_error(404)

    def do_POST(self):
        if self.path != "/api/agents/events":
            self.send_error(404)
            return
        self.server.events.append(json.loads(self.rfile.read(int(self.headers["Content-Length"]))))
        self.send_response(202)
        self.end_headers()


class InstallerTest(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory(prefix="AMC test ")
        self.addCleanup(temp.cleanup)
        self.home = Path(temp.name)
        self.bin = self.home / "bin"
        self.bin.mkdir()
        for name, version in install.VERSIONS.items():
            self.version(name, version)
        self.env = {"HOME": str(self.home), "PATH": str(self.bin) + os.pathsep + os.environ["PATH"],
                    "AMC_SPOOL": str(self.home / "spool")}
        self.qwen = self.home / ".qwen/settings.json"
        self.claude = self.home / ".claude/settings.json"
        self.codex = self.home / ".codex/hooks.json"
        self.opencode = self.home / ".config/opencode/plugins/leaderos-amc.js"
        self.config = self.home / ".config/leaderos-amc/config.json"
        self.runtime = self.home / ".local/share/leaderos-amc"

    def version(self, name, version):
        path = self.bin / name
        path.write_text(f"#!/bin/sh\nprintf '%s\\n' '{version}'\n")
        path.chmod(0o700)

    def cli(self, *args, code=0):
        result = subprocess.run([sys.executable, "-B", str(HERE / "install.py"), *args],
                                cwd=self.home, env=self.env, capture_output=True, text=True)
        self.assertEqual(result.returncode, code, result.stdout + result.stderr)
        return result.stdout + result.stderr

    def write(self, path, value):
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(json.dumps(value))

    def server(self):
        server = ThreadingHTTPServer(("127.0.0.1", 0), MemoryStub)
        server.events = []
        thread = threading.Thread(target=server.serve_forever, daemon=True)
        thread.start()
        self.addCleanup(server.server_close)
        self.addCleanup(thread.join, 2)
        self.addCleanup(server.shutdown)
        return server, f"http://127.0.0.1:{server.server_port}/api/agents/events"

    def test_read_only_and_consent(self):
        before = sorted(self.home.rglob("*"))
        self.cli("detect")
        self.cli("status")
        self.cli("preview", "--all")
        self.cli("install", "--all", "--dry-run")
        self.cli("install", "--all", "--non-interactive", code=2)
        self.assertEqual(before, sorted(self.home.rglob("*")))
        self.version("qwen", "9.0.0")
        self.cli("install", "--agent", "qwen", "--yes", code=1)
        self.assertFalse(self.qwen.exists())

    def test_migration_concurrency_and_uninstall(self):
        user = {"hooks": [{"type": "command", "command": "echo user"}]}
        self.write(self.qwen, {"hooks": {"Stop": [user]}, "private": "sentinel"})
        subprocess.run([sys.executable, str(HERE / "qwen-code/install.py"), "install",
                        "--capture-content"], env=self.env, check=True, capture_output=True)
        with ThreadPoolExecutor(max_workers=4) as pool:
            list(pool.map(lambda _: self.cli("install", "--agent", "qwen", "--yes"), range(4)))
        installed = json.loads(self.qwen.read_text())
        self.assertEqual(len(installed["hooks"]["Stop"]), 2)
        self.assertEqual(installed["hooks"]["Stop"][0], user)
        self.assertIn(str(self.runtime), installed["hooks"]["Stop"][1]["hooks"][0]["command"])
        self.assertFalse(json.loads(self.config.read_text()).get("capture_content", False))
        installed["hooks"]["Stop"].append({"hooks": [{"type": "command", "command": "echo later"}]})
        self.write(self.qwen, installed)
        self.cli("update", "--agent", "qwen", "--yes", "--capture-content")
        self.assertTrue(json.loads(self.config.read_text())["capture_content"])
        self.cli("uninstall", "--agent", "qwen", "--yes")
        result = json.loads(self.qwen.read_text())
        self.assertEqual(result["private"], "sentinel")
        self.assertEqual(result["hooks"]["Stop"], [user, installed["hooks"]["Stop"][-1]])
        for backup in self.config.parent.glob("backups/*"):
            self.assertEqual(backup.stat().st_mode & 0o777, 0o600)

    def test_conflicts_and_corruption(self):
        for path, body, agent in [
            (self.qwen, '{"hooks": ["safe-diagnostic-secret"', "qwen"),
            (self.claude, '{"hooks":{},"hooks":{}}', "claude"),
            (self.codex.with_name("config.toml"), "invalid = [", "codex"),
            (self.opencode, "export const Existing = () => {}", "opencode"),
        ]:
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text(body)
            out = self.cli("install", "--agent", agent, "--yes", code=1)
            self.assertNotIn("safe-diagnostic-secret", out)
            self.assertEqual(path.read_text(), body)
        self.assertFalse(self.config.exists())

    def test_modified_owned_group_refuses_uninstall(self):
        self.cli("install", "--agent", "claude", "--yes")
        data = json.loads(self.claude.read_text())
        data["hooks"]["Stop"][0]["hooks"].append({"type": "command", "command": "echo user"})
        self.write(self.claude, data)
        self.cli("uninstall", "--agent", "claude", "--yes", code=1)
        self.assertEqual(json.loads(self.claude.read_text()), data)

    def test_transaction_rolls_back(self):
        first, second = self.home / "first", self.home / "second"
        first.write_bytes(b"old")
        tx = install.Transaction()
        tx.add(first, b"old", b"new")
        tx.add(second, None, b"new")
        atomic_replace = install.replace

        def fail_second(path, data):
            if path == second:
                raise OSError("fixture failure")
            atomic_replace(path, data)

        with patch.object(install, "replace", side_effect=fail_second), self.assertRaises(OSError):
            tx.commit(self.home / "backups", first)
        self.assertEqual(first.read_bytes(), b"old")
        self.assertFalse(second.exists())

    def test_rollback_preserves_external_edit_and_restores_other_files(self):
        runtime = self.home / "runtime"
        target = self.home / "settings"
        manifest = self.home / "ownership"
        target.write_bytes(b"user settings")
        tx = install.Transaction()
        tx.add(runtime, None, b"reporter")
        tx.add(target, b"user settings", b"installed hooks")
        tx.add(manifest, None, b"ownership")
        atomic_replace = install.replace

        def fail_manifest(path, data):
            if path == manifest:
                target.write_bytes(b"concurrent user edit")
                raise OSError("fixture failure")
            atomic_replace(path, data)

        with patch.object(install, "replace", side_effect=fail_manifest):
            with self.assertRaisesRegex(install.Conflict, "rollback incomplete"):
                tx.commit(self.home / "backups", target)
        self.assertEqual(target.read_bytes(), b"concurrent user edit")
        self.assertFalse(runtime.exists())
        self.assertFalse(manifest.exists())

    def test_endpoint_and_offline_install(self):
        self.cli("install", "--agent", "qwen", "--yes", "--endpoint",
                 "http://127.0.0.1:8090/api/agents/events")
        self.assertIn(":8090/", self.config.read_text())
        prior = self.config.read_bytes()
        for target in ("http://user:pass@127.0.0.1/api/agents/events",
                       "http://127.0.0.1/api/agents/events?", "http://192.0.2.1/api/agents/events"):
            self.cli("update", "--agent", "qwen", "--yes", "--endpoint", target, code=1)
        self.assertEqual(self.config.read_bytes(), prior)
        with socket.socket() as offline:
            offline.bind(("127.0.0.1", 0))
            self.env["AMC_ENDPOINT"] = f"http://127.0.0.1:{offline.getsockname()[1]}/api/agents/events"
            out = self.cli("doctor", "--agent", "qwen", code=1)
        self.assertIn("CONFIGURED", out)
        self.assertIn("UNREACHABLE", out)

    def test_telemetry_end_to_end(self):
        server, url = self.server()
        self.cli("install", "--all", "--yes", "--endpoint", url)
        self.assertIn("REACHABLE", self.cli("doctor", "--all", "--test-event"))
        self.assertEqual([e["eventType"] for e in server.events],
                         ["SESSION_START", "TASK_START", "TASK_COMPLETE", "SESSION_END"])
        fixtures = json.loads((HERE / "fixtures/provider-child-hooks.json").read_text())
        for provider, path in [("qwen", self.qwen), ("claude", self.claude), ("codex", self.codex)]:
            hooks = json.loads(path.read_text())["hooks"]
            for event in ("SessionStart", "UserPromptSubmit", "SubagentStop", "Stop", "SessionEnd"):
                command = hooks[event][0]["hooks"][0]["command"]
                payload = fixtures[provider] if event == "SubagentStop" else {}
                subprocess.run(shlex.split(command), env=self.env, cwd=self.home, check=True,
                               input=json.dumps({**payload, "session_id": "parent", "cwd": str(self.home),
                                                 "hook_event_name": event, "prompt": "private prompt",
                                                 "last_assistant_message": "private response"}).encode())
        if shutil.which("node"):
            adapter = (self.runtime / "opencode.mjs").as_uri()
            subprocess.run(["node", "--input-type=module", "-e", f'''
              import {{ LeaderOSAMC }} from {json.dumps(adapter)};
              const child = {json.dumps(fixtures["opencode"])};
              const client = {{session: {{get: async ({{path}}) => ({{data: {{id: path.id, parentID: "parent"}}}})}}}};
              const hooks = await LeaderOSAMC({{ directory: process.cwd(), client }});
              await hooks.event({{event: {{type: "session.created", properties: {{info: {{id: "same-id"}}}}}}}});
              await hooks["chat.message"]({{sessionID: "same-id"}}, {{parts: [{{type:"text", text:"private prompt"}}]}});
              await hooks.event({{event: {{type:"session.idle", properties: {{sessionID:"same-id"}}}}}});
              await hooks.event({{event: {{type:"session.deleted", properties: {{info:{{id:"same-id"}}}}}}}});
              await hooks.event({{event: child}});
              await hooks["chat.message"]({{sessionID: "existing-child"}}, {{parts: []}});
            '''], env=self.env, cwd=self.home, check=True)
        opencode = bool(shutil.which("node"))
        deadline = time.monotonic() + 5
        while len(server.events) < 4 + 15 + (7 if opencode else 0) and time.monotonic() < deadline:
            time.sleep(0.05)
        sessions = {}
        for event in server.events[4:]:
            sessions.setdefault(event["sessionId"], []).append(event)
        self.assertEqual(len(sessions), 6 if opencode else 3)
        children = 0
        for events in sessions.values():
            self.assertEqual([e["sequence"] for e in events], list(range(1, len(events) + 1)))
            types = [e["eventType"] for e in events]
            if events[0]["payload"].get("sessionRole") == "CHILD":
                self.assertIn(types, [["SESSION_START"], ["SESSION_START", "TASK_START"]])
                children += 1
            elif events[0]["payload"]["agentType"] == "opencode":
                self.assertEqual(types, ["SESSION_START", "TASK_START", "TASK_STOPPED", "SESSION_END"])
            else:
                self.assertEqual(types, ["SESSION_START", "TASK_START", "SUBAGENT_ACTIVITY",
                                         "TASK_STOPPED", "SESSION_END"])
                self.assertEqual(events[2]["payload"]["phase"], "STOPPED")
                self.assertNotIn("private response", json.dumps(events))
                self.assertEqual(events[1]["runId"], events[2]["runId"])
                self.assertEqual(events[1]["runId"], events[3]["runId"])
        self.assertEqual(children, 2 if opencode else 0)
        self.cli("uninstall", "--all", "--yes")
        self.assertFalse(self.opencode.exists())
        self.assertFalse(self.codex.exists())


if __name__ == "__main__":
    unittest.main()
