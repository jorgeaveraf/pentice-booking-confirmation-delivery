"""Docker restart proof: private lost ACK, changed contact, one visible SMS copy."""

import json
import os
import sys
import time

import httpx

BASE = os.getenv("BASE_URL", "http://127.0.0.1:8000")
IDENTITY = "R-CONTACT-RESTART"


def current(client):
    state = (
        client.get(
            "/demo/state", params={"reservationId": IDENTITY, "limit": 1, "matchReceipts": "true"}
        )
        .raise_for_status()
        .json()
    )
    return state, state["bookings"][0]


def wait(client, predicate):
    until = time.monotonic() + 20
    while time.monotonic() < until:
        value = current(client)
        if predicate(*value):
            return value
        time.sleep(0.05)
    raise AssertionError("Contact protocol state did not settle")


with httpx.Client(base_url=BASE, timeout=5) as client:
    phase = sys.argv[1]
    if phase == "prepare":
        client.patch("/demo/guest", json={"online": False}).raise_for_status()
        client.post(
            "/bookings",
            json={"reservationId": IDENTITY, "guest": "old@example.test", "channel": "EMAIL"},
        ).raise_for_status()
        changed = (
            client.patch(
                f"/bookings/{IDENTITY}/contact",
                json={"guest": "+15555550126", "channel": "SMS", "expectedVersion": 1},
            )
            .raise_for_status()
            .json()
        )
        assert changed["contactVersion"] == 2
        state, booking = current(client)
        assert not state["guest"]["inbox"]
    elif phase == "lost":
        state, booking = current(client)
        assert booking["channel"] == "SMS" and booking["contactVersion"] == 2
        client.patch("/demo/guest", json={"online": True, "dropNextAck": True}).raise_for_status()
        state, booking = wait(
            client, lambda state, b: state["guest"]["prepared"] >= 1 and b["attempts"] > 0
        )
        assert booking["status"] == "PENDING" and not state["guest"]["inbox"]
        client.patch("/demo/guest", json={"online": False}).raise_for_status()
        changed = (
            client.patch(
                f"/bookings/{IDENTITY}/contact",
                json={"guest": "latest@example.test", "channel": "EMAIL", "expectedVersion": 2},
            )
            .raise_for_status()
            .json()
        )
        assert changed["contactVersion"] == 3
    elif phase == "finish":
        state, booking = current(client)
        assert booking["contactVersion"] == 3 and booking["status"] == "PENDING"
        assert not state["guest"]["inbox"]
        client.patch("/demo/guest", json={"online": True}).raise_for_status()
        state, booking = wait(client, lambda state, b: b["status"] == "ACKED")
        assert len(state["guest"]["inbox"]) == 1
        receipt = state["guest"]["inbox"][0]
        assert receipt["guest"] == "latest@example.test" and receipt["channel"] == "EMAIL"
        assert receipt["contactVersion"] == 3 and receipt["deliveryId"] == booking["deliveryId"]
        assert (
            client.get("/" + receipt["confirmationCode"]).raise_for_status().json()["reservationId"]
            == IDENTITY
        )
        assert (
            client.patch(
                f"/bookings/{IDENTITY}/contact",
                json={"guest": "+15555550127", "channel": "SMS", "expectedVersion": 3},
            ).status_code
            == 409
        )
        time.sleep(0.2)
        assert len(current(client)[0]["guest"]["inbox"]) == 1
    else:
        raise AssertionError("Unknown phase")
    print(json.dumps({"phase": "contact-" + phase, "result": "PASS", "reservation": IDENTITY}))
