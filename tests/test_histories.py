"""A prefix oracle derived from the first vote and the first effective disposition."""

from itertools import product

from approval_gate import Blocked, Payment
from tests.test_gate import JO, PAY, SAM, GateCase


def expected_events(prefix):
    # No state machine or database here. Pick positions from the input string.
    end = prefix.find("T") if "T" in prefix else len(prefix)
    vote = next((i for i in range(end) if prefix[i] in "AD"), None)
    if vote is None:
        return ["pending"]
    if prefix[vote] == "D":
        return ["pending", "denied"]
    history = ["pending", "approved"]
    run = prefix.find("X", vote + 1, end)
    withdraw = prefix.find("W", vote + 1)
    if run >= 0 and (withdraw < 0 or run < withdraw):
        history.append("executed")
    elif withdraw >= 0:
        history.append("revoked")
    return history


class HistoryTests(GateCase):
    def test_all_four_step_histories(self):
        # A approve, D deny, W withdraw, X execute, S swap payee, T reach deadline.
        # Keep one database. Different keys expose accidental reuse between histories.
        self.observer.execute("CREATE INDEX payment_probe ON ledger(request_id)")
        for steps in product("ADWXST", repeat=4):
            script = "".join(steps)
            rid = self.gate.propose(SAM, script, PAY)
            seen = self.gate.review(JO, rid)
            self.handler.reset_mock()
            for length, step in enumerate(script, 1):
                prefix = script[:length]
                with self.subTest(script=script, after=prefix):
                    try:
                        if step in "AD":
                            self.gate.decide(JO, seen, approve=step == "A")
                        elif step == "W":
                            self.gate.withdraw(JO, rid)
                        elif step == "T":
                            self.now = seen.expires_ms
                        else:
                            action = PAY if step == "X" else Payment("south-mill", 12500)
                            self.gate.execute(SAM, rid, action)
                    except Blocked:
                        pass

                    events = expected_events(prefix)
                    committed = events[-1] == "executed"
                    observed = self.observer.execute(
                        "SELECT state FROM events WHERE request_id=? ORDER BY sequence", (rid,)
                    ).fetchall()
                    self.assertEqual([state for (state,) in observed], events)
                    self.assertEqual(
                        self.observer.execute(
                            "SELECT state FROM requests WHERE id=?", (rid,)
                        ).fetchone(),
                        (events[-1],),
                    )
                    self.assertEqual(self.handler.call_count, int(committed))
                    if committed:
                        self.assertEqual(self.handler.call_args.args[1:], (SAM, rid, PAY))
                    rows = self.observer.execute(
                        "SELECT organization,payee,eur_cents FROM ledger WHERE request_id=?",
                        (rid,),
                    ).fetchall()
                    self.assertEqual(rows, [("oak", "north-mill", 12500)] if committed else [])
