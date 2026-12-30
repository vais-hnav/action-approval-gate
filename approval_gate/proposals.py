"""Convert untrusted instructions to typed proposals. Never approve or execute."""

import json

from ._model import ModelError, complete
from .actions import KINDS, Action, Principal, identifier
from .gate import Gate

_FIELDS = {
    "payment": "payee account ID (string), amount in euro cents (integer)",
    "delete": "record ID (string), exact revision number (integer)",
    "email": "recipient address (string), subject (string), verbatim message body (string)",
}


def extract_action(kind: str, instruction: str, *, allow_hosted: bool = False) -> Action:
    """The host chooses the kind. The model may only propose field values."""
    if kind not in _FIELDS or not isinstance(instruction, str) or not instruction.strip():
        raise ValueError("expected an action kind and instruction")
    raw = complete(
        f"Extract a single {kind} proposal. Return only a JSON array with these values "
        f"in order: {_FIELDS[kind]}. No markdown. Use [] if any value is missing, "
        "ambiguous or incompatible. Do not invent values or carry out any operation. "
        "Input: " + json.dumps(instruction),
        allow_hosted=allow_hosted,
    )
    try:
        values = json.loads(raw)
        if not isinstance(values, list):
            raise ValueError
        return KINDS[kind](*values)
    except (ValueError, TypeError, RecursionError):
        raise ModelError("Missing or invalid proposal. Nothing submitted.") from None


def propose_from_text(
    gate: Gate,
    who: Principal,
    key: str,
    kind: str,
    instruction: str,
    *,
    allow_hosted: bool = False,
) -> str:
    """Return a request ID for the separate human review channel."""
    identifier(key)
    gate.require_request(who, kind)
    action = extract_action(kind, instruction, allow_hosted=allow_hosted)
    return gate.propose(who, key, action)
