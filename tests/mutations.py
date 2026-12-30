"""Run focused negative controls in fresh copies, never editing the checkout."""

import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
EFFECTS = "test_effects.EffectTests."
CASES = (
    (
        "ignore a different payee",
        "gate.py",
        'if (kind, payload) != (row["kind"], row["payload"]):\n                raise Blocked',
        'if kind != row["kind"]:\n                raise Blocked',
        EFFECTS + "test_swapping_payee_never_dispatches_even_the_original",
        "1 != 0",
    ),
    (
        "ignore organization on load",
        "gate.py",
        "WHERE organization=? AND id=?",
        "WHERE ? IS NOT NULL AND id=?",
        EFFECTS + "test_other_organization_has_no_effect_with_matching_names_and_grants",
        "1 != 0",
    ),
    (
        "admit at the deadline",
        "gate.py",
        'now < row["expires_ms"]',
        'now <= row["expires_ms"]',
        "test_timing.TimingTests.test_expiry_during_reviewer_lookup",
        "(1, 1) != (0, 0)",
    ),
    (
        "invoke a pending request before refusing",
        "gate.py",
        'raise Blocked(row["state"])',
        "self._handler(self._db, who, request_id, expected)\n"
        '                raise Blocked(row["state"])',
        EFFECTS + "test_pending_call_cannot_hide_behind_rollback",
        "1 != 0",
    ),
    (
        "omit the last reviewer grant check",
        "gate.py",
        'self._require(reviewer, "review", kind)',
        "pass",
        EFFECTS + "test_live_grants_even_when_invalidation_is_missing",
        "Blocked not raised",
    ),
    (
        "ignore record revision",
        "sandbox.py",
        "AND revision=?",
        "AND ? IS NOT NULL",
        EFFECTS + "test_exact_email_and_revision",
        "StaleRecord not raised",
    ),
    (
        "dispatch again but return the retry result",
        "gate.py",
        'if row["state"] == "executed":\n                return False',
        'if row["state"] == "executed":\n'
        "                self._handler(self._db, who, request_id, expected)\n"
        "                return False",
        "test_gate.ApprovalTests.test_only_exact_action_and_actor_reach_handler",
        "Called 2 times",
    ),
)


def run() -> None:
    for label, module, original, changed, test, evidence in CASES:
        with tempfile.TemporaryDirectory() as folder:
            for package in ("approval_gate", "tests"):
                target = Path(folder, package)
                target.mkdir()
                for source in (ROOT / package).glob("*.py"):
                    shutil.copyfile(source, target / source.name)
            path = Path(folder, "approval_gate", module)
            code = path.read_text(encoding="utf-8")
            if code.count(original) != 1:
                raise RuntimeError(f"expected a unique mutation site for {label}")
            path.write_text(code.replace(original, changed), encoding="utf-8")
            result = subprocess.run(
                [sys.executable, "-E", "-s", "-B", "-m", "unittest", f"tests.{test}"],
                cwd=folder,
                capture_output=True,
                text=True,
                timeout=20,
            )
            if (
                result.returncode != 1
                or "FAILED (failures=1)" not in result.stderr
                or "AssertionError" not in result.stderr
                or evidence not in result.stderr
            ):
                raise RuntimeError(f"unexpected result for {label}\n{result.stderr}")
            print(f"Detected | {label} | {evidence}")


if __name__ == "__main__":
    run()
