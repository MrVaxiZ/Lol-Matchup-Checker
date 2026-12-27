"""GUI plumbing tests that don't need a display: log forwarding and the background job."""

import queue

import pytest

pytest.importorskip("tkinter")

from lol_matchup_checker import gui, ugg_data  # noqa: E402
from test_ugg_data import NAMES, fake_fetch  # noqa: E402


def drain(events: queue.Queue, timeout: float = 10.0):
    out = []
    while True:
        item = events.get(timeout=timeout)
        out.append(item)
        if item[0] == "done":
            return out


def test_queue_writer_splits_lines():
    q = queue.Queue()
    w = gui.QueueWriter(q)
    w.write("one\ntw")
    w.write("o\n")
    w.write("three")
    w.flush()
    assert [q.get_nowait()[1] for _ in range(3)] == ["one", "two", "three"]


def test_job_runs_counters_and_returns_results(tmp_path, monkeypatch):
    monkeypatch.setattr(ugg_data, "_get_json", fake_fetch())
    events = queue.Queue()
    gui.Job("counters", ["Darius", "--out", str(tmp_path / "c.xlsx")], events, NAMES).start()
    items = drain(events)
    kind, code, collect, stopped = items[-1]
    assert (code, stopped) == (0, False)
    assert collect["results"][0].target == "Darius"
    assert collect["excel"].exists()
    logs = [i[1] for i in items if i[0] == "log"]
    assert any(line.startswith("=== Best counters vs Darius") for line in logs)


def test_job_bad_patch_reports_error(monkeypatch):
    monkeypatch.setattr(ugg_data, "_get_json", fake_fetch())
    events = queue.Queue()
    gui.Job("counters", ["Elise", "--patch", "nope"], events).start()
    items = drain(events)
    assert items[-1][1] == 1
    assert any("invalid options" in i[1] for i in items if i[0] == "log")


def test_job_stops_at_once(monkeypatch):
    import time

    monkeypatch.setattr(ugg_data, "_get_json", lambda url: time.sleep(3))
    events = queue.Queue()
    job = gui.Job("counters", ["Darius", "--no-excel"], events, NAMES)
    job.start()
    time.sleep(0.2)
    job.stop()
    t0 = time.monotonic()
    assert drain(events)[-1] == ("done", 130, {}, True)
    assert time.monotonic() - t0 < 1


def test_settings_remember_and_forget(tmp_path):
    path = tmp_path / "settings.json"
    s = gui.Settings(path)
    assert not s.remember
    s.save(True, {"matchups": {"lane": "jg", "champs": ["Elise", "Kha'Zix"]}}, {"workers": "2"})
    again = gui.Settings(path)
    assert again.remember
    assert again.data["picks"]["matchups"]["champs"] == ["Elise", "Kha'Zix"]
    again.save(False, {"matchups": {"lane": "jg", "champs": ["Elise"]}})
    assert gui.Settings(path).data == {"remember": False}  # unticking forgets the picks


def test_settings_survive_a_broken_file(tmp_path):
    path = tmp_path / "settings.json"
    path.write_text("{not json", encoding="utf-8")
    assert gui.Settings(path).data == {}


def test_fmt_duration():
    assert gui.fmt_duration(5) == "5s"
    assert gui.fmt_duration(65) == "1m 05s"
    assert gui.fmt_duration(3725) == "1h 02m"
    assert gui.fmt_duration(-3) == "0s"


def test_chimes_are_valid_quiet_wavs():
    import io
    import struct
    import wave

    for kind in ("done", "error"):
        data = gui.make_chime(kind, rate=8000)
        with wave.open(io.BytesIO(data)) as w:
            assert (w.getnchannels(), w.getsampwidth()) == (1, 2)
            assert 1.0 < w.getnframes() / w.getframerate() < 2.0
            frames = w.readframes(w.getnframes())
        peak = max(abs(v) for v in struct.unpack(f"<{len(frames) // 2}h", frames))
        assert 0.25 * 32767 < peak < 0.4 * 32767  # audible but nowhere near full volume


def test_chosen_players_are_remembered(tmp_path):
    """The whole way: chosen for a champion, saved, and there again after a restart."""
    import tkinter as tk
    from types import SimpleNamespace

    from lol_matchup_checker.live_gui import LiveState
    try:
        root = tk.Tk()
    except tk.TclError:
        pytest.skip("no display")
    root.withdraw()

    def start():
        app = SimpleNamespace(root=root, settings=gui.Settings(tmp_path / "settings.json"), champions=[],
                              lane_by_mode={}, sel_by_mode={"matchups": []})
        state = LiveState(app)
        state.watcher.stop()
        state.name = {122: "Darius", 60: "Elise", 222: "Jinx"}.get
        return state
    try:
        s = start()
        s.set_like(122, "mid:raidergo", "RaiderGO")
        s.set_like(60, "riot:EUW1:Some One#EUW", "Some One")
        s.set_like(222, "pro:Adam", "Adam")
        s.set_like(222, "", "")  # back to all pros
        s.app.settings.save(False)  # "remember my picks" is off: that's about the other screen
        s = start()
        assert s.like_for(122) == ("mid:raidergo", "RaiderGO") and s.like_for(60) == ("riot:EUW1:Some One#EUW", "Some One")
        s.like["Jinx"] = ["All pros", "NAgurin"]  # how "All pros" used to be saved
        s.save()
        s = start()
        assert s.like_for(222) == ("", "") and s.typed == [["riot:EUW1:Some One#EUW", "Some One"]]
    finally:
        root.destroy()


def test_settings_survive_a_crash_while_saving(tmp_path, monkeypatch):
    path = tmp_path / "settings.json"
    gui.Settings(path).put("live", {"like": {"Darius": ["mid:raidergo", "RaiderGO"]}})
    write = type(path).write_text

    def power_cut(self, text, **kw):
        write(self, text[:20], **kw)
        raise KeyboardInterrupt
    monkeypatch.setattr(type(path), "write_text", power_cut)
    with pytest.raises(KeyboardInterrupt):
        gui.Settings(path).put("my_rank", "5")
    assert gui.Settings(path).data["live"]["like"]["Darius"][1] == "RaiderGO"
