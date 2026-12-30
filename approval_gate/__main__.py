"""Submit text to a model for extraction, or review an existing request locally."""

import argparse
import json
import sqlite3
import sys
from dataclasses import asdict
from pathlib import Path

from . import Blocked, Gate, ModelError, Principal, propose_from_text
from .actions import KINDS


def _no_execution(*_):
    raise Blocked("the host must provide its own execution handler")


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__, allow_abbrev=False)
    commands = parser.add_subparsers(dest="command", required=True)
    submit = commands.add_parser(
        "propose", allow_abbrev=False, help="read instructions on stdin"
    )
    review = commands.add_parser("review", allow_abbrev=False, help="local human decision")
    for command in (submit, review):
        command.add_argument("--db", type=Path, required=True)
        command.add_argument("--org", required=True)
        command.add_argument("--user", required=True, help="trusted host identity")
    submit.add_argument("--kind", choices=KINDS, required=True)
    submit.add_argument("--key", required=True, help="request retry identifier")
    submit.add_argument("--allow-hosted", action="store_true", help="send the instruction")
    review.add_argument("request_id")
    args = parser.parse_args(argv)
    if not args.db.is_file():
        parser.error("Use a gate database provisioned by the host.")
    try:
        actor = Principal(args.org, args.user)
        with Gate(args.db, handler=_no_execution) as gate:
            if args.command == "propose":
                request_id = propose_from_text(
                    gate,
                    actor,
                    args.key,
                    args.kind,
                    sys.stdin.read(),
                    allow_hosted=args.allow_hosted,
                )
                print(json.dumps({"request_id": request_id}))
            else:
                seen = gate.review(actor, args.request_id)
                print(
                    json.dumps({"kind": type(seen.action).__name__, **asdict(seen)}, indent=2)
                )
                if not sys.stdin.isatty() or not sys.stdout.isatty():
                    parser.error("A decision requires a local terminal.")
                decision = input("Type approve or deny after checking every field > ")
                if decision not in ("approve", "deny"):
                    parser.error("No decision recorded.")
                gate.decide(actor, seen, approve=decision == "approve")
                print("Decision recorded. Execution remains with the host.")
    except (Blocked, ModelError) as error:
        parser.exit(1, f"{error}\n")
    except (OSError, EOFError, ValueError, sqlite3.Error):
        parser.error("Check the gate, identity and request.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
