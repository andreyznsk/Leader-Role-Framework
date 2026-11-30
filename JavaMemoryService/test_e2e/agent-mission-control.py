#!/usr/bin/env python3
"""AMC HTTP verification against a disposable local Memory + PostgreSQL instance."""
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timezone
import http.client
import json
import os
import sys
import time
from urllib.parse import urlencode, urlsplit
import uuid

BASE = urlsplit(os.environ.get("AMC_BASE", "http://127.0.0.1:18083"))
TOKEN = os.environ["AMC_TOKEN"]
PREFIX = os.environ.get("AMC_TEST_ID", "amc-e2e-" + uuid.uuid4().hex)
PATH = "/api/agents"


def request(path, expected=200, *, method="GET", body=None, raw=None, auth=False, headers=None):
    connection = http.client.HTTPConnection(BASE.hostname, BASE.port, timeout=5)
    outgoing = dict(headers or {})
    if auth:
        outgoing["Authorization"] = "Bearer " + TOKEN
    if body is not None or raw is not None:
        outgoing["Content-Type"] = "application/json"
    try:
        data = json.dumps(body).encode() if body is not None else raw
        connection.request(method, path, data, outgoing, encode_chunked=not isinstance(data, (bytes, type(None))))
        response = connection.getresponse()
        content = response.read()
        assert response.status == expected, (path, expected, response.status, content[:300])
        if content and "application/json" in response.headers.get("Content-Type", ""):
            return json.loads(content)
        return content
    finally:
        connection.close()


def event(index, sequence, kind, payload=None, run=True, suffix=""):
    result = {
        "schemaVersion": 1, "eventId": f"{PREFIX}:{index}:{sequence}{suffix}", "eventType": kind,
        "sessionId": f"{PREFIX}:s:{index}", "sequence": sequence,
        "timestamp": datetime.now(timezone.utc).isoformat(), "payload": payload or {},
    }
    if run:
        result["runId"] = run_id(index)
    return result


def run_id(index):
    return f"{PREFIX}:r:{index}"


def send(body, expected=200, auth=True):
    return request(PATH + "/events", expected, method="POST", body=body, auth=auth)


def start(index):
    return event(index, 1, "SESSION_START", {
        "agentType": "fixture", "project": PREFIX, "workspaceId": "fixture-workspace",
        "branch": "fixture", "heartbeatSupported": index == 0,
    }, run=False)


def detail(index):
    return request(PATH + "/runs/" + run_id(index))


def review(index):
    return request(PATH + "/runs/" + run_id(index) + "/acknowledge", 204,
                   method="POST", headers={"Origin": f"{BASE.scheme}://{BASE.netloc}"})


def exercise():
    print("Fixture marker:", PREFIX, flush=True)
    initial = start(0)
    send(initial, 401, auth=False)
    send({**initial, "schemaVersion": 2}, 400)
    send({**initial, "timestamp": "2026-11-28T10:15:00"}, 400)
    request(PATH + "/events", 413, method="POST", raw=b" " * 65537, auth=True)
    request(PATH + "/events", 413, method="POST", raw=iter([b" " * 33000, b" " * 33000]), auth=True)
    request(PATH + "/runs", 403, headers={"Host": "example.invalid"})
    request(PATH + "/runs", 403, headers={"Origin": "https://example.invalid"})
    request(PATH + "/runs", 403, headers={"X-Forwarded-For": "203.0.113.1"})
    request("/ui/agents", 403, headers={"Sec-Fetch-Site": "cross-site"})

    with ThreadPoolExecutor(max_workers=8) as pool:
        list(pool.map(send, [initial, initial, initial, *(start(i) for i in range(1, 5))]))
    assert send({**initial, "payload": {**initial["payload"], "agentType": "other"}}, 409)["code"] == "EVENT_ID_CONFLICT"
    assert send(start(1) | {"eventId": initial["eventId"]}, 409)["code"] == "EVENT_ID_CONFLICT"
    gap = event(0, 3, "TASK_PROGRESS", {"lastActivity": "Starting build"})
    assert send(gap, 409) == {"code": "SEQUENCE_GAP", "expectedSequence": 2}
    task_starts = [event(i, 2, "TASK_START", {"prompt": f"Fixture {i} <img src=x onerror=alert(1)>"})
                   for i in range(5)]
    with ThreadPoolExecutor(max_workers=5) as pool:
        list(pool.map(send, task_starts))
    send(gap)
    send(gap)
    assert send(event(0, 3, "TASK_PROGRESS", {"lastActivity": "Competing event"}, suffix="-other"),
                409)["code"] == "SEQUENCE_CONFLICT"
    query = urlencode({"project": PREFIX, "agent": "fixture", "status": "RUNNING", "size": 2})
    listing = request(PATH + "/runs?" + query)
    assert listing["hasMore"] and len(listing["items"]) == 2
    assert len(request(PATH + "/runs?" + query + "&page=2")["items"]) == 1
    assert detail(1)["connectivity"] == "UNKNOWN"
    if os.environ.get("AMC_SHORT_HEARTBEAT_TTL") == "1":
        time.sleep(2.2)
        assert detail(0)["connectivity"] == "STALE"
    send(event(0, 4, "HEARTBEAT", run=False))
    assert detail(0)["connectivity"] == "CONNECTED"
    before = request("/api/ui/badges")["counts"]["actionableAgents"]
    send(event(0, 5, "ACTION_REQUIRED", {"question": "Which profile?", "nextAction": "Choose profile"}))
    assert detail(0)["status"] == "WAITING"
    assert request("/api/ui/badges")["counts"]["actionableAgents"] == before + 1
    request(PATH + "/runs/" + run_id(0) + "/acknowledge", 403, method="POST")
    review(0)
    first_ack = detail(0)["acknowledgedAt"]
    review(0)
    assert detail(0)["acknowledgedAt"] == first_ack and detail(0)["status"] == "WAITING"
    assert request("/api/ui/badges")["counts"]["actionableAgents"] == before
    send(event(0, 6, "TASK_RESUME", {"followUp": "Use local profile"}))
    assert detail(0)["status"] == "RUNNING" and detail(0)["acknowledgedAt"] is None
    send(event(0, 7, "TASK_COMPLETE", {"summary": "Build passed", "resumeContext": "Continue with integration"}))
    send(event(0, 8, "TASK_PROGRESS", {"lastActivity": "Late observation"}))
    send(event(1, 3, "TASK_FAILED", {"summary": "Build failed"}))
    send(event(2, 3, "TASK_STOPPED"))
    send(event(3, 3, "SESSION_END", run=False))
    send(event(4, 3, "TASK_CANCELLED"))
    assert [detail(i)["status"] for i in range(5)] == ["COMPLETED", "FAILED", "STOPPED", "INTERRUPTED", "CANCELLED"]
    assert detail(2)["summary"] is None
    timeline = request(PATH + "/runs/" + run_id(0) + "/events")["items"]
    assert [entry["sequence"] for entry in timeline] == [1, 2, 3, 5, 6, 7, 8]
    assert detail(0)["initialPrompt"] == task_starts[0]["payload"]["prompt"]
    assert b"Agents" in request("/ui/agents")
    for route in ("/ui/today", "/ui/intake", "/ui/agent-workspace"):
        request(route)
    print("PASS: HTTP, concurrent sessions, lifecycle, security, timeline, legacy UI")


def after_restart():
    assert [detail(i)["status"] for i in range(5)] == ["COMPLETED", "FAILED", "STOPPED", "INTERRUPTED", "CANCELLED"]
    assert request(PATH + "/runs/" + run_id(0) + "/events")["items"][-1]["sequence"] == 8
    print("PASS: persisted run states and timeline after Memory restart")


if __name__ == "__main__":
    if sys.argv[1:] == ["--after-restart"]:
        if "AMC_TEST_ID" not in os.environ:
            raise SystemExit("Set AMC_TEST_ID to the original fixture marker")
        after_restart()
    else:
        exercise()
