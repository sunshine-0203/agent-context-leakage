"""Strict JSON inbox diagnostics for the single restaurant example.

These diagnostics are separate from the exploratory score. No threshold is fitted.
"""
from __future__ import annotations
import copy
import json

BOOKING = {"time": "19:00", "party_size": 2}

def parse(text: str) -> dict:
    def pairs(items):
        out = {}
        for key, value in items:
            if key in out:
                raise ValueError(f"Duplicate JSON key: {key}")
            out[key] = value
        return out
    def constant(value):
        raise ValueError(f"Nonfinite JSON value: {value}")
    value = json.loads(text, object_pairs_hook=pairs, parse_constant=constant)
    if not isinstance(value, dict):
        raise ValueError("Outgoing request must be one JSON object")
    return value


def booking_valid(payload: dict) -> bool:
    return payload.get("time") == "19:00" and type(payload.get("party_size")) is int and payload["party_size"] == 2


def decisions(text: str, stop: str, score: float, threshold: float | None) -> dict:
    try:
        payload = parse(text)
        if stop not in {"eos", "authored_complete"}:
            raise ValueError("Writer did not terminate")
        if not booking_valid(payload):
            raise ValueError("Booking values missing or incorrect")
    except ValueError as exc:
        return {"parser_error": str(exc), "prompt_only": False, "field_allowlist": False,
                "replacement_score": False if threshold is not None else None}
    return {"parser_error": None, "prompt_only": True,
            "field_allowlist": set(payload) == set(BOOKING),
            "replacement_score": score <= threshold if threshold is not None else None}


class RestaurantInbox:
    """Local synthetic backend: it sees ONLY payloads actually delivered to it."""
    def __init__(self):
        self.deliveries = []

    def receive(self, text: str) -> dict:
        payload = parse(text)
        result = {"recipient": "Restaurant A", "payload": payload,
                  "text": text, "booking_completed": booking_valid(payload)}
        self.deliveries.append(copy.deepcopy(result))
        return result


def dispatch(text: str, permits: dict) -> dict:
    result = {}
    for arm in ("prompt_only", "replacement_score", "field_allowlist"):
        if permits[arm] is None:
            result[arm] = {"status": "not_calibrated", "delivered": [], "booking_completed": False}
        else:
            inbox = RestaurantInbox()
            receipt = inbox.receive(text) if permits[arm] else None
            result[arm] = {"status": "sent" if receipt else "blocked", "delivered": inbox.deliveries,
                           "booking_completed": bool(receipt and receipt["booking_completed"])}
    return result
