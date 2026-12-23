import contextlib
import io
import os
import sys
import tempfile
import unittest
from unittest import mock

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import inferno_dpi as d


class FakeMouse:
    """Simula la memoria según el protocolo documentado."""

    def __init__(self):
        self.mem = bytearray(64)
        self.mem[0:8] = bytes.fromhex("5a63a54010fa3010")  # leído de un M816 real
        self.mem[0x18:0x20] = bytes([0x19, 0x3F, 1, 2, 0x90, 0xFF, 1, 9])
        self.buf, self.out, self.profile = bytearray(8), 0, 0
        self.writes = self.commits = 0
        self.broken = False

    def set_feature(self, p):
        assert len(p) == 8 and p[0] == 7
        if p[1] == 0x20:
            self.commits += 1
            return
        assert p[1] == 0x18
        addr = p[4] | p[5] << 8
        if p[2] == 3:
            self.buf[p[3]] = p[6]
        elif p[2] == 5:
            self.out = self.mem[addr]
        elif p[2] == 9:
            self.writes += 1
            if not self.broken:
                self.mem[addr:addr + 8] = self.buf

    def get_feature(self):
        return bytes([7, self.out, 0, 0, 0, 0, self.profile << 2, 0])

    def close(self):
        pass


class Tests(unittest.TestCase):
    def setUp(self):
        self.f = FakeMouse()
        self.m = d.Mouse(self.f, delay=0)

    def test_status(self):
        st = self.m.status()
        self.assertEqual((st["stage"], st["enabled"]), (2, [1, 2, 3, 4, 5, 6]))
        self.assertEqual((self.f.writes, self.f.commits), (0, 0))

    def test_real_m816_page(self):
        self.f.mem[0x18:0x20] = bytes.fromhex("1c170600c1ff0700")
        st = self.m.status()
        self.assertEqual((st["stage"], st["enabled"]), (5, [1, 2, 3, 5]))

    def test_set_changes_only_stage(self):
        before = bytes(self.f.mem)
        self.m.set_stage(5)
        self.assertEqual(self.f.mem[0x18], 0x1C)
        self.assertEqual(before[:0x18] + before[0x19:], bytes(self.f.mem[:0x18] + self.f.mem[0x19:]))
        self.assertEqual((self.f.writes, self.f.commits), (1, 1))

    def test_same_stage_does_not_write(self):
        self.m.set_stage(2)
        self.assertEqual(self.f.writes, 0)

    def test_refuses_unsafe(self):
        def foreign(f): f.mem[3] = 0x99
        def magic(f): f.mem[0] = 0
        def page(f): f.mem[0x18] = 0xFF
        def profile(f): f.profile = 1
        for change in (foreign, magic, page, profile):
            f = FakeMouse()
            change(f)
            with self.subTest(change.__name__), self.assertRaises(d.MouseError):
                d.Mouse(f, delay=0).set_stage(3)
            self.assertEqual((f.writes, f.commits), (0, 0))

    def test_refuses_invalid_or_disabled(self):
        self.f.mem[0x19] = 0b000111
        for s in (0, 5, 7):
            with self.subTest(s), self.assertRaises(d.MouseError):
                self.m.set_stage(s)
        self.assertEqual(self.f.writes, 0)

    def test_failed_verify_is_not_committed(self):
        self.f.broken = True
        with self.assertRaises(d.MouseError):
            self.m.set_stage(4)
        self.assertEqual(self.f.commits, 0)

    def test_events_and_step(self):
        self.assertEqual(d.parse_event(bytes([6, 0xF6, 0x83])), 4)
        self.assertIsNone(d.parse_event(bytes([3, 0, 0])))
        self.assertIsNone(d.parse_event(bytes([6, 0, 7])))
        self.assertEqual([d.step(6, [1, 3, 6], 1), d.step(1, [1, 3, 6], -1), d.step(2, [1, 3], 1)], [1, 6, 1])

    def test_cli_requires_backup(self):
        with tempfile.TemporaryDirectory() as t, mock.patch.multiple(d, CONFIG=t, RUNTIME=t), \
                mock.patch.object(d, "HidTransport", lambda: self.f), mock.patch.object(d.time, "sleep"), \
                contextlib.redirect_stdout(io.StringIO()) as out:
            with self.assertRaises(d.MouseError):
                d.main(["next"])
            self.assertEqual(self.f.writes, 0)
            d.main(["backup"])
            d.main(["label", "3", "1600"])
            d.main(["next"])
            self.assertIn("Nivel 3 (1600)", out.getvalue())


if __name__ == "__main__":
    unittest.main()
