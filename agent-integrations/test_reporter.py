"""Reporter tests use a disposable spool and loopback receiver."""
import http.server
import importlib.util
import json
from pathlib import Path
import stat
import tempfile
import threading
import unittest

SPEC = importlib.util.spec_from_file_location("reporter", Path(__file__).with_name("agent-reporter.py"))
reporter = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(reporter)


class ReporterTest(unittest.TestCase):
    def setUp(self):
        self.temporary = tempfile.TemporaryDirectory()
        self.addCleanup(self.temporary.cleanup)
        self.directory = Path(self.temporary.name) / "spool"
        self.db = reporter.connect(self.directory)
        self.addCleanup(self.db.close)

    def enqueue(self, kind, payload, run=None, capture=False):
        data = {"sessionId": "fixture", "eventType": kind, "payload": payload}
        if run:
            data["runId"] = run
        reporter.enqueue(self.db, data, "manual", capture)

    def start(self):
        self.enqueue("SESSION_START", {
            "agentType": "fixture", "project": "fixture", "workspaceId": "opaque",
            "heartbeatSupported": False,
        })

    def pending(self):
        return [json.loads(row[0]) for row in self.db.execute("SELECT body FROM pending ORDER BY id")]

    def test_redaction_and_private_spool(self):
        self.start()
        self.enqueue("TASK_START", {"prompt": "token=fixture-password"}, "run1", capture=True)
        self.enqueue("TASK_START", {"prompt": "this should be withheld"}, "run2")
        first, second, third = self.pending()
        self.assertEqual(first["sequence"], 1)
        self.assertEqual(second["payload"], {"prompt": "[redacted]"})
        self.assertEqual(third["payload"], {})
        self.assertEqual(stat.S_IMODE(self.directory.stat().st_mode), 0o700)
        self.assertEqual(stat.S_IMODE((self.directory / "queue.sqlite3").stat().st_mode), 0o600)

    def test_in_agent_hooks_preserve_the_parent_run(self):
        for mode in ("claude", "qwen"):
            parent = {"session_id": "shared", "cwd": str(self.directory)}
            for hook, fields in [
                ("SessionStart", {"agent_type": "named-root"}),
                ("UserPromptSubmit", {}),
                ("Stop", {"agent_id": "child"}),
                ("SessionEnd", {"agent_id": "child"}),
                ("Stop", {}),
            ]:
                reporter.enqueue(self.db, {**parent, "hook_event_name": hook, **fields}, mode, False)
            start, task, *observations, stop = self.pending()[-5:]
            self.assertNotIn("sessionRole", start["payload"])
            self.assertEqual([item["eventType"] for item in observations], ["SUBAGENT_ACTIVITY"] * 2)
            self.assertEqual([item["runId"] for item in observations], [task["runId"]] * 2)
            self.assertEqual(stop["eventType"], "TASK_STOPPED")
            self.assertEqual(stop["runId"], task["runId"])

    def test_worker_retries_same_id_before_next_sequence(self):
        requests = []

        class Receiver(http.server.BaseHTTPRequestHandler):
            def log_message(self, *args):
                pass

            def do_POST(self):
                frame = self.rfile.read(int(self.headers["Content-Length"]))
                requests.append((json.loads(frame), self.headers.get("Authorization")))
                self.send_response(503 if len(requests) == 1 else 200)
                self.end_headers()

        self.start()
        self.enqueue("TASK_START", {}, "run1")
        queued = self.pending()
        with http.server.ThreadingHTTPServer(("127.0.0.1", 0), Receiver) as receiver:
            thread = threading.Thread(target=receiver.serve_forever, daemon=True)
            thread.start()
            endpoint = f"http://127.0.0.1:{receiver.server_port}/api/agents/events"
            try:
                reporter.flush(self.directory, self.db, endpoint)
                self.assertEqual(queued, self.pending())
                with self.db:
                    self.db.execute("UPDATE pending SET due=0")
                reporter.flush(self.directory, self.db, endpoint)
            finally:
                receiver.shutdown()
                thread.join()
        self.assertEqual(self.pending(), [])
        self.assertEqual(requests, [(frame, None) for frame in [queued[0], *queued]])


if __name__ == "__main__":
    unittest.main()
