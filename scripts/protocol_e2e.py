"""Run phases around real container restarts; no direct access to the state files."""

import json
import os
import sys
import time

import httpx

BASE = os.getenv("BASE_URL", "http://127.0.0.1:8000")
PAYLOAD = {"reservationId": "R-RESTART-E2E", "guest": "restart@example.test"}


def state(client):
    response = client.get("/demo/state")
    response.raise_for_status()
    return response.json()


def wait(client, condition, timeout=25):
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        current = state(client)
        if condition(current):
            return current
        time.sleep(0.1)
    raise AssertionError("Timed out waiting for expected state")


def booking(current):
    return next(b for b in current["bookings"] if b["reservationId"] == PAYLOAD["reservationId"])


with httpx.Client(base_url=BASE, timeout=5, trust_env=False) as client:
    phase = sys.argv[1]
    if phase == "prepare":
        client.patch("/demo/guest", json={"online": False}).raise_for_status()
        response = client.post("/bookings", json=PAYLOAD)
        assert response.status_code == 201
        assert "confirmationCode" not in response.json()
        current = wait(client, lambda s: s["delivery"]["paused"] and s["delivery"]["parked"] == 1)
        time.sleep(4.3)
        current = state(client)
        assert booking(current)["attempts"] == 0
        assert not current["guest"]["inbox"]
        assert booking(current)["status"] == "PENDING"
    elif phase == "lost-ack":
        current = state(client)
        original = booking(current)
        assert original["status"] == "PENDING" and original["attempts"] == 0
        client.patch("/demo/guest", json={"online": True, "dropNextAck": True}).raise_for_status()
        current = wait(client, lambda s: s["guest"]["prepared"] == 1)
        assert booking(current)["status"] == "PENDING"
        assert not current["guest"]["inbox"]
        assert booking(current)["attempts"] > original["attempts"]
    elif phase == "finish":
        current = wait(client, lambda s: booking(s)["status"] == "ACKED")
        assert len(current["guest"]["inbox"]) == 1
        code = current["guest"]["inbox"][0]["confirmationCode"]
        assert client.get("/" + code).json()["reservationId"] == PAYLOAD["reservationId"]
        repeated = client.post("/bookings", json=PAYLOAD)
        assert repeated.status_code == 200
        assert repeated.json()["deliveryId"] == booking(current)["deliveryId"]
        assert (
            client.post("/bookings", json={**PAYLOAD, "guest": "other@example.test"}).status_code
            == 409
        )
        attempts = booking(current)["attempts"]
        time.sleep(4.3)
        assert booking(state(client))["attempts"] == attempts
        assert len(state(client)["guest"]["inbox"]) == 1
    else:
        raise ValueError("Unknown phase")
    print(json.dumps({"phase": phase, "result": "PASS", "booking": booking(state(client))}))
