"""Black-box regression tests; only write to a fresh temporary directory."""

import hashlib
import json
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest

TOOL = Path(__file__).resolve().parents[1] / "relaybench.py"


class Workflow(unittest.TestCase):
    def setUp(self):
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.work = Path(directory.name)
        self.artifact = self.work / "账单 1.csv"
        self.artifact.write_bytes(b"line,price\n1,100\n")
        self.ticket = self.work / "ticket.json"
        self.result = self.work / "result.json"
        self.prepare()

    def cli(self, *args, code=0):
        res = subprocess.run([sys.executable, str(TOOL), *map(str, args)], cwd=self.work,
                             text=True, capture_output=True, timeout=10)
        self.assertEqual(res.returncode, code, (res.stdout, res.stderr))
        self.assertNotIn("Traceback", res.stderr)
        return res.stdout if code == 0 else res.stderr

    def prepare(self, code=0):
        return self.cli("prepare", self.artifact, "--author", "Alice",
                        "--out", self.ticket, code=code)

    def review(self, decision="pass", reviewer="李", note="数量、金额已核对", code=0):
        return self.cli("review", self.artifact, "--handoff", self.ticket,
                        "--reviewer", reviewer, "--decision", decision, "--note", note,
                        "--out", self.result, code=code)

    def verify(self, code=0):
        return self.cli("verify", self.artifact, "--handoff", self.ticket,
                        "--review", self.result, code=code)

    def test_verified_and_portable(self):
        digest = hashlib.sha256(self.artifact.read_bytes()).hexdigest()
        self.review()
        ticket = json.loads(self.ticket.read_text(encoding="utf-8"))
        self.assertEqual(ticket["sha256"], digest)
        self.assertNotIn(str(self.work), self.ticket.read_text(encoding="utf-8"))
        self.artifact = self.artifact.rename(self.work / "received.bin")
        self.assertIn(f"PASS {digest}", self.verify())

    def test_reject_is_recorded_but_blocks_delivery(self):
        self.review("reject", note="总计错误")
        self.assertIn("总计错误", self.verify(code=1))

    def test_stale_before_review(self):
        self.artifact.write_bytes(self.artifact.read_bytes().replace(b"100", b"101"))
        self.review(code=1)
        self.assertFalse(self.result.exists())

    def test_stale_after_pass(self):
        self.review()
        self.artifact.write_bytes(self.artifact.read_bytes() + b"\n")
        self.assertIn("stale", self.verify(code=1))

    def test_previous_pass_not_reusable_for_new_handoff(self):
        self.review()
        self.ticket = self.work / "new.json"
        self.prepare()
        self.verify(code=1)

    def test_reject_cannot_be_edited_into_pass_by_accident(self):
        self.review("reject")
        self.result.write_bytes(self.result.read_bytes().replace(b'"reject"', b'"pass"'))
        self.assertIn("checksum", self.verify(code=2))

    def test_no_same_role_or_missing_rationale(self):
        self.review(reviewer="ＡLiCE", code=1)
        self.review(reviewer=" ", code=2)
        self.review(note="", code=2)
        self.assertFalse(self.result.exists())

    def test_never_clobber(self):
        original = self.ticket.read_bytes()
        self.prepare(code=2)
        self.assertEqual(original, self.ticket.read_bytes())
        self.review()
        original = self.result.read_bytes()
        self.review("reject", code=2)
        self.assertEqual(original, self.result.read_bytes())

    def test_bad_record_fails_closed(self):
        for data in (b'{"a":1,"a":2}', b"[]", b"\xff", b" " * 65537):
            with self.subTest(data_size=len(data)):
                self.ticket.write_bytes(data)
                self.review(code=2)
                self.assertFalse(self.result.exists())


if __name__ == "__main__":
    unittest.main()
