"""The "Live champ select" screen of the desktop app.

Connects to the League client (lcu.Watcher), follows the draft, and shows your best pick from your
pool against your lane opponent the moment that opponent locks in. All u.gg data is loaded ahead
of time (live.LiveData), so the screen only does lookups in memory when it matters.
"""

from __future__ import annotations

import queue
import time
import tkinter as tk

from .data import CHAMP_ALIASES, Lane, champion_slug
from .live import Answer, Draft, LiveData, guess_lanes, lobby_lane, parse_session
from .lcu import Watcher
from .gui import C, FlatButton

LANE_LABELS = {Lane.TOP: "TOP", Lane.JG: "JUNGLE", Lane.MID: "MID", Lane.ADC: "ADC", Lane.SUP: "SUPPORT"}
GUI_LANE_KEYS = {"top": Lane.TOP, "jg": Lane.JG, "mid": Lane.MID, "adc": Lane.ADC, "sup": Lane.SUP}
LANE_NOUNS = {Lane.TOP: "top laner", Lane.JG: "jungler", Lane.MID: "mid laner", Lane.ADC: "ADC", Lane.SUP: "support"}
PHASES = {"Lobby": "in the lobby", "Matchmaking": "in queue", "ReadyCheck": "match found", "ChampSelect": "in champ select",
          "GameStart": "game starting", "InProgress": "in game", "EndOfGame": "after the game", "None": "connected"}
PUMP_MS = 15  # fallback check for news from the client, if the window can't be woken directly (see notify)
NEWS = "<<LeagueNews>>"


HELP = {
    "order": "Best first. A win rate from few games is mostly luck, so it counts less: 58% over 100 games can rank "
             "below 56% over 2,000.\n\nGrades (your win rate):\nS+  60%+       S  55–60       A  53–55\n"
             "B  51–53       C  49–51       D  under 49%\n\nC is a skill matchup: even, it comes down to who plays better.",
    "usual": "How this champion does in this matchup compared with how it usually does in the lane.\n\n"
             "+8.9 = 8.9 points better than usual: the matchup itself suits it, it's not just a strong champion.",
    "roles": "Champ select doesn't show the enemy's roles, so they're guessed from what each champion is usually "
             "played as. Two enemies can't share a lane: if Aatrox is top, Darius is probably the jungler.\n\n"
             "Wrong guess? Click your real opponent. Click again to go back to the guess.",
    "ban": "The champions your pool does worst against, counting how often each one is picked: banning a counter "
           "that's rarely played wastes your ban.\n\nYour teammates' picks and champions already banned are skipped.",
}


class HelpTip:
    """A small round "?" that explains something on hover (or click)."""

    def __init__(self, screen, parent, key: str, bg: str):
        self.screen, self.text = screen, HELP[key]
        size = screen.px(15)
        self.w = tk.Canvas(parent, width=size, height=size, bg=bg, highlightthickness=0, cursor="hand2")
        self.w.create_oval(1, 1, size - 1, size - 1, fill=C["line"], outline=C["muted"])
        self.w.create_text(size / 2, size / 2 + 0.5, text="?", fill=C["text"], font=(screen.f["small"][0], 7, "bold"))
        self.tip: tk.Toplevel | None = None
        self.w.bind("<Enter>", lambda e: self.show())
        self.w.bind("<Leave>", lambda e: self.hide())
        self.w.bind("<Button-1>", lambda e: self.hide() if self.tip else self.show())

    def pack(self, **kw):
        self.w.pack(**kw)
        return self

    def show(self) -> None:
        if self.tip or not self.w.winfo_exists():
            return
        px = self.screen.px
        self.tip = tk.Toplevel(self.w)
        self.tip.wm_overrideredirect(True)
        self.tip.attributes("-topmost", True)
        tk.Label(self.tip, text=self.text, justify="left", wraplength=px(330), bg=C["card"], fg=C["text"],
                 font=self.screen.f["body"], padx=px(12), pady=px(10), highlightthickness=px(1),
                 highlightbackground=C["gold_dim"]).pack()
        self.tip.update_idletasks()
        x = self.w.winfo_rootx() + px(10)
        y = self.w.winfo_rooty() + self.w.winfo_height() + px(6)
        x = min(x, self.w.winfo_screenwidth() - self.tip.winfo_width() - px(8))
        if y + self.tip.winfo_height() > self.w.winfo_screenheight():
            y = self.w.winfo_rooty() - self.tip.winfo_height() - px(6)
        self.tip.geometry(f"+{max(0, x)}+{max(0, y)}")

    def hide(self) -> None:
        if self.tip:
            self.tip.destroy()
            self.tip = None


class LiveState:
    """Everything the live screen knows. Lives as long as the app, so leaving the screen loses nothing."""

    def __init__(self, app):
        self.app = app
        self.q: queue.Queue = queue.Queue()
        self.status = "starting"
        self.phase = "None"
        self.lobby_lane: Lane | None = None
        self.draft: Draft | None = None
        self.draft_at = 0.0  # perf_counter when the latest draft reached us
        self.chosen_lane: Lane | None = None  # clicked by you (wins over detection until champ select ends)
        self.manual_enemy: str | None = None
        self.chosen_enemy: str | None = None  # clicked by you in champ select (wins over the automatic guess)
        self.shown_enemy: str | None = None
        self.last_timing = ""
        self.data: LiveData | None = None
        self.watcher = Watcher(lambda kind, data, at: self.put((kind, data, at)))
        try:  # Tcl built with threads (the normal case): other threads may wake the window directly
            self.can_wake = app.root.tk.eval("set tcl_platform(threaded)") == "1"
        except tk.TclError:
            self.can_wake = False
        self.watcher.start()
        live = app.settings.data.get("live") or {}
        self.pools: dict[str, list[str]] = {k: list(v) for k, v in (live.get("pools") or {}).items()}
        self.saved_lane = Lane(live["lane"]) if live.get("lane") in {l.value for l in Lane} else Lane.JG
        self.on_top = tk.BooleanVar(value=bool(live.get("on_top", False)))
        self.pop_up = tk.BooleanVar(value=bool(live.get("pop_up", True)))
        self.ban_tips = tk.BooleanVar(value=bool(live.get("ban_tips", True)))
        self.ban_asked = bool(live.get("ban_asked", False))  # the "keep it or never show it again?" question
        self.ensure_data()

    def put(self, item) -> None:
        """Queue news for the window and wake it right away (no polling delay)."""
        self.q.put(item)
        if self.can_wake:
            try:
                self.app.root.event_generate(NEWS, when="tail")
            except (tk.TclError, RuntimeError):
                pass

    # ---- settings

    def save(self) -> None:
        self.app.settings.save_live({"pools": self.pools, "lane": self.saved_lane.value,
                                     "on_top": self.on_top.get(), "pop_up": self.pop_up.get(),
                                     "ban_tips": self.ban_tips.get(), "ban_asked": self.ban_asked})

    def pool(self, lane: Lane) -> list[str]:
        if lane.value not in self.pools:  # first time: start from the champions picked in "Matchup sheet"
            sheet_lane = GUI_LANE_KEYS.get(self.app.lane_by_mode.get("matchups") or "")
            self.pools[lane.value] = list(self.app.sel_by_mode["matchups"]) if sheet_lane == lane else []
        return self.pools[lane.value]

    # ---- data

    def ensure_data(self) -> None:
        if self.data is None and self.app.champions and all("key" in c for c in self.app.champions):
            names = {c["key"]: c["name"] for c in self.app.champions}
            catalog = self.app.catalog  # a saved list may be from an older patch: then u.gg's patch is looked up fresh
            version = catalog.version if catalog.checked else None
            self.data = LiveData(names, version, on_update=lambda: self.put(("data", None, 0.0)))
            self.data.patch_ready()
            self.prefetch()

    def champions_changed(self) -> None:
        """Riot had a newer champion list than the saved one (a new champion, say)."""
        if self.data and self.data.set_names({c["key"]: c["name"] for c in self.app.champions}):
            self.prefetch()

    def name(self, cid: int) -> str:
        return self.data.names_by_id.get(cid, f"#{cid}") if self.data else f"#{cid}"

    def lane(self) -> tuple[Lane, str]:
        if self.chosen_lane:
            return self.chosen_lane, "picked by you"
        if self.draft and self.draft.my_lane:
            return self.draft.my_lane, "from champ select"
        if self.lobby_lane:
            return self.lobby_lane, "from the role you queued for"
        return self.saved_lane, "last used"

    def prefetch(self) -> None:
        """Load everything that could be needed next (returns at once; runs in the background)."""
        if not self.data:
            return
        lane, _ = self.lane()
        names = list(self.pool(lane))
        if self.draft:
            names += [self.name(cid) for cid in self.draft.enemy_ids]
            if self.draft.me and (self.draft.me.champion or self.draft.me.intent):
                names.append(self.name(self.draft.me.champion or self.draft.me.intent))
        if self.manual_enemy:
            names.append(self.manual_enemy)
        self.data.prefetch(list(dict.fromkeys(names)))

    def enemy(self) -> tuple[str | None, float, list[tuple[str, float]]]:
        lane, _ = self.lane()
        if self.draft and self.chosen_enemy:
            return self.chosen_enemy, 1.0, []
        if self.draft and self.draft.enemy_ids and self.data:
            return self.data.lane_opponent(self.draft, lane)
        if self.manual_enemy:
            return self.manual_enemy, 1.0, []
        return None, 0.0, []

    def answer(self) -> Answer | None:
        if not self.data:
            return None
        lane, _ = self.lane()
        enemy, chance, candidates = self.enemy()
        pool = list(self.pool(lane))
        names = list(pool)
        me = self.draft.me if self.draft else None
        my_pick = self.name(me.champion or me.intent) if me and (me.champion or me.intent) else None
        if my_pick and my_pick not in names:
            names.append(my_pick)
        ans = self.data.answer(lane, names, enemy, draft=self.draft, enemy_chance=chance, candidates=candidates)
        for row in ans.picks:
            row.in_pool = row.champion in pool
        ans.my_pick = my_pick
        d = self.draft
        ans.bans = (self.data.ban_suggestions(lane, pool, d) if d and d.my_ban == "pending" and self.ban_tips.get() else [])
        return ans

    # ---- events from the client

    def handle(self, kind: str, data, at: float) -> bool:
        """Apply one event. True if the screen should redraw."""
        if kind == "status":
            self.status = data
        elif kind == "phase":
            self.phase = data or "None"
            if self.phase not in ("ChampSelect",):
                self.chosen_lane = None if self.phase in ("Lobby", "None") else self.chosen_lane
        elif kind == "lobby":
            self.lobby_lane = lobby_lane(data)
            if self.lobby_lane:
                self.prefetch()
        elif kind == "session":
            self.draft = parse_session(data) if isinstance(data, dict) else None
            self.draft_at = at
            if self.draft is None:
                self.shown_enemy = None
                self.chosen_lane = None
                self.chosen_enemy = None
            self.prefetch()
        return True

    def stop(self) -> None:
        self.watcher.stop()
        if self.data:
            self.data.close()


class LiveScreen:
    def __init__(self, app):
        self.app = app
        if app.live is None:
            app.live = LiveState(app)
        self.s: LiveState = app.live
        self.f, self.px, self.C = app.f, app.px, C
        self.sig: dict[str, object] = {}
        self.build()
        self.redraw()
        app.root.bind(NEWS, lambda e: self.pump(reschedule=False))
        self._pump_id = app.root.after(PUMP_MS, self.pump)
        self._warm = [c["name"] for c in app.champions]
        app.root.after(200, self.warm_icons)

    # ---- layout

    def build(self) -> None:
        app, C, px, f = self.app, self.C, self.px, self.f
        app._clear()
        bar = app._top_bar("Live champ select", self.leave)
        self.status_lbl = tk.Label(bar, text="", font=f["body"], bg=C["panel"], fg=C["muted"])
        self.status_lbl.pack(side="left", padx=px(16))
        menu = tk.Menu(bar, tearoff=0, bg=C["card"], fg=C["text"], activebackground=C["hover"], activeforeground=C["text"],
                       selectcolor=C["gold"], font=f["body"], bd=0)
        menu.add_checkbutton(label="Bring the window to the front when your opponent locks in", variable=self.s.pop_up,
                             command=self.options_changed)
        menu.add_checkbutton(label="Always on top", variable=self.s.on_top, command=self.options_changed)
        menu.add_checkbutton(label="Ban suggestions", variable=self.s.ban_tips, command=self.options_changed)
        menu.add_separator()
        menu.add_checkbutton(label="Open this screen when the app starts", variable=app.start_live,
                             command=app.save_start_screen)
        opts = FlatButton(bar, "⚙  Options", None, bg=C["panel"], font=f["btn"], padx=px(12), pady=px(6))
        opts._command = lambda: menu.tk_popup(opts.winfo_rootx(), opts.winfo_rooty() + opts.winfo_height())
        opts.pack(side="right", padx=px(10))

        body = tk.Frame(app.screen, bg=C["bg"])
        body.pack(fill="both", expand=True, padx=px(18), pady=(px(10), 0))
        self.body = body

        # role + pool
        row = tk.Frame(body, bg=C["bg"])
        row.pack(fill="x")
        tk.Label(row, text="ROLE", font=f["small"], fg=C["muted"], bg=C["bg"]).pack(side="left", padx=(0, px(8)))
        self.lane_btns: dict[Lane, object] = {}
        for lane, label in LANE_LABELS.items():
            b = FlatButton(row, label, lambda l=lane: self.pick_lane(l), font=f["btn"], padx=px(14), pady=px(6))
            b.pack(side="left", padx=(0, px(5)))
            self.lane_btns[lane] = b
        self.lane_src = tk.Label(row, text="", font=f["small"], fg=C["muted"], bg=C["bg"])
        self.lane_src.pack(side="left", padx=px(8))
        self.data_lbl = tk.Label(row, text="", font=f["small"], fg=C["muted"], bg=C["bg"])
        self.data_lbl.pack(side="right")

        prow = tk.Frame(body, bg=C["bg"])
        prow.pack(fill="x", pady=(px(10), 0))
        self.pool_title = tk.Label(prow, text="", font=f["small"], fg=C["muted"], bg=C["bg"])
        self.pool_title.pack(side="left", padx=(0, px(8)))
        self.pool_strip = tk.Frame(prow, bg=C["bg"])
        self.pool_strip.pack(side="left")
        self.pool_var = tk.StringVar()
        self.pool_hint = tk.StringVar()
        self._entry(prow, self.pool_var, self.pool_hint, "+ add a champion", self.add_to_pool, width=16)

        erow = tk.Frame(prow, bg=C["bg"])
        erow.pack(side="right")
        tk.Label(erow, text="TRY AN ENEMY", font=f["small"], fg=C["muted"], bg=C["bg"]).pack(side="left")
        self.enemy_var = tk.StringVar()
        self.enemy_hint = tk.StringVar()
        self._entry(erow, self.enemy_var, self.enemy_hint, "type a name, Enter", self.set_manual_enemy, width=16)

        # teams
        self.teams = tk.Frame(body, bg=C["panel"], highlightthickness=px(1), highlightbackground=C["line"])
        self.teams.pack(fill="x", pady=(px(12), 0))

        # ban suggestion (only while you still have to ban)
        self.ban_box = tk.Frame(body, bg=C["panel"], highlightthickness=px(1), highlightbackground=C["gold_dim"])

        # results
        cols = tk.Frame(body, bg=C["bg"])
        self.cols = cols
        cols.pack(fill="both", expand=True, pady=(px(12), 0))
        cols.grid_columnconfigure(0, weight=1, uniform="c")
        cols.grid_columnconfigure(1, weight=1, uniform="c")
        cols.grid_rowconfigure(0, weight=1)
        self.left = tk.Frame(cols, bg=C["panel"], highlightthickness=px(1), highlightbackground=C["line"])
        self.left.grid(row=0, column=0, sticky="nsew", padx=(0, px(6)))
        self.right = tk.Frame(cols, bg=C["panel"], highlightthickness=px(1), highlightbackground=C["line"])
        self.right.grid(row=0, column=1, sticky="nsew", padx=(px(6), 0))

    def _entry(self, parent, var, hint_var, placeholder, on_enter, width) -> None:
        C, px, f = self.C, self.px, self.f
        box = tk.Frame(parent, bg=C["card"], highlightthickness=px(1), highlightbackground=C["line"], highlightcolor=C["gold"])
        box.pack(side="left", padx=(px(6), 0))
        e = tk.Entry(box, textvariable=var, bg=C["card"], fg=C["text"], insertbackground=C["text"], relief="flat",
                     font=f["body"], width=width, highlightthickness=0)
        e.pack(side="left", ipady=px(4), padx=px(6))
        hint = tk.Label(parent, textvariable=hint_var, font=f["small"], fg=C["gold"], bg=C["bg"])
        hint.pack(side="left", padx=px(6))
        e.insert(0, placeholder)
        e.configure(fg=C["muted"])

        def focus_in(_e):
            if e.cget("fg") == C["muted"]:
                e.delete(0, "end")
                e.configure(fg=C["text"])

        def typed(*_a):
            m = self.match(var.get()) if e.cget("fg") != C["muted"] else None
            hint_var.set(f"→ {m}  (Enter)" if m and var.get().strip() else "")

        e.bind("<FocusIn>", focus_in)
        e.bind("<Return>", lambda _e: on_enter(self.match(var.get())) or var.set(""))
        e.bind("<Escape>", lambda _e: var.set(""))
        var.trace_add("write", typed)

    def match(self, text: str) -> str | None:
        q = champion_slug(text or "")
        if not q:
            return None
        alias = CHAMP_ALIASES.get(text.strip().lower())
        names = [c["name"] for c in self.app.champions]
        if alias in names:
            return alias
        starts = [n for n in names if champion_slug(n).startswith(q)]
        return (starts or [n for n in names if q in champion_slug(n)] or [None])[0]

    # ---- actions

    def leave(self) -> None:
        self.app.show_home()  # also stops this screen's pump (see pump)

    def options_changed(self) -> None:
        self.app.root.attributes("-topmost", self.s.on_top.get())
        if self.s.ban_tips.get():
            self.s.ban_asked = True  # turned on by hand: no need to ask again
        self.s.save()
        self.redraw()

    def keep_bans(self, keep: bool) -> None:
        self.s.ban_asked = True
        self.s.ban_tips.set(keep)
        self.s.save()
        self.redraw()

    def pick_lane(self, lane: Lane) -> None:
        self.s.chosen_lane = lane if (self.s.draft or self.s.lobby_lane) else None
        self.s.saved_lane = lane
        self.s.save()
        self.s.prefetch()
        self.redraw()

    def add_to_pool(self, name: str | None) -> None:
        if not name:
            return
        pool = self.s.pool(self.s.lane()[0])
        if name not in pool:
            pool.append(name)
            self.s.save()
            self.s.prefetch()
        self.redraw()

    def remove_from_pool(self, name: str) -> None:
        pool = self.s.pool(self.s.lane()[0])
        if name in pool:
            pool.remove(name)
            self.s.save()
        self.redraw()

    def set_manual_enemy(self, name: str | None) -> None:
        if self.s.draft:  # in champ select: same as clicking an enemy
            self.s.chosen_enemy = name
        else:
            self.s.manual_enemy = name
        self.s.prefetch()
        self.redraw(at=time.perf_counter(), from_client=False)

    def choose_enemy(self, name: str) -> None:
        """Clicked an enemy: show that matchup. Clicking the same one again goes back to the automatic guess."""
        self.s.chosen_enemy = None if self.s.chosen_enemy == name else name
        self.redraw(at=time.perf_counter(), from_client=False)

    # ---- event pump

    def icons_ready(self) -> None:
        """Icons arrived after this screen was drawn (it can be the first thing the app shows)."""
        self.sig.clear()
        self.redraw()
        self._warm = [c["name"] for c in self.app.champions]
        self.app.root.after(200, self.warm_icons)

    def warm_icons(self) -> None:
        """Resize every icon ahead of time, a few per idle moment, so drawing never waits for it."""
        if self.app.live_screen is not self or not self._warm:
            return
        for name in self._warm[:8]:
            for size in (28, 34, 40):
                self.app.icons.get(name, self.px(size))
        del self._warm[:8]
        self.app.root.after(5, self.warm_icons)

    def pump(self, reschedule: bool = True) -> None:
        if self.app.live_screen is not self:  # another screen took over
            return
        changed, at = False, 0.0
        try:
            while True:
                kind, data, t = self.s.q.get_nowait()
                if kind == "data":
                    changed = True
                    continue
                changed = self.s.handle(kind, data, t) or changed
                if kind == "session":
                    at = t
        except queue.Empty:
            pass
        if changed:
            self.redraw(at=at or None)
        if reschedule:
            self._pump_id = self.app.root.after(PUMP_MS, self.pump)

    # ---- drawing

    def _changed(self, part: str, key) -> bool:
        if part in self.sig and self.sig[part] == key:
            return False
        self.sig[part] = key
        return True

    def redraw(self, at: float | None = None, from_client: bool = True) -> None:
        s = self.s
        s.ensure_data()
        lane, source = s.lane()
        ans = s.answer()
        enemy = ans.enemy if ans else None
        d = s.data
        loaded = frozenset(d.files) if d else frozenset()
        pool = tuple(s.pool(lane))
        res_key = (lane, enemy, round(ans.enemy_chance, 2) if ans else 0, tuple(ans.candidates[:2]) if ans else (),
                   tuple((r.champion, r.win_rate, r.unavailable, r.usual) for r in ans.picks) if ans else (),
                   tuple(ans.missing) if ans else (), getattr(ans, "my_pick", None), bool(d and d.ranking), bool(s.draft))
        cnt_key = (lane, enemy, tuple((r.champion, r.unavailable, r.usual) for r in ans.counters) if ans else (),
                   ans.counters_loading if ans else False)
        draft_key = None if not s.draft else (tuple((p.champion, p.intent, p.locked, p.lane) for p in s.draft.allies + s.draft.enemies),
                                               enemy, s.chosen_enemy, bool(d and d.ranking))
        new_enemy = bool(enemy and enemy != s.shown_enemy and at)
        if self._changed("results", res_key):
            self.paint_picks(lane, ans)
        if self._changed("teams", draft_key):
            if new_enemy:  # your best pick goes up first; the team strip follows right after
                self.app.root.after(1, lambda a=ans, l=lane: self.paint_teams(l, a))
            else:
                self.paint_teams(lane, ans)
        if new_enemy:
            self.app.root.update_idletasks()  # count until it's really on screen
            ms = (time.perf_counter() - at) * 1000
            why = f"{enemy} locked in" if from_client else "your click"
            s.last_timing = (f"⚡ on screen {ms:.0f} ms after {why}  ·  lookup {ans.compute_ms:.2f} ms, "
                             "nothing downloaded" if not ans.missing and ans.picks
                             else f"{enemy}: {ms:.0f} ms (some data was still loading)")
            self.timing_lbl.configure(text=s.last_timing)
            if s.draft and s.pop_up.get() and from_client:
                self.pop_up()
        if enemy != s.shown_enemy:
            s.shown_enemy = enemy
        if self._changed("counters", cnt_key):
            if new_enemy:  # your best pick is already up; the longer list follows right after
                self.app.root.after(1, lambda a=ans, l=lane: self.paint_counters(l, a))
            else:
                self.paint_counters(lane, ans)
        bans = getattr(ans, "bans", []) if ans else []
        if self._changed("bans", (tuple((b.champion, b.threat) for b in bans), s.ban_asked)):
            self.paint_bans(lane, bans)
        head_key = (s.status, s.phase, s.lobby_lane, lane, source, pool, loaded & frozenset(pool), d and d.patch_label,
                    len(d.failed) if d else 0, d is None)
        if self._changed("header", head_key):
            self.paint_header(lane, source)

    def pop_up(self) -> None:
        root = self.app.root
        root.deiconify()
        root.lift()
        root.attributes("-topmost", True)
        if not self.s.on_top.get():
            root.after(400, lambda: root.attributes("-topmost", False))

    def paint_header(self, lane: Lane, source: str) -> None:
        C, s = self.C, self.s
        if s.status == "waiting":
            text, color = "○  League client not running: start it, this screen connects by itself", C["muted"]
        elif s.status.startswith("connected"):
            text, color = "●  League: " + PHASES.get(s.phase, s.phase), C["green"]
            if s.phase == "Lobby" and s.lobby_lane:
                text += f", queued {LANE_LABELS[s.lobby_lane].lower()}"
        else:
            text, color = "…  looking for the League client", C["muted"]
        self.status_lbl.configure(text=text, fg=color)
        for l, b in self.lane_btns.items():
            if l == lane:
                b.set_colors(C["gold"], "#10151a", "#e0c48a")
            else:
                b.set_colors(C["card"], C["text"], C["hover"])
        self.lane_src.configure(text=source)
        d = s.data
        if not d:
            self.data_lbl.configure(text="loading champion list…")
        else:
            pool = s.pool(lane)
            ready = sum(1 for n in pool if n in d.files)
            parts = [f"u.gg patch {d.patch_label}", "Emerald+", f"pool ready {ready}/{len(pool)}" if pool else "no pool yet"]
            if d.failed:
                parts.append(f"⚠ {len(d.failed)} download(s) failed")
            self.data_lbl.configure(text="  ·  ".join(parts), fg=C["yellow"] if d.failed else C["muted"])
        self.pool_title.configure(text=f"YOUR {LANE_LABELS[lane]} POOL")
        for w in self.pool_strip.winfo_children():
            w.destroy()
        for name in s.pool(lane):
            chip = tk.Frame(self.pool_strip, bg=C["card"], cursor="hand2")
            chip.pack(side="left", padx=(0, self.px(6)))
            parts = []
            photo = self.app.icons.get(name, self.px(22))
            if photo:
                parts.append(tk.Label(chip, image=photo, bg=C["card"]))
            ok = d and name in d.files
            parts.append(tk.Label(chip, text=f"{name}  ✕", fg=C["text"] if ok else C["muted"], bg=C["card"], font=self.f["body"]))
            for p in parts:
                p.pack(side="left", padx=(self.px(4), 0), pady=self.px(2))
            for w in (chip, *parts):
                w.bind("<Button-1>", lambda e, n=name: self.remove_from_pool(n))

    def _icon_tile(self, parent, name: str | None, size: int, border: str, bg: str) -> tk.Label:
        holder = tk.Frame(parent, bg=border, padx=self.px(2), pady=self.px(2))
        photo = self.app.icons.get(name, size) if name else None
        lbl = tk.Label(holder, bg=self.C["card"], width=size, height=size, bd=0)
        lbl._blank = tk.PhotoImage(width=1, height=1)
        lbl.configure(image=photo or lbl._blank, text="" if photo else ((name or "?")[:2]), compound="center",
                      fg=self.C["muted"], font=self.f["h2"])
        lbl.pack()
        return holder

    def paint_teams(self, lane: Lane, ans: Answer | None) -> None:
        C, px, f, s = self.C, self.px, self.f, self.s
        for w in self.teams.winfo_children():
            w.destroy()
        d = s.draft
        if not d:
            tk.Label(self.teams, text="Teams show up here during champ select. Everything for your role is loaded "
                                      "in advance, so the answer appears the moment your opponent locks in.",
                     font=f["body"], fg=C["muted"], bg=C["panel"]).pack(padx=px(12), pady=px(14))
            return
        size = px(40)
        enemy = ans.enemy if ans else None
        chances = guess_lanes(d.enemy_ids, s.data.role_share) if s.data else {}
        for side, (title, players) in enumerate((("YOUR TEAM", d.allies), ("ENEMY TEAM", d.enemies))):
            col = tk.Frame(self.teams, bg=C["panel"])
            col.pack(side="left", fill="x", expand=True, padx=px(10), pady=px(8))
            head = tk.Frame(col, bg=C["panel"])
            head.pack(anchor="w")
            tk.Label(head, text=title, font=f["small"], fg=C["red"] if side else C["teal"], bg=C["panel"]).pack(side="left")
            if side and d.enemy_ids:
                HelpTip(self, head, "roles", C["panel"]).pack(side="left", padx=(px(5), 0))
                tk.Label(head, text="  click to change" if not s.chosen_enemy else "  click again to undo",
                         font=f["small"], fg=C["muted"], bg=C["panel"]).pack(side="left")
            strip = tk.Frame(col, bg=C["panel"])
            strip.pack(anchor="w", pady=(px(4), 0))
            for p in players:
                cid = p.champion or p.intent
                name = s.name(cid) if cid else None
                cell = tk.Frame(strip, bg=C["panel"])
                cell.pack(side="left", padx=(0, px(10)))
                if side == 0:
                    top = LANE_LABELS.get(p.lane, "?") if p.lane else "—"
                    hi = p.me
                    sub = ("YOU" if p.me else top)
                    note = name or "picking…"  # grey until locked in
                else:
                    lanes = chances.get(p.champion) or {}
                    best = max(lanes, key=lanes.get) if lanes else None
                    hi = bool(name and name == enemy)
                    sub = (f"{LANE_LABELS[best].lower()} {round(100 * lanes[best])}%" if best else "not picked")
                    if hi and s.chosen_enemy:
                        sub = "chosen by you"
                    note = name or ""
                border = C["gold"] if hi else C["panel"]
                self._icon_tile(cell, name, size, border, C["panel"]).pack()
                tk.Label(cell, text=sub, font=f["small"], fg=C["gold"] if hi else C["muted"], bg=C["panel"]).pack()
                tk.Label(cell, text=note if len(note) <= 13 else note[:12] + "…", font=f["small"],
                         fg=C["text"] if p.locked or (side and name) else C["muted"], bg=C["panel"]).pack()
                if side and name:  # enemies are clickable: "that one is my laner"
                    for w in [cell, *cell.winfo_children(), *cell.winfo_children()[0].winfo_children()]:
                        w.configure(cursor="hand2")
                        w.bind("<Button-1>", lambda e, n=name: self.choose_enemy(n))

    def paint_bans(self, lane: Lane, bans) -> None:
        C, px, f = self.C, self.px, self.f
        box = self.ban_box
        for w in box.winfo_children():
            w.destroy()
        if not bans:
            box.pack_forget()
            return
        box.pack(fill="x", pady=(px(10), 0), before=self.cols)
        row = tk.Frame(box, bg=C["panel"])
        row.pack(fill="x", padx=px(12), pady=px(8))
        tk.Label(row, text="BAN SUGGESTION", font=f["small"], fg=C["gold"], bg=C["panel"]).pack(side="left")
        HelpTip(self, row, "ban", C["panel"]).pack(side="left", padx=(px(5), px(14)))
        for i, b in enumerate(bans):
            cell = tk.Frame(row, bg=C["panel"])
            cell.pack(side="left", padx=(0, px(22)))
            self._icon_tile(cell, b.champion, px(34 if i == 0 else 26), C["gold"] if i == 0 else C["panel"], C["panel"]).pack(side="left")
            txt = tk.Frame(cell, bg=C["panel"])
            txt.pack(side="left", padx=(px(8), 0))
            tk.Label(txt, text=b.champion, font=f["h2"] if i == 0 else f["body"], fg=C["text"] if i == 0 else C["muted"],
                     bg=C["panel"]).pack(anchor="w")
            mine, wr = b.worst
            tk.Label(txt, text=f"{mine} only {wr:.1f}% vs it  ·  in {b.pick_rate:.0f}% of games" if i == 0
                     else f"{mine} {wr:.1f}%", font=f["small"], fg=C["muted"], bg=C["panel"]).pack(anchor="w")
        if not self.s.ban_asked:
            ask = tk.Frame(box, bg=C["card"])
            ask.pack(fill="x")
            tk.Label(ask, text="This is a ban suggestion, based on your pool. Keep it?", font=f["body"], fg=C["text"],
                     bg=C["card"]).pack(side="left", padx=px(12), pady=px(6))
            FlatButton(ask, "Keep it", lambda: self.keep_bans(True), bg=C["gold"], fg="#10151a", hover="#e0c48a",
                       font=f["btn"], padx=px(12), pady=px(3)).pack(side="left", padx=(px(4), px(6)))
            FlatButton(ask, "Never show it again", lambda: self.keep_bans(False), bg=C["card"], fg=C["muted"],
                       hover=C["hover"], font=f["body"], padx=px(10), pady=px(3)).pack(side="left")
            tk.Label(ask, text="(you can turn it back on under ⚙ Options)", font=f["small"], fg=C["muted"],
                     bg=C["card"]).pack(side="left", padx=px(8))

    def _card_head(self, parent, title: str, sub: str, icon: str | None = None, help_key: str | None = None) -> None:
        C, px, f = self.C, self.px, self.f
        for w in parent.winfo_children():
            w.destroy()
        head = tk.Frame(parent, bg=C["panel"])
        head.pack(fill="x", padx=px(12), pady=(px(10), px(4)))
        if icon:
            self._icon_tile(head, icon, px(34), C["red"], C["panel"]).pack(side="left", padx=(0, px(10)))
        txt = tk.Frame(head, bg=C["panel"])
        txt.pack(side="left")
        tk.Label(txt, text=title, font=f["h1"], fg=C["text"], bg=C["panel"]).pack(anchor="w")
        subrow = tk.Frame(txt, bg=C["panel"])
        subrow.pack(anchor="w")
        tk.Label(subrow, text=sub, font=f["small"], fg=C["muted"], bg=C["panel"]).pack(side="left")
        if help_key:
            HelpTip(self, subrow, help_key, C["panel"]).pack(side="left", padx=px(5))

    def paint_picks(self, lane: Lane, ans: Answer | None) -> None:
        C, px, f, s = self.C, self.px, self.f, self.s
        lane_word = LANE_LABELS[lane].lower()
        noun = LANE_NOUNS[lane]
        if not ans or not ans.enemy:
            waiting = (f"Waiting for the enemy {noun} to lock in…" if s.draft else
                       "Your best pick shows up here")
            sub = ("nobody picked so far looks like their " + noun +
                   (" (closest: " + ", ".join(f"{n} {round(100 * c)}%" for n, c in ans.candidates[:2]) + ")" if ans and ans.candidates else "")
                   if s.draft and s.draft.enemy_ids else
                   "from your pool, best first, as soon as your lane opponent is known")
            self._card_head(self.left, waiting, sub)
            pool = s.pool(lane)
            if not pool:
                tk.Label(self.left, text=f"Add the champions you play {lane_word} above (Enter adds the first match).",
                         font=f["body"], fg=C["yellow"], bg=C["panel"]).pack(anchor="w", padx=px(14), pady=px(8))
            elif s.data:
                ready = [n for n in pool if n in s.data.files]
                text = (f"✓ Ready: u.gg data for your {len(pool)} {lane_word} champions is loaded, so the answer "
                        "needs no download when it matters." if len(ready) == len(pool) and s.data.ranking
                        else f"Loading u.gg data for your {lane_word} pool ({len(ready)}/{len(pool)})…")
                tk.Label(self.left, text=text, font=f["body"], fg=C["green"] if len(ready) == len(pool) else C["muted"],
                         bg=C["panel"], wraplength=px(500), justify="left").pack(anchor="w", padx=px(14), pady=px(10))
            self._timing_line()
            return
        chance = ("  ·  chosen by you" if s.draft and s.chosen_enemy else
                  "" if ans.enemy_chance >= 0.999 else f"  ·  {round(100 * ans.enemy_chance)}% sure it's the {noun}")
        self._card_head(self.left, f"Your best pick vs {ans.enemy}",
                        f"your win rate  ·  best first{chance}",
                        ans.enemy, help_key="order")
        self._rows(self.left, ans.picks, my_pick=getattr(ans, "my_pick", None), usual_help=True)
        if ans.missing:
            tk.Label(self.left, text="still loading: " + ", ".join(ans.missing), font=f["small"], fg=C["yellow"],
                     bg=C["panel"]).pack(anchor="w", padx=px(14))
        if not ans.picks and not ans.missing:
            tk.Label(self.left, text=f"Add the champions you play {lane_word} above.", font=f["body"], fg=C["yellow"],
                     bg=C["panel"]).pack(anchor="w", padx=px(14), pady=px(8))
        self._timing_line()

    def _timing_line(self) -> None:
        self.timing_lbl = tk.Label(self.left, text=self.s.last_timing, font=self.f["small"], fg=self.C["gold"],
                                   bg=self.C["panel"], anchor="w")
        self.timing_lbl.pack(side="bottom", fill="x", padx=self.px(14), pady=(0, self.px(8)))

    def paint_counters(self, lane: Lane, ans: Answer | None) -> None:
        C, px, f = self.C, self.px, self.f
        if not ans or not ans.enemy:
            self._card_head(self.right, "Best counters", "anyone, best first: shows up with your opponent")
            return
        self._card_head(self.right, f"Best counters vs {ans.enemy}", "their win rate against it  ·  ★ = in your pool")
        if ans.counters_loading:
            tk.Label(self.right, text="loading…", font=f["body"], fg=C["muted"], bg=C["panel"]).pack(anchor="w", padx=px(14))
        self._rows(self.right, ans.counters)

    def _rows(self, parent, rows, my_pick: str | None = None, usual_help: bool = False) -> None:
        C, px, f, app = self.C, self.px, self.f, self.app
        grid = tk.Frame(parent, bg=C["panel"])
        grid.pack(fill="x", padx=px(8), pady=(px(4), px(8)))
        if not rows:
            return
        for col, label in enumerate(("", "", "Champion", "Win rate", "vs usual", "Games", "")):
            cell = tk.Frame(grid, bg=C["panel"])
            cell.grid(row=0, column=col, sticky="e" if col in (3, 4, 5) else "w", padx=px(5))
            if col == 4 and usual_help:
                HelpTip(self, cell, "usual", C["panel"]).pack(side="left", padx=(0, px(4)))
            tk.Label(cell, text=label, font=f["small"], fg=C["muted"], bg=C["panel"]).pack(side="left")
        grid.grid_columnconfigure(2, weight=1)
        n = 0
        for i, row in enumerate(rows, start=1):
            dim = bool(row.unavailable)
            if not dim:
                n += 1
            r = i
            fg = C["muted"] if dim else C["text"]
            gold = not dim and n <= 1
            mine = row.champion == my_pick
            tk.Label(grid, text="" if dim else str(n), font=f["h2"], fg=C["gold"] if gold else C["muted"], bg=C["panel"]).grid(row=r, column=0, sticky="e", padx=px(5), pady=px(2))
            photo = app.icons.get(row.champion, px(28), grey=dim)
            tk.Label(grid, image=photo, bg=C["panel"]).grid(row=r, column=1, padx=px(3)) if photo else None
            label = row.champion + (" ★" if row.in_pool and parent is self.right else "")
            label += "  (banned)" if row.unavailable == "banned" else "  (taken)" if row.unavailable == "taken" else ""
            label += "  ← your pick" if mine else ""
            tk.Label(grid, text=label, font=f["h2"], fg=C["gold"] if mine else fg, bg=C["panel"]).grid(row=r, column=2, sticky="w", padx=px(5))
            tk.Label(grid, text=f"{row.win_rate:.2f}%", font=f["h2"], fg=fg, bg=C["panel"]).grid(row=r, column=3, sticky="e", padx=px(5))
            vs = row.vs_usual
            tk.Label(grid, text="" if vs is None else f"{vs:+.1f}", font=f["cell"],
                     fg=C["muted"] if dim or vs is None else (C["green"] if vs >= 0 else C["red"]), bg=C["panel"]).grid(row=r, column=4, sticky="e", padx=px(5))
            tk.Label(grid, text=f"{row.games:,}", font=f["body"], fg=C["muted"], bg=C["panel"]).grid(row=r, column=5, sticky="e", padx=px(5))
            badge = app._rating_badge(grid, row.rating)
            if dim:
                badge.configure(bg=C["card"], fg=C["muted"])
            badge.grid(row=r, column=6, padx=px(5), pady=px(2))
