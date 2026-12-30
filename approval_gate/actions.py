"""Closed set of actions. No caller-supplied tool names or display summaries."""

import json
import re
from dataclasses import asdict, dataclass


def identifier(value: str) -> str:
    if type(value) is not str or not re.fullmatch(r"[a-zA-Z0-9][a-zA-Z0-9_.-]{0,63}", value):
        raise ValueError("expected an ASCII identifier of 1 to 64 characters")
    return value


def _positive(value: int) -> None:
    if type(value) is not int or not 1 <= value < 2**63:
        raise ValueError("expected a positive signed 64-bit integer")


@dataclass(frozen=True, slots=True)
class Principal:
    organization: str
    user: str

    def __post_init__(self) -> None:
        identifier(self.organization)
        identifier(self.user)


@dataclass(frozen=True, slots=True)
class Payment:
    """A transfer from the organization's fictional EUR account."""

    payee: str
    eur_cents: int

    def __post_init__(self) -> None:
        identifier(self.payee)
        _positive(self.eur_cents)


@dataclass(frozen=True, slots=True)
class Delete:
    record: str
    revision: int

    def __post_init__(self) -> None:
        identifier(self.record)
        _positive(self.revision)


@dataclass(frozen=True, slots=True)
class Email:
    """One local mailbox, a plain subject and a plain-text message."""

    recipient: str
    subject: str
    body: str

    def __post_init__(self) -> None:
        if type(self.recipient) is not str or not re.fullmatch(
            r"[a-zA-Z0-9_.+-]{1,64}@[a-zA-Z0-9.-]{1,128}", self.recipient
        ):
            raise ValueError("expected one simple mailbox address")
        for value, limit in ((self.subject, 160), (self.body, 4096)):
            if type(value) is not str or not value.strip() or len(value) > limit:
                raise ValueError(f"expected nonblank text up to {limit} characters")
            # Leave line breaks to the body. Reject controls and invisible format codes.
            if not value.replace("\n", " ").isprintable():
                raise ValueError("unsupported control or formatting character")
        if "\n" in self.subject:
            raise ValueError("subject must fit on one line")


type Action = Payment | Delete | Email
KINDS: dict[str, type[Action]] = {"payment": Payment, "delete": Delete, "email": Email}


def encode(action: Action) -> tuple[str, str]:
    for kind, cls in KINDS.items():
        if type(action) is cls:
            # Snapshot and validate even if a caller bypassed the frozen constructor.
            fields = asdict(action)
            cls(**fields)
            return kind, json.dumps(fields, sort_keys=True, separators=(",", ":"))
    raise TypeError("unknown action")


def decode(kind: str, payload: str) -> Action:
    action = KINDS[kind](**json.loads(payload))
    if encode(action) != (kind, payload):
        raise ValueError("invalid stored action")
    return action
