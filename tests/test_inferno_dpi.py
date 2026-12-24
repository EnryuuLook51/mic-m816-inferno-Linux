import contextlib
import io
import json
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
        self.mem[0x18:0x20] = bytes.fromhex("1c170600c1ff0700")
        self.mem[0x10:0x18] = bytes.fromhex("0000000010456789")
        self.buf, self.out = bytearray(8), 0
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
        return bytes([7, self.out, 0, 0, 0, 0, 0, 0])

    def close(self):
        pass


class Tests(unittest.TestCase):
    def setUp(self):
        self.f = FakeMouse()
        self.m = d.Mouse(self.f, delay=0)

    def test_status_real_m816(self):
        st = self.m.status()
        self.assertEqual((st["stage"], st["dpi"], st["enabled"]), (5, 1600, [1, 2, 3, 5]))
        self.assertEqual(st["stages"], [800, 1000, 1200, 1400, 1600, 1800])
        self.assertEqual((self.f.writes, self.f.commits), (0, 0))

    def test_every_choice_keeps_stages_1_to_5(self):
        before = bytes(self.f.mem)
        for dpi in d.CHOICES + d.CHOICES[::-1]:
            with self.subTest(dpi):
                result = self.m.set_dpi(dpi)
                st = self.m.status()
                self.assertEqual(result, {k: st[k] for k in result})
                self.assertEqual(st["dpi"], dpi)
                self.assertIn(st["stage"], st["enabled"])
                self.assertEqual(st["stages"][:5], [800, 1000, 1200, 1400, 1600])
        self.m.set_dpi(1600)
        diff = [i for i in range(64) if before[i] != self.f.mem[i]]
        self.assertEqual(diff, [0x17])

    def test_same_dpi_only_commits(self):
        self.m.set_dpi(1600)
        self.assertEqual((self.f.writes, self.f.commits), (0, 1))

    def test_refuses_unsafe(self):
        def foreign(f): f.mem[3] = 0x99
        def magic(f): f.mem[0] = 0
        def page(f): f.mem[0x18] = 0xFF
        for change in (foreign, magic, page):
            f = FakeMouse()
            change(f)
            with self.subTest(change.__name__), self.assertRaises(d.MouseError):
                d.Mouse(f, delay=0).set_dpi(400)
            self.assertEqual((f.writes, f.commits), (0, 0))

    def test_refuses_unknown_dpi(self):
        for v in (0, 1700, 2400, 12800):
            with self.subTest(v), self.assertRaises(d.MouseError):
                self.m.set_dpi(v)
        self.assertEqual(self.f.writes, 0)

    def test_failed_verify_is_not_committed(self):
        self.f.broken = True
        with self.assertRaises(d.MouseError):
            self.m.set_dpi(800)
        self.assertEqual(self.f.commits, 0)

    def test_events_and_step(self):
        self.assertEqual(d.parse_event(bytes([6, 0xF6, 0x83])), 4)
        self.assertIsNone(d.parse_event(bytes([3, 0, 0])))
        self.assertIsNone(d.parse_event(bytes([6, 0, 7])))
        self.assertEqual([d.step(2200, 1), d.step(400, -1), d.step(600, 1)], [400, 2200, 400])

    def test_cli_requires_backup(self):
        with tempfile.TemporaryDirectory() as t, mock.patch.multiple(d, CONFIG=t, RUNTIME=t), \
                mock.patch.object(d, "HidTransport", lambda: self.f), mock.patch.object(d.time, "sleep"), \
                contextlib.redirect_stdout(io.StringIO()) as out:
            with self.assertRaises(d.MouseError):
                d.main(["next"])
            self.assertEqual(self.f.writes, 0)
            d.main(["backup"])
            d.main(["next"])
            self.assertIn("DPI 1800", out.getvalue())

    def test_waybar_hides_reconnects_and_updates(self):
        """Desconectado -> vacío; conectado -> DPI; se actualiza al cambiarlo desde otro proceso."""
        with tempfile.TemporaryDirectory() as t, mock.patch.multiple(d, CONFIG=t, RUNTIME=t):
            r, w = os.pipe()
            self.f.fd = r
            seen, plugged = [], [False, True]

            def connect():
                if not plugged.pop(0):
                    raise d.MouseError("desconectado")
                return self.f

            real_wait = d.wait

            def fake_wait(*fds):
                if len(fds) == 1:
                    return set(fds)
                if len(seen) == 2:
                    d.save_json(d.state_path(), {"stage": 6, "dpi": 1400, "stages": [1] * 6})
                elif len(seen) == 3:
                    raise BrokenPipeError
                return real_wait(*fds)

            with mock.patch.multiple(d, HidTransport=connect, wait=fake_wait, emit=lambda x: seen.append(json.loads(x)["text"])), \
                    mock.patch.object(d.time, "sleep"), mock.patch.object(d.os, "_exit", side_effect=SystemExit), \
                    mock.patch.object(d.sys, "stdout", os.fdopen(os.dup(w), "w")):
                with self.assertRaises(SystemExit):
                    d.waybar()
            os.close(r)
            os.close(w)
            self.assertEqual(seen, ["", "1600", "1400"])


if __name__ == "__main__":
    unittest.main()
