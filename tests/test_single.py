"""Only one copy of the app at a time. The parts that need Windows run on Windows only."""

import subprocess
import sys
import time
import types
from pathlib import Path

import pytest

pytest.importorskip("tkinter")

from lol_matchup_checker import single, update_gui, updater  # noqa: E402

windows = pytest.mark.skipif(sys.platform != "win32", reason="needs Windows")


@pytest.fixture
def steps(monkeypatch):
    """Pretend to be on Windows, with _take / _show_other answering from lists (the last answer repeats)."""
    monkeypatch.setattr(single, "sys", types.SimpleNamespace(platform="win32"))
    monkeypatch.setattr(single.time, "sleep", lambda s: None)

    def make(take, show):
        def answers(values):
            values = list(values)
            return lambda: values.pop(0) if len(values) > 1 else values[0]
        monkeypatch.setattr(single, "_take", answers(take))
        monkeypatch.setattr(single, "_show_other", answers(show))
        monkeypatch.setattr(single, "_ask_to_show", lambda: asked.append(1))
        return asked
    asked = []
    return make


def test_first_copy_runs_second_closes(steps):
    steps([True], [False])
    assert single.claim()
    steps([False], [True])
    assert not single.claim()


def test_waits_for_the_first_copys_window(steps):
    asked = steps([False], [False, False, True])  # both started at almost the same time, or it's in the tray
    assert not single.claim()
    assert asked == [1]


def test_started_by_windows_while_already_open(steps):
    asked = steps([False], [True])
    assert not single.claim(quiet=True) and not asked


def test_reopened_while_the_old_one_is_closing(steps):
    steps([False, False, True], [False])
    assert single.claim()


def test_never_ends_with_nothing_on_the_screen(steps, monkeypatch):
    steps([False], [False])  # the other copy hangs without a window
    assert single.claim(wait_s=0.05)
    monkeypatch.setattr(single, "_take", lambda: 1 / 0)
    assert single.claim()


@pytest.mark.parametrize("starts", [True, False])
def test_update_lets_go_before_the_new_version_starts(monkeypatch, starts):
    log = []

    def start(exe):
        log.append("start")
        if not starts:
            raise OSError

    monkeypatch.setattr(updater, "install", lambda new, exe: log.append("install"))
    monkeypatch.setattr(updater, "start", start)
    monkeypatch.setattr(single, "release", lambda: log.append("release"))
    monkeypatch.setattr(single, "claim", lambda wait_s: log.append("claim"))
    u = types.SimpleNamespace(new="new", exe="exe", release=types.SimpleNamespace(version="9"), _error=lambda m: log.append("error"),
                              app=types.SimpleNamespace(save_everything=lambda: log.append("save"), quit=lambda: log.append("close")))
    update_gui.Updates._finish(u)
    assert log == ["install", "save", "release", "start"] + (["close"] if starts else ["claim", "error"])


@windows
def test_two_real_programs():
    code = ("import sys, time, tkinter as tk\nfrom lol_matchup_checker import single\n"
            "if not single.claim(): print('closed'); sys.exit()\n"
            "r = tk.Tk(); r.title(single.TITLE); r.iconify() if 'min' in sys.argv else None\n"
            "print('running', flush=True)\n"
            "r.after(int(sys.argv[1]), lambda: (print(r.state()), r.destroy())); r.mainloop(); single.release(); time.sleep(3)")

    def run(*args):
        return subprocess.Popen([sys.executable, "-c", code, *args], stdout=subprocess.PIPE, text=True, cwd=Path(__file__).parents[1])

    first = run("4000")
    assert first.stdout.readline().strip() == "running"
    time.sleep(0.5)
    started = time.monotonic()
    assert run("0").communicate(timeout=20)[0].split() == ["closed"]
    assert time.monotonic() - started < 4
    first.stdout.readline()  # its window is closed now, but the program still runs for 3 s
    assert run("10").communicate(timeout=20)[0].split()[0] == "running"
    first.communicate(timeout=20)


@windows
def test_second_copy_brings_the_first_out_of_the_tray():
    code = ("import sys, tkinter as tk\nfrom lol_matchup_checker import single\n"
            "if not single.claim(): print('closed'); sys.exit()\n"
            "r = tk.Tk(); r.title(single.TITLE); r.withdraw(); single.listen(lambda: r.after(0, r.deiconify))\n"
            "print('hidden', flush=True)\n"
            "r.after(5000, lambda: (print(r.state()), r.destroy())); r.mainloop()")
    run = lambda: subprocess.Popen([sys.executable, "-c", code], stdout=subprocess.PIPE, text=True, cwd=Path(__file__).parents[1])  # noqa: E731
    first = run()
    assert first.stdout.readline().strip() == "hidden"
    assert run().communicate(timeout=20)[0].split() == ["closed"]
    assert first.communicate(timeout=20)[0].split() == ["normal"]
