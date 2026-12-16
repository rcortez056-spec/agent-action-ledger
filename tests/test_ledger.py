import json
import os
import tempfile
import unittest
from pathlib import Path

from actionledger import GENESIS, Ledger, LedgerError, verify_file


class Base(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.path = Path(self._tmp.name) / "ledger.jsonl"
        self.n = 0

    def tearDown(self):
        self._tmp.cleanup()

    def clock(self):
        self.n += 1
        return f"2026-12-16T12:00:{self.n:02d}.000000Z"

    def ledger(self, key=None):
        return Ledger(self.path, key=key, clock=self.clock)

    def fill(self, count=5, key=None):
        led = self.ledger(key)
        for i in range(count):
            led.append("agent-a" if i % 2 == 0 else "agent-b", "step", {"i": i, "note": "héllo ✓"})
        return led

    def lines(self):
        return self.path.read_text(encoding="utf-8").split("\n")[:-1]

    def write_lines(self, lines):
        self.path.write_text("\n".join(lines) + "\n", encoding="utf-8")


class AppendAndVerify(Base):
    def test_empty_ledger_verifies(self):
        self.path.write_text("")
        r = verify_file(self.path)
        self.assertTrue(r.ok)
        self.assertEqual((r.entries, r.head), (0, GENESIS))

    def test_entries_chain_from_genesis(self):
        led = self.fill(3)
        entries = [json.loads(x) for x in self.lines()]
        self.assertEqual([e["seq"] for e in entries], [1, 2, 3])
        self.assertEqual(entries[0]["prev"], GENESIS)
        self.assertEqual(entries[1]["prev"], entries[0]["hash"])
        self.assertEqual(entries[2]["prev"], entries[1]["hash"])
        self.assertEqual(led.head(), (3, entries[2]["hash"]))
        r = verify_file(self.path)
        self.assertTrue(r.ok)
        self.assertEqual((r.entries, r.head), (3, entries[2]["hash"]))

    def test_reopening_continues_the_chain(self):
        self.fill(3)
        self.fill(2)  # a new Ledger object on the same file
        r = verify_file(self.path)
        self.assertTrue(r.ok)
        self.assertEqual(r.entries, 5)

    def test_two_writers_alternating_keep_one_chain(self):
        a, b = self.ledger(), self.ledger()
        for i in range(4):
            (a if i % 2 == 0 else b).append("x", "y", {"i": i})
        r = verify_file(self.path)
        self.assertTrue(r.ok)
        self.assertEqual(r.entries, 4)

    def test_append_returns_the_entry(self):
        e = self.ledger().append("a", "act", {"k": [1, 2]})
        self.assertEqual((e["seq"], e["agent"], e["action"], e["data"]), (1, "a", "act", {"k": [1, 2]}))

    def test_data_defaults_to_empty_dict(self):
        self.assertEqual(self.ledger().append("a", "b")["data"], {})

    def test_invalid_input_is_rejected_and_nothing_is_written(self):
        led = self.ledger()
        bad = [("", "a", {}), ("a", "", {}), ("a", "b", []), ("a", "b", "text"),
               ("a", "b", {"x": float("nan")}), ("a", "b", {"x": object()}), (None, "b", {})]
        for agent, action, data in bad:
            with self.subTest(agent=agent, action=action, data=data):
                with self.assertRaises(LedgerError):
                    led.append(agent, action, data)
        self.assertFalse(self.path.exists())

    def test_a_bad_append_does_not_break_the_next_good_one(self):
        led = self.ledger()
        led.append("a", "ok")
        with self.assertRaises(LedgerError):
            led.append("a", "bad", {"x": float("inf")})
        led.append("a", "ok2")
        self.assertTrue(verify_file(self.path).ok)
        self.assertEqual(verify_file(self.path).entries, 2)

    def test_refuses_to_append_after_a_partial_line(self):
        self.fill(2)
        with open(self.path, "ab") as f:
            f.write(b'{"seq": 3, "ts"')
        with self.assertRaises(LedgerError):
            self.ledger().append("a", "b")

    def test_refuses_to_append_after_a_complete_entry_missing_its_line_ending(self):
        self.fill(2)
        self.path.write_text(self.path.read_text().rstrip("\n"))
        with self.assertRaises(LedgerError):
            self.ledger().append("a", "b")

    def test_append_flushes_to_disk(self):
        from unittest import mock
        with mock.patch("os.fsync") as fsync:
            self.ledger().append("a", "b")
        fsync.assert_called_once()

    def test_refuses_to_append_after_a_garbage_last_line(self):
        self.fill(2)
        with open(self.path, "ab") as f:
            f.write(b"not json at all\n")
        with self.assertRaises(LedgerError):
            self.ledger().append("a", "b")

    def test_large_and_unicode_data(self):
        led = self.ledger()
        led.append("a", "big", {"text": "x" * 200_000, "emoji": "日本語 🚀"})
        led.append("a", "after")
        self.assertTrue(verify_file(self.path).ok)


class TamperDetection(Base):
    def edit(self, index, **changes):
        lines = self.lines()
        entry = json.loads(lines[index])
        entry.update(changes)
        lines[index] = json.dumps(entry, sort_keys=True, separators=(",", ":"), ensure_ascii=False)
        self.write_lines(lines)

    def assertBroken(self, kind, line, entries):
        r = verify_file(self.path)
        self.assertFalse(r.ok)
        self.assertEqual((r.problem.kind, r.problem.line, r.entries), (kind, line, entries))
        return r

    def test_editing_data_is_caught_at_that_line(self):
        self.fill(5)
        self.edit(2, data={"i": 999})
        self.assertBroken("bad_hash", 3, 2)

    def test_editing_each_field_is_caught(self):
        for field, value in [("agent", "evil"), ("action", "other"), ("ts", "2000-01-01T00:00:00Z")]:
            with self.subTest(field=field):
                self.fill(3)
                self.edit(1, **{field: value})
                self.assertBroken("bad_hash", 2, 1)
                self.path.unlink()
                self.n = 0

    def test_editing_an_entry_and_fixing_its_own_hash_breaks_the_next_link(self):
        from actionledger import chain
        self.fill(4)
        lines = self.lines()
        entry = json.loads(lines[1])
        entry["data"] = {"i": 999}
        entry["hash"] = chain.digest(entry)
        lines[1] = chain.line(entry)
        self.write_lines(lines)
        self.assertBroken("bad_prev", 3, 2)

    def test_deleting_a_middle_entry(self):
        self.fill(5)
        lines = self.lines()
        del lines[2]
        self.write_lines(lines)
        self.assertBroken("bad_seq", 3, 2)

    def test_deleting_the_first_entry(self):
        self.fill(3)
        self.write_lines(self.lines()[1:])
        self.assertBroken("bad_seq", 1, 0)

    def test_reordering_entries(self):
        self.fill(4)
        lines = self.lines()
        lines[1], lines[2] = lines[2], lines[1]
        self.write_lines(lines)
        self.assertBroken("bad_seq", 2, 1)

    def test_inserting_a_copied_entry(self):
        self.fill(3)
        lines = self.lines()
        lines.insert(2, lines[1])
        self.write_lines(lines)
        self.assertBroken("bad_seq", 3, 2)

    def test_renumbering_everything_after_a_deletion_still_fails_on_the_links(self):
        self.fill(4)
        lines = self.lines()
        del lines[1]
        for i in range(1, len(lines)):
            e = json.loads(lines[i])
            e["seq"] = i + 1
            lines[i] = json.dumps(e, sort_keys=True, separators=(",", ":"))
        self.write_lines(lines)
        r = verify_file(self.path)
        self.assertFalse(r.ok)
        self.assertEqual(r.problem.line, 2)

    def test_garbage_blank_partial_and_extra_fields(self):
        self.fill(3)
        base = self.lines()
        cases = {
            "bad_json": base[:2] + ["{oops"],
            "blank_line": base[:2] + [""] + base[2:],
            "bad_shape": base[:2] + [json.dumps({**json.loads(base[2]), "extra": 1})],
        }
        for kind, lines in cases.items():
            with self.subTest(kind=kind):
                self.write_lines(lines)
                self.assertEqual(verify_file(self.path).problem.kind, kind)
        self.path.write_text("\n".join(base[:2]) + "\n" + base[2][:30])
        self.assertEqual(verify_file(self.path).problem.kind, "partial_line")

    def test_wrong_types_are_bad_shape(self):
        self.fill(2)
        for changes in [{"seq": True}, {"seq": "1"}, {"data": []}, {"agent": ""}, {"hash": "xyz"}, {"prev": 5}]:
            with self.subTest(changes=changes):
                self.fill(2)
                self.edit(0, **changes)
                self.assertEqual(verify_file(self.path).problem.kind, "bad_shape")
                self.path.unlink()
                self.n = 0

    def test_nan_in_a_file_is_rejected(self):
        self.fill(1)
        text = self.lines()[0].replace('"i":0', '"i":NaN')
        self.write_lines([text])
        self.assertEqual(verify_file(self.path).problem.kind, "bad_json")

    def test_a_non_utf8_file_is_reported_not_crashed(self):
        self.path.write_bytes(b"\xff\xfe\x00\n")
        self.assertEqual(verify_file(self.path).problem.kind, "bad_json")


class Truncation(Base):
    def test_cut_off_tail_is_invisible_without_a_saved_head(self):
        self.fill(5)
        self.write_lines(self.lines()[:3])
        self.assertTrue(verify_file(self.path).ok)

    def test_expect_count_catches_cut_off_tail(self):
        led = self.fill(5)
        count, head = led.head()
        self.write_lines(self.lines()[:3])
        r = verify_file(self.path, expect_count=count)
        self.assertFalse(r.ok)
        self.assertEqual(r.problem.kind, "count_mismatch")
        self.assertIn("cut off", r.problem.message)

    def test_expect_head_catches_a_swapped_tail(self):
        led = self.fill(5)
        count, head = led.head()
        self.write_lines(self.lines()[:4])
        self.assertEqual(verify_file(self.path, expect_head=head).problem.kind, "head_mismatch")

    def test_saved_head_and_count_pass_on_an_intact_ledger(self):
        led = self.fill(5)
        count, head = led.head()
        self.assertTrue(verify_file(self.path, expect_head=head, expect_count=count).ok)

    def test_expect_count_on_an_empty_file(self):
        self.path.write_text("")
        self.assertEqual(verify_file(self.path, expect_count=3).problem.kind, "count_mismatch")


class SecretKey(Base):
    def test_keyed_ledger_verifies_with_the_key(self):
        self.fill(3, key=b"s3cret")
        self.assertTrue(verify_file(self.path, key=b"s3cret").ok)

    def test_wrong_or_missing_key_fails(self):
        self.fill(3, key=b"s3cret")
        for key in (b"other", None):
            with self.subTest(key=key):
                r = verify_file(self.path, key=key)
                self.assertFalse(r.ok)
                self.assertEqual(r.problem.kind, "bad_hash")
                self.assertEqual(r.problem.line, 1)

    def test_a_forger_without_the_key_cannot_rebuild_the_chain(self):
        from actionledger import chain
        self.fill(3, key=b"s3cret")
        lines = self.lines()
        entry = json.loads(lines[1])
        entry["data"] = {"i": 999}
        entry["hash"] = chain.digest(entry)  # plain SHA-256, the best an outsider can do
        lines[1] = chain.line(entry)
        self.write_lines(lines)
        self.assertEqual(verify_file(self.path, key=b"s3cret").problem.line, 2)

    def test_unkeyed_ledger_can_be_rebuilt_by_anyone(self):
        """Documents the limit: without a key, a full rewrite with valid hashes verifies."""
        from actionledger import chain
        self.fill(3)
        entries = [json.loads(x) for x in self.lines()]
        prev = GENESIS
        out = []
        for e in entries:
            e["prev"] = prev
            if e["seq"] == 2:
                e["data"] = {"i": 999}
            e["hash"] = chain.digest(e)
            prev = e["hash"]
            out.append(chain.line(e))
        self.write_lines(out)
        self.assertTrue(verify_file(self.path).ok)


if __name__ == "__main__":
    unittest.main()
