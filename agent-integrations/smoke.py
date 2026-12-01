#!/usr/bin/env python3
"""Exercise native Qwen and Claude hooks with a synthetic loopback model."""
import argparse
from http.server import ThreadingHTTPServer
import json
import os
from pathlib import Path
import shutil
import subprocess
import tempfile
import threading
import time
from urllib.request import urlopen

from test_installer import MemoryStub

HERE = Path(__file__).resolve().parent


class Model(MemoryStub):
    def do_POST(self):
        if self.path == "/api/agents/events":
            return super().do_POST()
        if self.path.split("?")[0] not in {"/v1/messages", "/v1/chat/completions"}:
            return self.send_error(404)
        body = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
        self.send_response(200)
        self.send_header("Content-Type", "text/event-stream")
        self.end_headers()
        if self.path.startswith("/v1/messages"):
            self.anthropic(body["model"])
        else:
            self.openai(body["model"])

    def anthropic(self, model):
        message = dict(id="msg_fixture", type="message", role="assistant", model=model, content=[],
                       stop_reason=None, stop_sequence=None, usage={"input_tokens": 1, "output_tokens": 0})
        stream = [
            ("message_start", {"message": message}),
            ("content_block_start", {"index": 0, "content_block": {"type": "text", "text": ""}}),
            ("content_block_delta", {"index": 0, "delta": {"type": "text_delta", "text": "Synthetic answer"}}),
            ("content_block_stop", {"index": 0}),
            ("message_delta", {"delta": {"stop_reason": "end_turn", "stop_sequence": None},
                               "usage": {"output_tokens": 1}}),
            ("message_stop", {}),
        ]
        for name, fields in stream:
            self.wfile.write(f"event: {name}\ndata: {json.dumps(dict(type=name, **fields))}\n\n".encode())

    def openai(self, model):
        for delta, reason in [({"role": "assistant", "content": "Synthetic answer"}, None), ({}, "stop")]:
            chunk = dict(id="chatcmpl-fixture", object="chat.completion.chunk", created=int(time.time()),
                         model=model, choices=[{"index": 0, "delta": delta, "finish_reason": reason}])
            self.wfile.write(f"data: {json.dumps(chunk)}\n\n".encode())
        self.wfile.write(b"data: [DONE]\n\n")


def verify(server, destination, project, provider, agent_type):
    deadline = time.monotonic() + 10
    while time.monotonic() < deadline:
        if destination:
            with urlopen(f"{destination}/api/agents/runs?agent={agent_type}", timeout=3) as response:
                matches = [run for run in json.load(response)["items"] if run["project"] == project]
            if matches and matches[0]["status"] == "STOPPED":
                assert matches[0]["summary"] in ("", None), matches[0]
                return
        else:
            events = [e for e in server.events if e["sessionId"].startswith(provider + ":")]
            if len(events) >= 3:
                assert [e["eventType"] for e in events[:3]] == [
                    "SESSION_START", "TASK_START", "TASK_STOPPED"]
                assert all(not e["payload"] for e in events[1:3])
                return
        time.sleep(0.1)
    raise AssertionError(f"{provider}: native STOPPED event was not delivered")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--qwen", default=shutil.which("qwen"), help="path to Qwen 0.29.1 executable")
    parser.add_argument("--memory", help="base URL of a disposable local Memory instance")
    args = parser.parse_args()
    if not args.qwen or not shutil.which("claude"):
        parser.error("Qwen 0.29.1 and Claude Code 2.1.220 are required")

    with tempfile.TemporaryDirectory(prefix="amc-native-") as directory, \
            ThreadingHTTPServer(("127.0.0.1", 0), Model) as server:
        server.events = []
        thread = threading.Thread(target=server.serve_forever, daemon=True)
        thread.start()
        try:
            home = Path(directory)
            bin_dir = home / "bin"
            bin_dir.mkdir()
            (bin_dir / "qwen").symlink_to(Path(args.qwen).resolve())
            project = home / home.name
            project.mkdir()
            base = f"http://127.0.0.1:{server.server_port}"
            env = {
                "HOME": directory, "PATH": str(bin_dir) + os.pathsep + os.environ["PATH"],
                "OPENAI_API_KEY": "synthetic", "ANTHROPIC_API_KEY": "synthetic", "ANTHROPIC_BASE_URL": base,
                "CLAUDE_CODE_DISABLE_NONESSENTIAL_TRAFFIC": "1", "QWEN_CODE_DISABLE_AUTO_UPDATE": "true",
                "QWEN_CODE_SYSTEM_SETTINGS_PATH": str(home / "no-system-settings.json"),
                "CI": "1",
            }
            endpoint = (args.memory or base) + "/api/agents/events"
            subprocess.run([str(HERE / "install.sh"), "install", "--agent", "qwen", "--agent", "claude",
                            "--non-interactive", "--yes", "--endpoint", endpoint], cwd=project, env=env, check=True)
            settings = home / ".qwen/settings.json"
            configured = json.loads(settings.read_text())
            configured.update({
                "security": {"auth": {"selectedType": "openai"}},
                "model": {"name": "fixture"},
                "modelProviders": {"openai": [{"id": "fixture", "baseUrl": base + "/v1",
                                               "envKey": "OPENAI_API_KEY"}]},
                "general": {"enableAutoUpdate": False},
            })
            settings.write_text(json.dumps(configured))
            for provider, agent, flags in [("qwen", "qwen-code", []),
                                            ("claude", "claude-code", ["--model", "claude-sonnet-4-6"])]:
                subprocess.run([provider, "-p", "Synthetic AMC smoke", *flags], cwd=project, env=env,
                               stdin=subprocess.DEVNULL, check=True, timeout=35)
                verify(server, args.memory, project.name, provider, agent)
                print(f"{provider}: PASS (native hooks, metadata-only, STOPPED)")
        finally:
            server.shutdown()
            thread.join()


if __name__ == "__main__":
    main()
