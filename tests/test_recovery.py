"""Real process exits and deterministic ordering of two writers."""

import sqlite3
import subprocess
import sys
import threading
from concurrent.futures import ThreadPoolExecutor
from contextlib import closing

from approval_gate import Blocked, Gate, sandbox
from tests.test_gate import JO, PAY, SAM, GateCase

CHILD = """
import os
import sys
from approval_gate import Gate, Principal, Payment, sandbox

path, rid, point = sys.argv[1:]

def write(db, who, rid, action):
    sandbox.apply(db, who, rid, action)
    if point == 'inside':
        os._exit(41)

gate = Gate(path, handler=write, clock=lambda: 1000001)
if gate.execute(Principal('oak', 'sam'), rid, Payment('north-mill', 12500)):
    os._exit(42)
"""


class RecoveryTests(GateCase):
    def test_process_exit_either_side_of_commit(self):
        for point, code in (("inside", 41), ("after", 42)):
            with self.subTest(point=point):
                rid = self.approve(point)
                child = subprocess.run(
                    [sys.executable, "-c", CHILD, self.path, rid, point],
                    timeout=15,
                    capture_output=True,
                    text=True,
                )
                self.assertEqual(child.returncode, code, child.stderr)
                with closing(sqlite3.connect(self.path, autocommit=True)) as reopened:
                    self.assertEqual(
                        reopened.execute("PRAGMA integrity_check").fetchall(), [("ok",)]
                    )
                    state, rows, completions = reopened.execute(
                        """
                        SELECT state,
                        (SELECT count(*) FROM ledger WHERE request_id=r.id),
                        (SELECT count(*) FROM events WHERE request_id=r.id AND state='executed')
                        FROM requests r WHERE id=?
                    """,
                        (rid,),
                    ).fetchone()
                expected = ("approved", 0, 0) if point == "inside" else ("executed", 1, 1)
                self.assertEqual((state, rows, completions), expected)
                with self.open() as worker:
                    self.assertIs(worker.execute(SAM, rid, PAY), point == "inside")
                self.assertEqual(
                    self.observer.execute(
                        "SELECT payee,eur_cents FROM ledger WHERE request_id=?", (rid,)
                    ).fetchall(),
                    [("north-mill", 12500)],
                )

    def test_withdrawal_waits_for_admitted_worker(self):
        rid = self.approve()
        written = threading.Event()
        release = threading.Event()
        attempted = threading.Event()

        def pause(*args):
            sandbox.apply(*args)
            written.set()
            if not release.wait(10):
                raise TimeoutError("test did not release transaction")

        def execute():
            with Gate(self.path, handler=pause, clock=lambda: self.now) as worker:
                return worker.execute(SAM, rid, PAY)

        def withdraw():
            self.assertTrue(written.wait(10))
            with self.open() as reviewer:
                reviewer._db.set_trace_callback(
                    lambda sql: attempted.set() if sql == "BEGIN IMMEDIATE" else None
                )
                reviewer.withdraw(JO, rid)

        with ThreadPoolExecutor(max_workers=2) as pool:
            run = pool.submit(execute)
            cancel = pool.submit(withdraw)
            try:
                self.assertTrue(attempted.wait(10))
                self.assertFalse(cancel.done())
                self.assertEqual(self.rows("SELECT * FROM ledger"), [])
                self.assertEqual(self.rows("SELECT state FROM requests"), [("approved",)])
            finally:
                release.set()
            self.assertTrue(run.result(timeout=10))
            with self.assertRaisesRegex(Blocked, "no approval"):
                cancel.result(timeout=10)
        self.assertEqual(self.rows("SELECT state FROM requests"), [("executed",)])
        self.assertEqual(self.rows("SELECT payee FROM ledger"), [("north-mill",)])
