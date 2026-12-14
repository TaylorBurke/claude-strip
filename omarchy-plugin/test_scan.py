import os
import unittest
from unittest import mock

import scan


class ParentOf(unittest.TestCase):
    def test_reads_own_parent(self):
        self.assertEqual(scan.parent_of(os.getpid()), os.getppid())

    def test_missing_pid_is_zero(self):
        self.assertEqual(scan.parent_of(2**22 + 12345), 0)


class ParseFontPt(unittest.TestCase):
    def test_foot(self):
        self.assertEqual(scan.parse_font_pt("foot", "[main]\nfont=JetBrainsMono Nerd Font:size=10\n"), 10.0)

    def test_alacritty_reads_the_font_section_only(self):
        text = "[window]\nsize = 99\n[font]\nsize = 9\n[cursor]\nsize = 1\n"
        self.assertEqual(scan.parse_font_pt("alacritty", text), 9.0)

    def test_ghostty_and_kitty(self):
        self.assertEqual(scan.parse_font_pt("ghostty", "font-size = 9\n"), 9.0)
        self.assertEqual(scan.parse_font_pt("kitty", "# font_size 12\nfont_size 13.5\n"), 13.5)

    def test_unset_or_unknown_is_none(self):
        self.assertIsNone(scan.parse_font_pt("foot", "[main]\nterm=xterm\n"))
        self.assertIsNone(scan.parse_font_pt("wezterm", "font_size 12"))


class WindowFor(unittest.TestCase):
    def test_walks_ancestors_to_the_window(self):
        parents = {300: 200, 200: 100, 100: 1}
        clients = {100: {"address": "0xabc"}}
        with mock.patch.object(scan, "parent_of", side_effect=lambda p: parents.get(p, 0)):
            self.assertEqual(scan.window_for(300, clients), {"address": "0xabc"})

    def test_no_window_when_chain_ends(self):
        with mock.patch.object(scan, "parent_of", return_value=0):
            self.assertIsNone(scan.window_for(300, {100: {}}))

    def test_cycle_does_not_hang(self):
        with mock.patch.object(scan, "parent_of", side_effect=lambda p: 5 if p == 6 else 6):
            self.assertIsNone(scan.window_for(6, {}))


class Roundhouse(unittest.TestCase):
    def test_sid_is_the_first_eight_characters(self):
        self.assertEqual(scan.roundhouse_sid("520a9593-0cb7-48dc-97da-2d7724564449"), "520a9593")

    def test_odd_or_missing_ids_give_nothing(self):
        for bad in (None, "", "short", 5, "abc def 123", "../../etc/passwd", "12345678; reboot", "x" * 65,
                    "--help-----", "-abcdefgh", "-" * 8):
            self.assertEqual(scan.roundhouse_sid(bad), "", bad)

    def test_shown_reads_the_windows_file(self):
        import json
        import tempfile
        with tempfile.TemporaryDirectory() as d, mock.patch.dict(os.environ, {"LOT_MAP_DIR": d}):
            self.assertEqual(scan.roundhouse_shown(), set())              # roundhouse not running
            with open(os.path.join(d, "windows.json"), "w") as f:
                json.dump({"shown": [{"id": "all", "sid": "*"}, {"id": "w1", "sid": "520a9593"}, {"id": "w2"}, 5]}, f)
            self.assertEqual(scan.roundhouse_shown(), {"*", "520a9593"})
            with open(os.path.join(d, "windows.json"), "w") as f:
                f.write("{not json")
            self.assertEqual(scan.roundhouse_shown(), set())

    def test_the_lot_map_dir_override_is_read_each_time(self):
        import tempfile
        with tempfile.TemporaryDirectory() as d, mock.patch.dict(os.environ, {"LOT_MAP_DIR": d}):
            self.assertEqual(scan.roundhouse_dir(), d)
        with mock.patch.dict(os.environ, {"XDG_RUNTIME_DIR": "/run/x"}, clear=True):
            self.assertEqual(scan.roundhouse_dir(), "/run/x/lot-map")

    def test_without_a_runtime_dir_there_is_no_state_and_no_tmp_fallback(self):
        base = {k: v for k, v in os.environ.items() if k not in ("XDG_RUNTIME_DIR", "LOT_MAP_DIR")}
        for extra in ({}, {"XDG_RUNTIME_DIR": ""}, {"XDG_RUNTIME_DIR": "relative/dir"}):
            self._check_no_state({**base, **extra})

    def _check_no_state(self, env):
        import importlib
        import io
        try:
            with mock.patch.dict(os.environ, env, clear=True):
                importlib.reload(scan)
                self.assertIsNone(scan.STATE_DIR)
                self.assertIsNone(scan.roundhouse_dir())
                self.assertEqual(scan.roundhouse_shown(), set())
                with mock.patch.object(scan.glob, "glob", side_effect=AssertionError("looked for state files")):
                    scan.recover_drags()
                    out = io.StringIO()
                    with mock.patch("sys.stdout", out):
                        scan.main()
                self.assertEqual(out.getvalue().strip(), "[]")
        finally:
            importlib.reload(scan)

    def test_map_state(self):
        shown = {"*", "520a9593"}
        self.assertEqual(scan.map_state(True, "520a9593", shown), (True, True))
        self.assertEqual(scan.map_state(True, "ffffffff", shown), (True, False))   # someone else's window
        self.assertEqual(scan.map_state(True, "ffffffff", {"*"}), (True, False))   # the all-sessions window does not light it
        self.assertEqual(scan.map_state(False, "520a9593", shown), (False, False))  # roundhouse not installed
        self.assertEqual(scan.map_state(True, "", shown), (False, False))           # the mod gave no id



class Main(unittest.TestCase):
    """main() against Hyprland's JSON as 0.56 and 0.57 print it."""

    NORMAL = {"address": "1", "id": 1, "type": "normal", "name": "1"}
    SPECIAL = {"address": "special:q", "type": "special", "name": "special:q"}
    NO_SPECIAL_057 = {"address": "", "type": "", "name": ""}

    def run_main(self, special_ws, shown_special):
        import io
        import json
        import tempfile
        pids = [os.getpid(), os.getppid()]
        clients = [
            dict(address="0xa", pid=pids[0], workspace=self.NORMAL, mapped=True, hidden=False,
                 monitor=0, at=[0, 0], size=[800, 600], floating=False),
            dict(address="0xb", pid=pids[1], workspace=special_ws, mapped=True, hidden=False,
                 monitor=0, at=[0, 0], size=[800, 300], floating=False),
        ]
        monitors = [dict(id=0, name="M", x=0, y=0, activeWorkspace=self.NORMAL, specialWorkspace=shown_special)]
        by_pid = {c["pid"]: c for c in clients}
        with tempfile.TemporaryDirectory() as d:
            for pid in pids:
                with open(os.path.join(d, f"{pid}.json"), "w") as f:
                    json.dump({"pid": pid, "phase": "idle", "task": ""}, f)
            out = io.StringIO()
            with mock.patch.object(scan, "STATE_DIR", d), \
                    mock.patch.object(scan, "hypr", side_effect=lambda w: {"clients": clients, "monitors": monitors}[w]), \
                    mock.patch.object(scan, "window_for", side_effect=lambda pid, _: by_pid.get(pid)), \
                    mock.patch.object(scan, "terminal_font_pt", return_value=10.0), \
                    mock.patch.object(scan.shutil, "which", return_value=None), \
                    mock.patch("sys.stdout", out):
                scan.main()
        return sorted(s["address"] for s in json.loads(out.getvalue()))

    def test_057_hidden_special_workspace(self):
        self.assertEqual(self.run_main(self.SPECIAL, self.NO_SPECIAL_057), ["0xa"])

    def test_057_shown_special_workspace(self):
        self.assertEqual(self.run_main(self.SPECIAL, self.SPECIAL), ["0xa", "0xb"])

    def test_056_shapes(self):
        special = {"id": -98, "name": "special:q"}
        self.assertEqual(self.run_main(special, {"id": 0, "name": ""}), ["0xa"])
        self.assertEqual(self.run_main(special, special), ["0xa", "0xb"])


if __name__ == "__main__":
    unittest.main()


class RecoverDrags(unittest.TestCase):
    def test_retiles_a_window_whose_follower_died(self):
        import tempfile
        with tempfile.TemporaryDirectory() as d, \
                mock.patch.object(scan, "STATE_DIR", d), \
                mock.patch.object(scan.subprocess, "run") as run:
            dead = os.path.join(d, "drag-0xabc123.pending")
            alive = os.path.join(d, "drag-0xdef456.pending")
            with open(dead, "w") as f:
                f.write(str(2**22 + 12345))
            with open(alive, "w") as f:
                f.write(str(os.getpid()))
            scan.recover_drags()
            self.assertEqual(run.call_count, 1)
            self.assertIn("address:0xabc123", run.call_args[0][0][-1])
            self.assertFalse(os.path.exists(dead))
            self.assertTrue(os.path.exists(alive))


class FloatersAbove(unittest.TestCase):
    @staticmethod
    def client(addr, floating, focus, ws=1, at=(0, 0), size=(100, 100), **kw):
        return dict(address=addr, floating=floating, focusHistoryID=focus, mapped=True,
                    hidden=False, workspace={"id": ws, "name": str(ws)}, at=list(at), size=list(size), **kw)

    def test_floating_window_covers_a_tiled_one(self):
        tiled = self.client("a", False, 5)
        float_ = self.client("b", True, 9, at=(10, 20), size=(30, 40))
        self.assertEqual(scan.floaters_above(tiled, [tiled, float_]), [[10, 20, 30, 40, "b"]])

    def test_ignores_tiled_other_workspace_hidden_and_self(self):
        win = self.client("a", False, 5)
        others = [self.client("b", False, 1), self.client("c", True, 1, ws=2),
                  dict(self.client("d", True, 1), hidden=True),
                  dict(self.client("e", True, 1), mapped=False), win]
        self.assertEqual(scan.floaters_above(win, others), [])

    def test_special_workspaces_without_ids_are_told_apart(self):
        # Hyprland 0.57: special workspaces have a name and no id.
        def special(name):
            return {"address": name, "type": "special", "name": name}
        win = dict(self.client("a", False, 5), workspace=special("special:one"))
        same = dict(self.client("b", True, 1), workspace=special("special:one"))
        other = dict(self.client("c", True, 1), workspace=special("special:two"))
        normal = self.client("d", True, 1)
        self.assertEqual([r[4] for r in scan.floaters_above(win, [win, same, other, normal])], ["b"])

    def test_window_with_no_workspace_name_matches_nothing(self):
        win = dict(self.client("a", False, 5), workspace={"id": None})
        other = dict(self.client("b", True, 1), workspace={"id": None})
        self.assertEqual(scan.floaters_above(win, [win, other]), [])

    def test_floating_pair_stacks_by_focus(self):
        top = self.client("a", True, 0)
        under = self.client("b", True, 3)
        self.assertEqual(scan.floaters_above(under, [top, under]), [[0, 0, 100, 100, "a"]])
        self.assertEqual(scan.floaters_above(top, [top, under]), [])
