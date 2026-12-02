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
PREFIX = os.environ.get("AMC_TEST_ID", "amc-e2e-" + uuid.uuid4().hex)
PATH = "/api/agents"


def request(path, expected=200, *, method="GET", body=None, raw=None, auth=False, headers=None):
    connection = http.client.HTTPConnection(BASE.hostname, BASE.port, timeout=5)
    outgoing = dict(headers or {})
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
    send(initial, 200, auth=False)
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


def design():
    """The clear endpoints affect the entire disposable database."""
    origin = {"Origin": f"{BASE.scheme}://{BASE.netloc}"}

    def post_clear(suffix, expected=200, headers=origin):
        return request(PATH + "/clear/" + suffix, expected, method="POST", headers=headers)

    def amc_counts():
        return request(PATH + "/counts?amc=true")

    def listing(page=0, **params):
        query = urlencode({"amc": "true", "agent": PREFIX, "page": page, "size": 2} | params)
        return request(PATH + "/runs?" + query)

    baseline = amc_counts()
    statuses = ["TASK_COMPLETE", "TASK_FAILED", "TASK_STOPPED", "SESSION_END", "TASK_CANCELLED"]
    for index in range(10, 19):
        frame = start(index)
        frame["payload"].update(agentType=PREFIX, workspaceId=f"{PREFIX}:workspace:{index % 3}",
                                project=PREFIX + ("-Z" if index % 3 == 2 else "-A"))
        if index == 18:
            frame["payload"]["sessionRole"] = "CHILD"
        elif index == 10:
            frame["payload"]["sessionRole"] = "ROOT"
        send(frame)
        send(event(index, 2, "TASK_START") | {"timestamp": "2026-12-02T00:00:00Z"})
    send(event(15, 3, "SUBAGENT_ACTIVITY", {"phase": "STOPPED"}))
    assert detail(15)["status"] == "RUNNING"
    assert request(PATH + "/runs/" + run_id(15) + "/events")["items"][-1]["eventType"] == "SUBAGENT_ACTIVITY"
    assert amc_counts()["running"] == baseline["running"] + 8
    assert request(PATH + "/counts")["running"] >= baseline["running"] + 9
    assert detail(18)["status"] == "RUNNING"
    assert run_id(15) in [row["runId"] for row in listing(2, sort="startedAt", direction="asc")["items"]]

    for index, status in enumerate(statuses, 10):
        send(event(index, 3, status, {"summary": "Result"} if index in (10, 11) else None, run=index != 13))
    send(event(17, 3, "ACTION_REQUIRED", {"question": "Continue?"}))
    send(event(18, 3, "TASK_FAILED", {"summary": "Child result"}))
    review(10)
    reviewed = detail(10)["acknowledgedAt"]
    counts = amc_counts()
    assert counts["errors"] == baseline["errors"] + 2
    assert counts["waiting"] == baseline["waiting"] + 1
    assert request("/api/ui/badges")["counts"]["actionableAgents"] == counts["actionable"]
    expected_ids = {run_id(index) for index in range(10, 18)}
    for field in ("project", "agent", "status", "startedAt", "updatedAt"):
        for direction in ("asc", "desc"):
            pages = [listing(page, sort=field, direction=direction) for page in range(4)]
            items = [row for page in pages for row in page["items"]]
            assert {row["runId"] for row in items} == expected_ids
            key = {"agent": "agentType"}.get(field, field)
            # Sort by run ID first so equal values preserve the same tie-break in both directions.
            expected = sorted(sorted(items, key=lambda row: row["runId"]), key=lambda row: row[key],
                              reverse=direction == "desc")
            assert items == expected and not pages[-1]["hasMore"], (field, direction)
    assert len(listing(status="FAILED")["items"]) == 1
    request(PATH + "/runs?sort=unsupported", 400)
    request(PATH + "/runs?direction=unsupported", 400)
    groups = [listing(page, grouped="true", size=1, sort="project", direction="asc") for page in range(3)]
    group_items = [page["items"][0] for page in groups]
    assert len({group["key"] for group in group_items}) == 3
    assert len({group["project"] for group in group_items}) == 2
    assert {row["runId"] for group in group_items for row in group["runs"]} == expected_ids
    assert listing(grouped="true", size=1, sort="project", direction="desc")["items"][0]["key"] == group_items[-1]["key"]
    for group in listing(grouped="true", size=3, sort="status", direction="asc")["items"]:
        assert [row["status"] for row in group["runs"]] == sorted(row["status"] for row in group["runs"])

    post_clear("preview", 403, {})
    post_clear("preview", 403, {"Origin": "https://foreign.invalid"})
    preview = post_clear("preview")
    assert preview["count"] >= 5
    send(event(16, 3, "TASK_COMPLETE", {"summary": "Finished after preview"}))
    post_clear(preview["snapshotId"], 403, origin | {"Sec-Fetch-Site": "cross-site"})
    with ThreadPoolExecutor(max_workers=2) as pool:
        confirmations = list(pool.map(post_clear, [preview["snapshotId"]] * 2))
    assert confirmations == [{"hiddenCount": preview["count"]}] * 2
    assert post_clear(preview["snapshotId"]) == confirmations[0]
    remaining = listing(size=10)["items"]
    assert {row["runId"] for row in remaining} == {run_id(index) for index in range(15, 18)}
    assert detail(10)["acknowledgedAt"] == reviewed
    assert detail(10)["status"] == "COMPLETED"
    assert request(PATH + "/runs/" + run_id(10) + "/events")["items"][-1]["eventType"] == "TASK_COMPLETE"
    assert request("/api/ui/badges")["counts"]["actionableAgents"] == amc_counts()["actionable"]
    assert run_id(10) in {row["runId"] for row in request(PATH + "/runs?agent=" + PREFIX)["items"]}
    print("PASS: AMC snapshot, concurrent confirmation, history, child telemetry, sorting and group pages")


def after_restart():
    assert [detail(i)["status"] for i in range(5)] == ["COMPLETED", "FAILED", "STOPPED", "INTERRUPTED", "CANCELLED"]
    assert request(PATH + "/runs/" + run_id(0) + "/events")["items"][-1]["sequence"] == 8
    print("PASS: persisted run states and timeline after Memory restart")


if __name__ == "__main__":
    if sys.argv[1:] == ["--after-restart"]:
        if "AMC_TEST_ID" not in os.environ:
            raise SystemExit("Set AMC_TEST_ID to the original fixture marker")
        after_restart()
    elif sys.argv[1:] == ["--design"]:
        design()
    elif sys.argv[1:] == ["--design-after-restart"]:
        assert detail(10)["acknowledgedAt"] and detail(10)["status"] == "COMPLETED"
        visible = request(PATH + "/runs?" + urlencode({"amc": "true", "agent": PREFIX}))["items"]
        assert {row["runId"] for row in visible} == {run_id(i) for i in range(15, 18)}
        print("PASS: AMC visibility and review persisted after Memory restart")
    else:
        exercise()
