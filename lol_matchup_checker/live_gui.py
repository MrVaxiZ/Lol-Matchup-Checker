"""The "Live champ select" screen of the desktop app.

Connects to the League client (lcu.Watcher), follows the draft, and shows your best pick from your
pool against your lane opponent the moment that opponent locks in. All u.gg data is loaded ahead
of time (live.LiveData), so the screen only does lookups in memory when it matters.
"""

from __future__ import annotations

import queue
import threading
import time
import tkinter as tk
from dataclasses import dataclass

from .data import CHAMP_ALIASES, Lane, champion_slug
from .live import Answer, Draft, LiveData, lobby_lane, parse_session
from .lcu import Http, Watcher
from .gui import C, FlatButton, WakingQueue
from .options_gui import OptionsWindow
from .player import team_gaps
from .builds import Behind, Build, BuildData, Fighter, Situation, is_behind
from .deeplol import SERVERS
from .ingame import Game, GameWatcher
from .build_gui import BuildView
from .rune_gui import RuneState, RuneView
from .rune_page import Full, put
from .runes import Advice, Setup
from .sheet import Button, Frame, Label, Node, Other, Sheet, paints

LANE_LABELS = {Lane.TOP: "Top", Lane.JG: "Jungle", Lane.MID: "Mid", Lane.ADC: "ADC", Lane.SUP: "Support"}
GUI_LANE_KEYS = {"top": Lane.TOP, "jg": Lane.JG, "mid": Lane.MID, "adc": Lane.ADC, "sup": Lane.SUP}
LANE_NOUNS = {Lane.TOP: "top laner", Lane.JG: "jungler", Lane.MID: "mid laner", Lane.ADC: "ADC", Lane.SUP: "support"}
PHASES = {"Lobby": "in the lobby", "Matchmaking": "in queue", "ReadyCheck": "match found", "ChampSelect": "in champ select",
          "GameStart": "game starting", "InProgress": "in game", "EndOfGame": "after the game", "None": "connected"}

IN_GAME = ("GameStart", "InProgress", "Reconnect")

HELP = {
    "order": "Best first. A win rate from few games is mostly luck, so it counts less: 58% over 100 games can rank "
             "below 56% over 2,000.\n\nGrades (your win rate):\nS+  60%+       S  55–60       A  53–55\n"
             "B  51–53       C  49–51       D  under 49%\n\nC is a skill matchup: even, it comes down to who plays better.\n\n"
             "Your games: your own results with it in your last 100 games, against anyone.",
    "safest": "You pick before your opponent, so this is how each champion does on average against everyone you could "
              "still meet. Opponents that are picked often count more; banned and taken ones don't count.\n\n"
              "Worst matchup: the common opponent it does worst against.\n\nOnce your opponent is known, this turns into "
              "the exact matchup.\n\nYour games: your own results with it in your last 100 games.",
    "team": "Based on Riot's own champion classes, once at least three teammates are known. Just a hint: it doesn't "
            "change the order of your picks. You can turn it off under ⚙ Options.",
    "usual": "How this champion does in this matchup compared with how it usually does in the lane.\n\n"
             "+8.9 = 8.9 points better than usual: the matchup itself suits it, it's not just a strong champion.",
    "build": "Only items that pros or many players really build on this champion. Which of them, and in which order, "
             "depends on both teams: their damage, tanks, healing, shields and crit, and what your own team lacks. "
             "The later the item, the more the teams decide.\n\nIt follows what everyone buys during the game. "
             "The yellow lines say why an item fits this game.",
    "damage": "Worked out from what the enemy champions usually do and what they buy. Some can go either way, like Kai'Sa: "
              "as soon as it's clear which way, the bar moves and it says so below.\n\nSomeone who's ahead counts more, "
              "supports and tanks less.",
    "behind": "Compared with whoever plays your role on the other team. The game doesn't show the enemy's gold, so it's worked out "
              "from minions, kills, assists and items.\n\nThe next two items are then cheaper ones and ones that protect you "
              "from this opponent, still only what's really built on your champion. Once you've caught up, it's the usual build again.",
    "runes": "The page the chosen player uses most, or with \"all pros\" the keystone most pros take, filled in with the most "
             "played page that has it. The ones lit up are the ones to take.\n\nImporting makes a page called \"LMC\" in League "
             "and only ever replaces that one, never your own pages without asking.\n\nItems go with runes: the build you get during the game "
             "is made for the keystone you really took.",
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
        self.w.disc = screen.app.icons.disc(size)  # kept here: tkinter forgets pictures nobody holds on to
        if self.w.disc:
            self.w.create_image(0, 0, image=self.w.disc, anchor="nw")
        else:
            self.w.create_oval(1, 1, size - 1, size - 1, fill=C["card"], outline=C["muted"])
        self.w.create_text(size / 2, size / 2 + 0.5, text="?", fill=C["text"], font=(screen.f["small"][0], 7, "bold"))
        self.tip: tk.Toplevel | None = None
        self.w.bind("<Enter>", lambda e: self.show())
        self.w.bind("<Leave>", lambda e: self.hide())
        self.w.bind("<Button-1>", lambda e: self.hide() if self.tip else self.show())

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


@dataclass
class Import:
    """How far a rune page is on its way into the League client."""
    state: str = ""  # "", "busy", "done", "full" (all pages in use), "failed"
    runes: tuple[int, ...] = ()  # which page it is
    replace: tuple[int, str] | None = None  # "full": the one of your pages that would have to go


def _champions(team: list[Fighter]) -> tuple[int, ...]:
    return tuple(sorted(f.champ["key"] for f in team))


class LiveState:
    """Everything the live screen knows. Lives as long as the app, so leaving the screen loses nothing."""

    def __init__(self, app):
        self.app = app
        self.q = WakingQueue(app.root)
        self.status = "starting"
        self.phase = "None"
        self.lobby_lane: Lane | None = None
        self.draft: Draft | None = None
        self.chosen_lane: Lane | None = None  # clicked by you (wins over detection until champ select ends)
        self.manual_enemy: str | None = None
        self.chosen_enemy: str | None = None  # clicked by you in champ select (wins over the automatic guess)
        self.shown_enemy: str | None = None
        self.last_timing = ""
        self.data: LiveData | None = None
        self.watcher = Watcher(lambda kind, data, at: self.q.put((kind, data, at)))
        self.watcher.start()
        self.game_watcher = GameWatcher(lambda game: self.q.put(("game", game, 0.0)))
        self.game: Game | None = None  # who has what, while you're in a game
        self.last_draft: Draft | None = None  # the champ select this game came from
        self.builds: BuildData | None = None
        self.record: dict[int, tuple[int, int]] = {}  # your own (wins, losses) per champion id, lately
        live = app.settings.data.get("live") or {}
        self.pools: dict[str, list[str]] = {k: list(v) for k, v in (live.get("pools") or {}).items()}
        self.saved_lane = Lane(live["lane"]) if live.get("lane") in {l.value for l in Lane} else Lane.JG
        self.on_top = tk.BooleanVar(value=bool(live.get("on_top", False)))
        self.pop_up = tk.BooleanVar(value=bool(live.get("pop_up", True)))
        self.ban_tips = tk.BooleanVar(value=bool(live.get("ban_tips", True)))
        self.team_tips = tk.BooleanVar(value=bool(live.get("team_tips", True)))
        self.build_tips = tk.BooleanVar(value=bool(live.get("build_tips", True)))
        self.behind_tips = tk.BooleanVar(value=bool(live.get("behind_tips", True)))
        self.behind_asked = bool(live.get("behind_asked"))
        self.was_behind = False  # the lane opponent was ahead a moment ago
        self.their_damage: tuple | None = None  # (enemies, (share of physical damage, who builds what)) as shown
        self.build_asked = bool(live.get("build_asked", False))
        self.rune_tips = tk.BooleanVar(value=bool(live.get("rune_tips", True)))
        self.rune_asked = bool(live.get("rune_asked", False))
        self.rune_import = tk.BooleanVar(value=bool(live.get("rune_import", False)))  # by itself, after you lock in
        self.importing = Import()
        self.imported_for: tuple | None = None  # (champion, chosen player, role) of the page that was imported by itself
        self.region = str(live.get("region") or "EUW")
        self.typed: list[list[str]] = [list(p) for p in live.get("typed") or []]  # players you typed in: [key, name]
        self.like: dict[str, list[str]] = dict(live.get("like") or {})  # champion -> the player to build like: [key, name]
        self.ban_asked = bool(live.get("ban_asked", False))  # the "keep it or never show it again?" question
        self.ensure_data()

    # ---- settings

    def save(self) -> None:
        self.app.settings.save_live({"pools": self.pools, "lane": self.saved_lane.value,
                                     "on_top": self.on_top.get(), "pop_up": self.pop_up.get(),
                                     "ban_tips": self.ban_tips.get(), "ban_asked": self.ban_asked,
                                     "team_tips": self.team_tips.get(), "build_tips": self.build_tips.get(),
                                     "build_asked": self.build_asked, "behind_tips": self.behind_tips.get(),
                                     "behind_asked": self.behind_asked, "rune_tips": self.rune_tips.get(),
                                     "rune_asked": self.rune_asked, "rune_import": self.rune_import.get(), "like": self.like, "region": self.region,
                                     "typed": self.typed})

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
            self.data = LiveData(names, version, rank=self.app.rank_id(),
                                 on_update=lambda: self.q.put(("data", None, 0.0)))
            self.data.patch_ready()
            self.builds = BuildData(self.data, self.app.champions)
            self.builds.typed = self.typed
            self.prefetch()

    def rank_changed(self) -> None:
        """Another rank was chosen, or the client told us yours."""
        if self.data and self.data.rank != self.app.rank_id():
            self.reload()

    def reload(self) -> None:
        """Start over with u.gg's data. What's saved on disk and still fresh isn't downloaded again."""
        if self.data:
            self.data.close()
            self.data = None
            self.ensure_data()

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
            if self.draft.me and self.draft.me.locked and (self.build_tips.get() or self.rune_tips.get()):
                self.prefetch_builds(self.draft.me.champion)
        if self.manual_enemy:
            names.append(self.manual_enemy)
        self.data.prefetch(list(dict.fromkeys(names)))
        if self.build_tips.get() or self.rune_tips.get():
            for name in self.pool(lane):  # who plays them, for the "build like" menu, and the player you chose
                cid = self.data.ids_by_name.get(name, 0)
                self.builds.prefetch_players(cid)
                self.builds.prefetch_person(cid, self.like_for(cid))
            self.builds.prefetch_people()

    def your_games(self, name: str) -> str:
        wins, losses = self.record.get(self.data.ids_by_name.get(name, -1), (0, 0)) if self.data else (0, 0)
        return f"{wins}W {losses}L" if wins or losses else ""

    def team_hints(self) -> list[tuple[str, list[str]]]:
        """What your team lacks, while you can still change your pick."""
        d = self.draft
        if not (self.team_tips.get() and d and d.me) or d.me.locked:
            return []
        champs = {c["key"]: c for c in self.app.champions if c.get("tags")}
        others = [champs[cid] for p in d.allies if not p.me and (cid := p.champion or p.intent) in champs]
        gone = d.banned | d.taken
        pool = set(self.pool(self.lane()[0]))
        return team_gaps(others, [c for c in champs.values() if c["name"] in pool and c["key"] not in gone])

    # ---- runes and builds

    def like_for(self, cid: int) -> tuple[str, str]:
        """The player to build like on this champion: (key, name), empty for all pros."""
        key, name = self.like.get(self.name(cid)) or ("", "")
        return key, name.removesuffix(" avatar")

    def status_of(self, cid: int) -> str:
        """Is the chosen player a pro or a streamer?"""
        key, name = self.like_for(cid)
        if not key:
            return ""
        if key.startswith("riot:"):  # anyone can call themselves Faker: it has to be the right account
            person = self.builds.people.owner(key)
            return person.status if person else ""
        person = self.builds.people.known.get(name.lower())
        return person.status if person else {"mid": "Streamer", "pro": "Pro"}.get(key.split(":")[0], "")

    def set_like(self, cid: int, key: str, name: str) -> None:
        if key:
            self.like[self.name(cid)] = [key, name]
            if key.startswith("riot:"):
                self.typed[:] = [[key, name]] + [p for p in self.typed if p[0] != key][:19]
        else:
            self.like.pop(self.name(cid), None)
        self.save()

    def prefetch_builds(self, cid: int) -> None:
        self.builds.prefetch(cid, self.like_for(cid))

    def rune_state(self) -> RuneState | None:
        """What the rune cards show."""
        return self.runes_now() if self.rune_tips.get() else None

    def runes_now(self) -> RuneState | None:
        """The runes to take, from the moment you lock in until the game starts loading. (Right before that, the
        client already drops champ select: then it's still the last one.)"""
        d = self.draft or self.last_draft
        if self.phase != "ChampSelect" or not self.data or not (d and d.me and d.me.locked):
            return None
        champ = self.builds.champions.get(d.me.champion)
        if not champ:
            return None
        cid, like = champ["key"], self.like_for(d.me.champion)
        self.prefetch_builds(cid)
        advice = self.builds.advice(cid, d.my_lane or self.lane()[0], like)
        loading = not self.builds.ready(cid, like[0]) and not self.builds.gave_up(cid, like[0])
        return RuneState(champ, advice or ("loading" if loading else "failed"))

    def import_runes(self, champ: dict, page: Setup, replace: int | None = None) -> None:
        """Make it the page in the League client. In the background; "import" comes back as an event."""
        creds, runes = self.watcher.creds, self.builds.runes
        if not self.watcher.connected or not creds or self.importing.state == "busy":
            return
        self.importing = Import("busy", page.perks)
        trees = tuple(dict.fromkeys(runes.by_id[i].tree for i in page.runes))

        def work() -> None:
            http_ = Http(creds)
            done = Import("done", page.perks)
            try:
                put(http_, champ["name"], trees, list(page.perks), replace)
            except Full as e:
                done.state, done.replace = "full", e.page
            except Exception:  # noqa: BLE001 - whatever it is, it's not in the client
                done.state = "failed"
            finally:
                http_.close()
            self.q.put(("import", done, 0.0))
        threading.Thread(target=work, daemon=True, name="import runes").start()

    def import_by_itself(self) -> None:
        """If you want that. Once for a champion, role and chosen player, so it never undoes what you change by hand."""
        d = self.draft
        if not (self.rune_import.get() and self.phase == "ChampSelect" and d and d.me and d.me.locked and self.watcher.connected):
            return
        what = (d.me.champion, self.like_for(d.me.champion)[0], d.my_lane)
        if what == self.imported_for or self.importing.state == "busy":
            return
        state = self.runes_now()
        if state and isinstance(state.advice, Advice):
            self.imported_for = what
            if self.importing.state != "done" or self.importing.runes != state.advice.page.perks:  # else you just did it
                self.import_runes(state.champ, state.advice.page)

    def situation(self) -> Situation | None:
        """Both teams in the running game. While it loads, the teams from champ select."""
        if self.phase not in IN_GAME or not self.build_tips.get() or not self.data:
            return None
        game, draft = self.game, self.last_draft
        lane = draft.my_lane if draft else None
        if game and game.me:
            known = self.builds.by_riot_id
            me = known.get(game.me.champion)
            if not me:
                return None

            def team(players) -> list[Fighter]:
                return [Fighter(known[p.champion], p.items, p.lane, self.builds.tags.get(p.riot_id.lower(), ("", "")))
                        for p in players if not p.me and p.champion in known]

            enemies = team(game.enemies)
            return Situation(Fighter(me, game.me.items), game.me.lane or lane or self.lane()[0], team(game.allies),
                             enemies, game.gold, game.seconds, game.me.keystone, self.behind(game), self.shown_damage(enemies))
        if draft and draft.me and draft.me.champion in self.builds.champions:
            by_key = self.builds.champions
            return Situation(Fighter(by_key[draft.me.champion]), lane or self.lane()[0],
                             [Fighter(by_key[p.champion]) for p in draft.allies if not p.me and p.champion in by_key],
                             [Fighter(by_key[c]) for c in draft.enemy_ids if c in by_key])
        return None

    def behind(self, game: Game) -> Behind | None:
        """Is your lane opponent clearly ahead of you?"""
        foe, items = game.opponent, self.builds.items
        champ = self.builds.by_riot_id.get(foe.champion) if foe else None
        gap = is_behind(game.me, foe, game.gold, items, self.was_behind) if champ and items and self.behind_tips.get() else None
        self.was_behind = gap is not None
        return Behind(champ, foe.items, *gap) if gap else None

    def build(self, s: Situation) -> Build | str:
        cid = s.me.champ["key"]
        self.prefetch_builds(cid)
        like = self.like_for(cid)
        build = self.builds.suggest(s, like)
        if build and s.gold is not None:
            self.their_damage = _champions(s.enemies), (build.teams.physical, build.teams.ways)
        return build or ("failed" if self.builds.gave_up(cid, like[0]) else "loading")

    def option_changed(self, var: tk.BooleanVar) -> None:
        """Switched by hand: no need to ask about it any more."""
        for tips, asked in ((self.ban_tips, "ban_asked"), (self.build_tips, "build_asked"), (self.behind_tips, "behind_asked"),
                            (self.rune_tips, "rune_asked")):
            if var is tips:
                setattr(self, asked, True)
        self.app.root.attributes("-topmost", self.on_top.get())
        self.save()
        self.import_by_itself()

    def shown_damage(self, enemies: list[Fighter]) -> tuple | None:
        """The enemies' damage as it's on the screen, if they're still the same enemies."""
        return self.their_damage[1] if self.their_damage and self.their_damage[0] == _champions(enemies) else None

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
        for row in ans.picks + ans.safest:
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
            if data == "ChampSelect" != self.phase:
                self.importing, self.imported_for = Import(), None
            self.phase = data or "None"
            if self.phase == "Lobby":
                self.app.refresh_if_old()
            if self.phase in IN_GAME:
                self.game_watcher.start()
            else:
                self.game_watcher.stop()
                self.game = None
                if self.phase != "ChampSelect":
                    self.last_draft = None
            if self.phase not in ("ChampSelect",):
                self.chosen_lane = None if self.phase in ("Lobby", "None") else self.chosen_lane
        elif kind == "lobby":
            lane = lobby_lane(data)
            if lane == self.lobby_lane:
                return False
            self.lobby_lane = lane
            self.prefetch()
        elif kind == "import":
            self.importing = data
        elif kind == "game":
            self.game = data if self.phase in IN_GAME else None
            if not self.game:
                self.was_behind, self.their_damage = False, None
            if self.game and self.builds and self.build_tips.get():
                self.builds.look_up([p.riot_id for p in self.game.allies + self.game.enemies if p.riot_id and not p.me],
                                    SERVERS.get(self.region, self.region))
        elif kind == "region":
            if not data or data == self.region:
                return False
            self.region = str(data).upper()
            self.save()
        elif kind == "player":
            rank, self.record = data
            if rank and rank != self.app.settings.data.get("my_rank"):
                self.app.settings.put("my_rank", rank)
                self.rank_changed()
        elif kind == "session":
            # ARAM has no lanes to look at; the client also sends the session again whenever its timer changes
            real = isinstance(data, dict) and not data.get("benchEnabled")
            draft = parse_session(data) if real else None
            if draft == self.draft:
                return False
            self.draft = draft
            self.last_draft = draft or self.last_draft
            if draft is None:
                self.shown_enemy = None
                self.chosen_lane = None
                self.chosen_enemy = None
            self.prefetch()
        return True

    def news(self) -> tuple[bool, float | None]:
        """Take in everything new: (should the screen redraw?, when the latest draft change reached us)."""
        self.q.woken = False
        changed, at = False, None
        try:
            while True:
                kind, data, t = self.q.get_nowait()
                if kind == "data":
                    changed = True
                elif self.handle(kind, data, t):
                    changed = True
                    if kind == "session":
                        at = t
        except queue.Empty:
            if changed:
                self.import_by_itself()
            return changed, at

    def stop(self) -> None:
        self.watcher.stop()
        self.game_watcher.stop()
        if self.data:
            self.data.close()


class LiveScreen:
    def __init__(self, app):
        self.app = app
        app.follow_league()
        self.s: LiveState = app.live
        self.f, self.px, self.C = app.f, app.px, C
        self.sig: dict[str, object] = {}
        self.build_view, self.rune_view = BuildView(self), RuneView(self)
        self.build()
        self.redraw()
        self._warm = [c["name"] for c in app.champions]
        app.root.after(200, self.warm_icons)

    # ---- layout

    def build(self) -> None:
        """Everything keeps its place from champ select to the end of the game: your team over what you should do,
        the enemy team over what that's based on."""
        app, C, px, f = self.app, self.C, self.px, self.f
        app._clear()
        bar = app._top_bar("Live", self.leave)
        self.title_lbl = bar.title
        self.status_lbl = tk.Label(bar, text="", font=f["body"], bg=C["panel"], fg=C["muted"])
        self.status_lbl.pack(side="left", padx=px(12))
        FlatButton(bar, "⚙  Options", lambda: OptionsWindow(app), bg=C["panel"], font=f["btn"], padx=px(12), pady=px(6)).pack(
            side="right", padx=px(10))

        self.timing_lbl, self.data_lbl = app.foot_left, app.foot_right

        body = tk.Frame(app.screen, bg=C["bg"])
        body.pack(fill="both", expand=True, padx=px(16), pady=(px(12), 0))
        body.grid_columnconfigure(0, weight=1, uniform="half")
        body.grid_columnconfigure(1, weight=1, uniform="half")
        body.grid_rowconfigure(2, weight=1)
        self.body = body

        # your role and pool, only there while they still matter
        self.setup = tk.Frame(body, bg=C["panel"], highlightthickness=px(1), highlightbackground=C["line"])
        self.setup_shown = False
        grid = tk.Frame(self.setup, bg=C["panel"])
        grid.pack(fill="x", padx=px(14), pady=px(10))
        grid.grid_columnconfigure(1, weight=1)
        for r, text in enumerate(("Role", "Pool")):
            tk.Label(grid, text=text, font=f["small"], fg=C["muted"], bg=C["panel"]).grid(row=r, column=0, sticky="w", padx=(0, px(14)), pady=(px(8) * r, 0))
        row = tk.Frame(grid, bg=C["panel"])
        row.grid(row=0, column=1, sticky="w")
        self.lane_btns: dict[Lane, object] = {}
        for lane, label in LANE_LABELS.items():
            b = FlatButton(row, label, lambda l=lane: self.pick_lane(l), font=f["btn"], padx=px(14), pady=px(5))
            b.pack(side="left", padx=(0, px(4)))
            self.lane_btns[lane] = b
        self.lane_src = tk.Label(row, text="", font=f["small"], fg=C["muted"], bg=C["panel"])
        self.lane_src.pack(side="left", padx=px(8))
        row = tk.Frame(grid, bg=C["panel"])
        row.grid(row=1, column=1, columnspan=2, sticky="w", pady=(px(8), 0))
        self.pool_strip = Sheet(tk.Frame(row, bg=C["panel"]))
        self.pool_strip.widget.pack(side="left")
        self.pool_var, self.pool_hint = tk.StringVar(), tk.StringVar()
        self._entry(row, self.pool_var, self.pool_hint, "+ add a champion", self.add_to_pool, width=16)
        row = tk.Frame(grid, bg=C["panel"])
        row.grid(row=0, column=2, sticky="e")
        self.enemy_var, self.enemy_hint = tk.StringVar(), tk.StringVar()
        self._entry(row, self.enemy_var, self.enemy_hint, "try an opponent", self.set_manual_enemy, width=16, side="right")

        self.teams = Sheet(tk.Frame(body, bg=C["bg"]))  # two cards, see _team_cards
        self.left = Sheet(tk.Frame(body, bg=C["panel"], highlightthickness=px(1), highlightbackground=C["line"]))
        side = self.side = tk.Frame(body, bg=C["bg"])
        self.ban_box = Sheet(tk.Frame(side, bg=C["panel"], highlightthickness=px(1), highlightbackground=C["gold_dim"],
                                      highlightcolor=C["gold_dim"]))
        self.right = Sheet(tk.Frame(side, bg=C["panel"], highlightthickness=px(1), highlightbackground=C["line"]))
        self.right.widget.pack(fill="both", expand=True)
        self.split: bool | None = None
        self.room, self.narrow = 12, False  # lines of the counter list that fit; little width: leave out what matters least
        self.right.widget.bind("<Configure>", self._resized)
        self._halves(True)

    def _halves(self, split: bool) -> None:
        """Two cards side by side, or only the left one while there's nothing to say on the right."""
        if split == self.split:
            return
        self.split, gap = split, self.px(5)
        self.left.widget.grid(row=2, column=0, columnspan=1 if split else 2, sticky="nsew" if split else "new", padx=(0, gap if split else 0))
        if split:
            self.side.grid(row=2, column=1, sticky="nsew", padx=(gap, 0))
        else:
            self.side.grid_remove()

    def _resized(self, event) -> None:
        room = max(1, (event.height - self.px(92)) // self.px(34))
        narrow = event.width < self.px(500)
        old = [self.sig.pop("counters", None)] if room != self.room else []
        if narrow != self.narrow:
            old += [self.sig.pop(part, None) for part in ("results", "counters", "header")]
        self.room, self.narrow = room, narrow
        if any(old) or "runes" in self.sig:
            self.app.root.after_idle(lambda: self.app.live_screen is self and self.redraw())

    def _show_setup(self, on: bool) -> None:
        if on != self.setup_shown:
            self.setup_shown = on
            if on:
                self.setup.grid(row=0, column=0, columnspan=2, sticky="we", pady=(0, self.px(10)))
            else:
                self.setup.grid_remove()

    def _team_cards(self) -> tuple[Node, Node]:
        """The two cards at the top, exactly as wide as the ones below them."""
        C, px, teams = self.C, self.px, self.teams
        cards = []
        for side in (0, 1):
            card = Frame(teams, bg=C["panel"], highlightthickness=px(1), highlightbackground=C["line"])
            card.grid(row=0, column=side, sticky="nsew", padx=(px(5), 0) if side else (0, px(5)))
            cards.append(card)
        for side in (0, 1):
            teams.widget.grid_columnconfigure(side, weight=1, uniform="half")
        teams.widget.grid(row=1, column=0, columnspan=2, sticky="we", pady=(0, px(10)))
        return cards[0], cards[1]

    def _team_head(self, card: Node, title: str, color: str) -> Node:
        head = Frame(card, bg=self.C["panel"])
        head.pack(fill="x", padx=self.px(14), pady=(self.px(8), 0))
        Label(head, text=title, font=self.f["btn"], fg=self.C[color], bg=self.C["panel"]).pack(side="left")
        return head

    def _team_strip(self, card: Node) -> Node:
        """Five places of the same width."""
        strip = Frame(card, bg=self.C["panel"])
        strip.pack(fill="x", padx=self.px(8), pady=(self.px(6), self.px(8)))
        for n in range(5):
            strip.grid_columnconfigure(n, weight=1, uniform="five")
        return strip

    def _player(self, strip: Node, n: int, name: str | None, border: str, title: str, title_color: str) -> Node:
        """One of the five: the portrait and the name. Returns the cell, for the line below."""
        cell = Frame(strip, bg=self.C["panel"])
        cell.grid(row=0, column=n, sticky="n")
        self._icon_tile(cell, name, self.px(42), self.C[border], self.C["panel"]).pack()
        Label(cell, text=title if len(title) <= 13 else title[:12] + "…", font=self.f["small"], fg=self.C[title_color],
              bg=self.C["panel"]).pack(pady=(self.px(2), 0))
        return cell

    def like_menu(self, parent, champ: dict, changed=lambda: None) -> tk.Menu:
        """All pros, or one of the players who play this champion a lot."""
        s, cid = self.s, champ["key"]
        for old in parent.winfo_children() if isinstance(parent, FlatButton) else ():
            old.destroy()
        menu = self.app.menu(parent)
        var = menu.chosen = tk.StringVar(menu, value=s.like_for(cid)[0])
        players = s.builds.players(cid)
        names = {p.key: p.name for p in players}
        icons, size = self.app.icons, self.px(16)

        def pick() -> None:
            s.set_like(cid, var.get(), names.get(var.get(), s.like_for(cid)[1]))
            self.redraw()
            changed()

        def add(label: str, key: str, status: str) -> None:
            menu.add_radiobutton(label="   " + label, variable=var, value=key, command=pick,
                                 image=icons.badge(status, size) or icons.blank(size), compound="left")

        menu.add_radiobutton(label="All pros", variable=var, value="", command=pick)
        menu.add_separator()
        current, name = s.like_for(cid)
        if current and current not in names:
            add(name, current, s.status_of(cid))
        for p in players[:15]:  # only who plays this champion
            add(f"{p.shown}   ·   {p.games:,} game{'s' if p.games > 1 else ''}", p.key, p.status)
        menu.add_separator()
        menu.add_command(label="More players…", command=lambda: self.pick_player(champ, changed))
        return menu

    def pick_player(self, champ: dict, changed=lambda: None) -> None:
        from .people_gui import PlayerPicker

        def picked(key: str, name: str) -> None:
            self.s.set_like(champ["key"], key, name)
            if self.app.live_screen is self:
                self.redraw()
            changed()
        self.picker = PlayerPicker(self.app, champ, self.s.builds, self.s.region, picked)

    def _entry(self, parent, var, hint_var, placeholder, on_enter, width, side="left") -> None:
        C, px, f = self.C, self.px, self.f
        box = tk.Frame(parent, bg=C["card"], highlightthickness=px(1), highlightbackground=C["line"], highlightcolor=C["gold"])
        box.pack(side=side, padx=(px(6), 0) if side == "left" else 0)
        e = tk.Entry(box, textvariable=var, bg=C["card"], fg=C["text"], insertbackground=C["text"], relief="flat",
                     font=f["body"], width=width, highlightthickness=0)
        e.pack(side="left", ipady=px(4), padx=px(6))
        hint = tk.Label(parent, textvariable=hint_var, font=f["small"], fg=C["gold"], bg=parent.cget("bg"))
        hint.pack(side=side, padx=px(6))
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
        self.app.show_home()

    def keep_runes(self, keep: bool) -> None:
        self.s.rune_asked = True
        self.s.rune_tips.set(keep)
        self.s.save()
        self.redraw()

    def keep_bans(self, keep: bool) -> None:
        self.s.ban_asked = True
        self.s.ban_tips.set(keep)
        self.s.save()
        self.redraw()

    def keep_builds(self, keep: bool) -> None:
        self.s.build_asked = True
        self.s.build_tips.set(keep)
        self.s.save()
        self.redraw()

    def keep_behind(self, keep: bool) -> None:
        self.s.behind_asked = True
        self.s.behind_tips.set(keep)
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
            for size in (26, 28, 30, 34, 42):
                self.app.icons.get(name, self.px(size))
        del self._warm[:8]
        self.app.root.after(5, self.warm_icons)

    def pump(self) -> None:
        """Something may have changed (called by the app whenever it's woken)."""
        changed, at = self.s.news()
        if changed:
            self.redraw(at=at)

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
        situation = s.situation()
        if situation:
            state = s.build(situation)
            if self._changed("build", self.build_view.key(state, situation)):
                for part in ("results", "teams", "counters", "bans", "runes"):
                    self.sig.pop(part, None)  # they're drawn over now
                self.paint_bans(lane, [])
                self._halves(True)
                self.build_view.paint_teams(situation)
                self.build_view.paint_build(state, situation)
                self.build_view.paint_why(state, situation)
            self.redraw_header(lane, source, "In game")
            return
        self.sig.pop("build", None)
        ans = s.answer()
        enemy = ans.enemy if ans else None
        d = s.data
        hints = s.team_hints()
        res_key = (lane, enemy, round(ans.enemy_chance, 2) if ans else 0, tuple(ans.candidates[:2]) if ans else (),
                   tuple((r.champion, r.win_rate, r.unavailable, r.usual) for r in ans.picks) if ans else (),
                   tuple((r.champion, r.win_rate, r.unavailable, r.worst) for r in ans.safest) if ans else (), id(s.record),
                   bool(s.draft and s.draft.me and s.draft.me.locked), s.data and s.data.rank,
                   tuple(ans.missing) if ans else (), ans.my_pick if ans else None, bool(d and d.ranking), bool(s.draft), str(hints), s.status)
        cnt_key = (lane, enemy, tuple((r.champion, r.unavailable, r.usual) for r in ans.counters) if ans else (),
                   ans.counters_loading if ans else False)
        draft_key = None if not s.draft else (tuple((p.champion, p.intent, p.locked, p.lane) for p in s.draft.allies + s.draft.enemies),
                                               enemy, s.chosen_enemy, bool(d and d.ranking))
        new_enemy = bool(enemy and enemy != s.shown_enemy and at)
        runes = s.rune_state()
        self._halves(bool(s.draft or enemy))
        if runes:
            if self._changed("runes", self.rune_view.key(runes, ans)):
                self.sig.pop("results", None)
                self.sig.pop("counters", None)
                self.rune_view.paint(runes)
                self.rune_view.paint_other(runes, ans)
        else:
            self.sig.pop("runes", None)
            if self._changed("results", res_key):
                self.paint_picks(lane, ans, hints)
        if self._changed("teams", draft_key):
            if new_enemy:  # your best pick goes up first; the team strip follows right after
                self.app.root.after(1, lambda a=ans: self.paint_teams(a))
            else:
                self.paint_teams(ans)
        if new_enemy:
            self.app.root.update_idletasks()  # count until it's really on screen
            ms = (time.perf_counter() - at) * 1000
            why = f"{enemy} locked in" if from_client else "your click"
            s.last_timing = f"⚡ {ms:.0f} ms after {why}" if not ans.missing and ans.picks else ""
            if s.draft and s.pop_up.get() and from_client and not self.app.hidden:  # hidden: you closed it to the tray
                self.pop_up()
        if enemy != s.shown_enemy:
            s.shown_enemy = enemy
        if not runes and self._changed("counters", cnt_key):
            if new_enemy:  # your best pick is already up; the longer list follows right after
                self.app.root.after(1, lambda a=ans, l=lane: self.paint_counters(l, a))
            else:
                self.paint_counters(lane, ans)
        bans = ans.bans if ans else []
        if self._changed("bans", (tuple((b.champion, b.threat) for b in bans), s.ban_asked)):
            self.paint_bans(lane, bans)
        self.redraw_header(lane, source, "Runes" if runes else "Champ select" if s.draft else "Live")

    def redraw_header(self, lane: Lane, source: str, stage: str) -> None:
        self._show_setup(stage in ("Champ select", "Live"))
        s, d = self.s, self.s.data
        loaded = frozenset(d.files) if d else frozenset()
        pool = tuple(s.pool(lane))
        head_key = (s.status, s.phase, s.lobby_lane, lane, source, pool, loaded & frozenset(pool), d and d.patch_label,
                    len(d.failed) if d else 0, d is None, self.app.rank_text(), stage, s.last_timing)
        if self._changed("header", head_key):
            self.title_lbl.configure(text=stage)
            self.timing_lbl.configure(text=s.last_timing if stage == "Champ select" else "")
            self.paint_header(lane, source, stage)

    def pop_up(self) -> None:
        root = self.app.root
        root.deiconify()
        root.lift()
        root.attributes("-topmost", True)
        if not self.s.on_top.get():
            root.after(400, lambda: root.attributes("-topmost", False))

    def paint_header(self, lane: Lane, source: str, stage: str) -> None:
        C, s = self.C, self.s
        if s.status == "waiting":
            text, color = "○  waiting for the League client", C["muted"]
        elif s.status.startswith("connected"):
            text, color = "●  " + (PHASES.get(s.phase, s.phase) if stage == "Live" else "connected"), C["green"]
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
            parts = [f"u.gg {d.patch_label}", self.app.rank_text(), *([f"loading {ready}/{len(pool)}"] if ready < len(pool) else [])]
            if d.failed:
                parts.append(f"⚠ {len(d.failed)} download(s) failed")
            self.data_lbl.configure(text="  ·  ".join(parts), fg=C["yellow"] if d.failed else C["muted"])
        self.paint_pool(lane)

    @paints("pool_strip")
    def paint_pool(self, lane: Lane) -> None:
        C, s, d = self.C, self.s, self.s.data
        pool = s.pool(lane)
        short = len(pool) > (5 if self.narrow else 8)  # only the pictures, or there'd be no room to add one
        for name in pool:
            chip = Frame(self.pool_strip, bg=C["card"], cursor="hand2")
            chip.pack(side="left", padx=(0, self.px(6)))
            parts = []
            photo = self.app.icons.get(name, self.px(22))
            if photo:
                parts.append(Label(chip, image=photo, bg=C["card"]))
            ok = d and name in d.files
            parts.append(Label(chip, text="✕" if short and photo else f"{name}  ✕", fg=C["text"] if ok else C["muted"], bg=C["card"], font=self.f["body"]))
            for p in parts:
                p.pack(side="left", padx=(self.px(4), 0), pady=self.px(2))
            for w in (chip, *parts):
                w.bind("<Button-1>", lambda e, n=name: self.remove_from_pool(n))

    def _icon_tile(self, parent, name: str | None, size: int, border: str, bg: str) -> Node:
        holder = Frame(parent, bg=border, padx=self.px(2), pady=self.px(2))
        photo = self.app.icons.get(name, size) if name else None
        Label(holder, bg=self.C["card"], width=size, height=size, bd=0, image=photo or self.app.icons.blank(1),
              text="" if photo else ((name or "?")[:2]), compound="center", fg=self.C["muted"], font=self.f["h2"]).pack()
        return holder

    @paints("teams")
    def paint_teams(self, ans: Answer | None) -> None:
        C, px, f, s = self.C, self.px, self.f, self.s
        d = s.draft
        if not d:
            self.teams.widget.grid_remove()
            return
        enemy = ans.enemy if ans else None
        chances = s.data.lane_chances(d.enemy_ids) if s.data else {}
        ours, theirs = self._team_cards()

        def below(cell: Node, text: str, color: str) -> None:
            Label(cell, text=text, font=f["small"], fg=C[color], bg=C["panel"]).pack()

        self._team_head(ours, "Your team", "teal")
        strip = self._team_strip(ours)
        order = list(LANE_LABELS)
        for n, p in enumerate(sorted(d.allies, key=lambda p: order.index(p.lane) if p.lane in order else 9)[:5]):
            cid = p.champion or p.intent
            name = s.name(cid) if cid else None
            cell = self._player(strip, n, name, "gold" if p.me else "panel", name or "picking…", "text" if p.locked else "muted")
            below(cell, "you" if p.me else LANE_LABELS.get(p.lane, ""), "gold" if p.me else "muted")

        head = self._team_head(theirs, "Enemy team", "red")
        if d.enemy_ids:
            self.help_mark(head, "roles").pack(side="right")
            Label(head, text="click again to undo" if s.chosen_enemy else "click your opponent if the guess is wrong",
                  font=f["small"], fg=C["muted"], bg=C["panel"]).pack(side="right", padx=(0, px(6)))
        strip = self._team_strip(theirs)
        for n, p in enumerate(d.enemies[:5]):
            name = s.name(p.champion) if p.champion else None
            lanes = chances.get(p.champion) or {}
            best = max(lanes, key=lanes.get) if lanes else None
            hi = bool(name and name == enemy)
            cell = self._player(strip, n, name, "gold" if hi else "panel", name or "", "text" if name else "muted")
            sure = best and lanes[best] >= 0.9
            below(cell, "your pick" if hi and s.chosen_enemy else "" if not best else LANE_LABELS[best] if sure else
                  f"{LANE_LABELS[best]}? {round(100 * lanes[best])}%", "gold" if hi else "muted")
            if name:  # enemies are clickable: "that one is my laner"
                for w in [cell, *cell.children, *cell.children[0].children]:
                    w.configure(cursor="hand2")
                    w.bind("<Button-1>", lambda e, n=name: self.choose_enemy(n))

    @paints("ban_box")
    def paint_bans(self, lane: Lane, bans) -> None:
        C, px, f = self.C, self.px, self.f
        box = self.ban_box
        if not bans:
            box.widget.pack_forget()
            return
        box.widget.pack(fill="x", pady=(0, px(10)), before=self.right.widget)
        self._card_head(box, "Ban", "what your pool struggles with most", help_key="ban")
        for i, b in enumerate(bans):
            line = Frame(box, bg=C["panel"])
            line.pack(fill="x", padx=px(12), pady=(0, px(8)))
            self._icon_tile(line, b.champion, px(30), C["gold"] if i == 0 else C["panel"], C["panel"]).pack(side="left", padx=(0, px(8)))
            Label(line, text=b.champion, font=f["h2"], fg=C["gold"] if i == 0 else C["text"], bg=C["panel"]).pack(side="left")
            mine, wr = b.worst
            Label(line, text=f"{mine} wins only {wr:.0f}%  ·  in {b.pick_rate:.0f}% of games", font=f["small"], fg=C["muted"],
                  bg=C["panel"]).pack(side="right")
        if not self.s.ban_asked:
            self.ask(box, "This is a ban suggestion.", self.keep_bans)

    def ask(self, box, what: str, answer) -> None:
        """The same line at the bottom of every new kind of suggestion, until it's answered."""
        C, px, f = self.C, self.px, self.f
        line = Frame(box, bg=C["card"])
        line.pack(side="bottom", fill="x")
        Button(line, "Never show it again", lambda: answer(False), bg=C["card"], fg=C["muted"], hover=C["hover"], font=f["small"],
               padx=px(10), pady=px(3)).pack(side="right", padx=(0, px(8)))
        Button(line, "Keep it", lambda: answer(True), bg=C["gold"], fg="#10151a", hover="#e0c48a", font=f["cell"],
               padx=px(12), pady=px(3)).pack(side="right", padx=px(4))
        Label(line, text=what, font=f["small"], fg=C["text"], bg=C["card"]).pack(side="left", padx=(px(14), 0), pady=px(8))

    def help_mark(self, parent, key: str) -> Node:
        bg = parent.cget("bg")
        return Other(parent, ("help", key, bg), lambda p: HelpTip(self, p, key, bg).w)

    def badge(self, parent, rating: str, dim: bool = False) -> Node:
        look = self.app.rating_look(rating)
        return Label(parent, **{**look, **({"bg": self.C["card"], "fg": self.C["muted"]} if dim else {})})

    def _card_head(self, parent, title: str, sub: str, icon: str | None = None, help_key: str | None = None,
                   border: str = "red") -> Node:
        C, px, f = self.C, self.px, self.f
        head = Frame(parent, bg=C["panel"])
        head.pack(fill="x", padx=px(12), pady=(px(10), px(6)))
        if icon:
            self._icon_tile(head, icon, px(34), C[border], C["panel"]).pack(side="left", padx=(0, px(10)))
        txt = Frame(head, bg=C["panel"])
        txt.pack(side="left")
        Label(txt, text=title, font=f["h1"], fg=C["text"], bg=C["panel"]).pack(anchor="w")
        subrow = Frame(txt, bg=C["panel"])
        subrow.pack(anchor="w")
        Label(subrow, text=sub, font=f["small"], fg=C["muted"], bg=C["panel"]).pack(side="left")
        if help_key:
            self.help_mark(subrow, help_key).pack(side="left", padx=px(5))
        return head

    def _say(self, parent, text: str, color: str = "muted") -> None:
        Label(parent, text=text, font=self.f["body"], fg=self.C[color], bg=self.C["panel"], wraplength=self.px(500),
              justify="left").pack(anchor="w", padx=self.px(14), pady=self.px(4))

    @paints("left")
    def paint_picks(self, lane: Lane, ans: Answer | None, hints: list[tuple[str, list[str]]]) -> None:
        s, noun, box = self.s, LANE_NOUNS[lane], self.left
        self._team_hint(hints)
        if ans and ans.safest and not ans.enemy:
            locked = bool(s.draft and s.draft.me and s.draft.me.locked)
            self._card_head(box, f"Waiting for the enemy {noun}…" if locked else "Safest pick right now",
                            f"on average, as long as the enemy {noun} isn't known", help_key="safest")
            self._safe_rows(box, ans.safest, ans.my_pick)
            return
        if ans and ans.enemy:
            chance = ("  ·  opponent chosen by you" if s.draft and s.chosen_enemy else
                      "" if ans.enemy_chance >= 0.9 else f"  ·  {round(100 * ans.enemy_chance)}% sure it's the {noun}")
            self._card_head(box, f"Your best pick vs {ans.enemy}", f"your win rate against it, best first{chance}", ans.enemy, help_key="order")
            self._rows(box, ans.picks, my_pick=ans.my_pick, usual_help=True)
            if ans.missing:
                self._say(box, "Still loading: " + ", ".join(ans.missing), "yellow")
            elif not ans.picks:
                self._say(box, f"Add the champions you play {LANE_LABELS[lane].lower()} above.", "yellow")
            return
        pool = s.pool(lane)
        ready = [n for n in pool if s.data and n in s.data.files]
        if s.draft:
            self._card_head(box, f"Waiting for the enemy {noun}…", "nobody they picked so far looks like one" if s.draft.enemy_ids else
                            "your best pick shows up here")
        else:
            self._card_head(box, "Ready for champ select" if ready and len(ready) == len(pool) else "Before champ select",
                            "this screen follows League by itself")
        if not pool:
            self._say(box, f"Add the champions you play {LANE_LABELS[lane].lower()} above. Enter adds the first match.", "yellow")
        elif len(ready) < len(pool) or not s.data.ranking:
            self._say(box, f"Loading win rates for your pool ({len(ready)} of {len(pool)})…")
        elif not s.draft:
            self._say(box, f"✓  Win rates for all {len(pool)} champions in your pool are loaded" if len(pool) > 1 else "✓  Win rates are loaded", "green")
            if s.status.startswith("connected"):
                self._say(box, "✓  Connected to League", "green")
            else:
                self._say(box, "○  Start League: this screen connects by itself")
            self._say(box, "Want to look something up now? Type a champion into \"try an opponent\".")
        Frame(box, bg=self.C["panel"], height=self.px(8)).pack()

    def _team_hint(self, hints: list[tuple[str, list[str]]]) -> None:
        """The last line of your picks: what your team is still missing."""
        if not hints:
            return
        C, px, f = self.C, self.px, self.f
        line = Frame(self.left, bg=C["panel"])
        line.pack(side="bottom", fill="x", padx=px(14), pady=(0, px(10)))
        Label(line, text="Your team has " + " and ".join(gap for gap, _who in hints) + " yet.", font=f["small"], fg=C["yellow"],
              bg=C["panel"]).pack(side="left")
        who = list(dict.fromkeys(n for _gap, names in hints for n in names
                                 if all(n in other for _g, other in hints))) or hints[0][1]
        if who:
            Label(line, text=" or ".join(", ".join(who[:3]).rsplit(", ", 1)) + " would help", font=f["small"], fg=C["muted"], bg=C["panel"]).pack(side="left")
        self.help_mark(line, "team").pack(side="left", padx=px(6))

    @paints("right")
    def paint_counters(self, lane: Lane, ans: Answer | None) -> None:
        C, px, f = self.C, self.px, self.f
        if not ans or not ans.enemy:
            middle = Frame(self.right, bg=C["panel"])
            middle.pack(expand=True)
            self._icon_tile(middle, None, px(42), C["line"], C["panel"]).pack()
            Label(middle, text="The best counters show up here as soon as your opponent is known", font=f["small"], fg=C["muted"],
                  bg=C["panel"], wraplength=px(260)).pack(pady=(px(10), 0))
            return
        self._card_head(self.right, f"Best counters vs {ans.enemy}", "their win rate against it  ·  ★ = in your pool")
        if ans.counters_loading:
            Label(self.right, text="loading…", font=f["body"], fg=C["muted"], bg=C["panel"]).pack(anchor="w", padx=px(14))
        self._rows(self.right, ans.counters[:self.room])

    def _first(self, grid, row: int, columns: int) -> str:
        """A band behind the best one. Returns its color, for what's on it."""
        band = Frame(grid, bg=self.C["card"])
        band.grid(row=row, column=0, columnspan=columns, sticky="nsew")
        band.behind = True
        return self.C["card"]

    def _name_cell(self, grid, row: int, name: str, unavailable: str, mine: bool, bg: str) -> None:
        C, f = self.C, self.f
        cell = Frame(grid, bg=bg)
        cell.grid(row=row, column=2, sticky="we", padx=self.px(5))
        color = C["gold"] if mine else C["muted"] if unavailable else C["text"]
        Label(cell, text=name, font=f["h2"], fg=color, bg=bg).pack(side="left")
        note = unavailable or ("← you" if mine else "")
        if note:
            Label(cell, text=note, font=f["small"], fg=C["gold"] if mine else C["muted"], bg=bg).pack(side="left", padx=self.px(4))

    def _rows(self, parent, rows, my_pick: str | None = None, usual_help: bool = False) -> None:
        C, px, f, app = self.C, self.px, self.f, self.app
        grid = Frame(parent, bg=C["panel"])
        grid.pack(fill="x", padx=px(8), pady=(px(4), px(8)))
        if not rows:
            return
        yours = parent is self.left and any(self.s.your_games(r.champion) for r in rows)
        for col, label in enumerate(("", "", "Champion", "Win rate", "vs usual", "" if self.narrow else "Games", "Your games" if yours else "", "")):
            cell = Frame(grid, bg=C["panel"])
            cell.grid(row=0, column=col, sticky="e" if col in (3, 4, 5, 6) else "w", padx=px(5))
            if col == 4 and usual_help:
                self.help_mark(cell, "usual").pack(side="left", padx=(0, px(4)))
            Label(cell, text=label, font=f["small"], fg=C["muted"], bg=C["panel"]).pack(side="left")
        grid.grid_columnconfigure(2, weight=1)
        n = 0
        for i, row in enumerate(rows, start=1):
            dim = bool(row.unavailable)
            if not dim:
                n += 1
            r, gold = i, not dim and n <= 1
            bg = self._first(grid, r, 8) if gold else C["panel"]
            fg = C["muted"] if dim else C["text"]
            mine = row.champion == my_pick
            Label(grid, text="" if dim else str(n), font=f["h2"], fg=C["gold"] if gold else C["muted"], bg=bg).grid(row=r, column=0, sticky="e", padx=px(5), pady=px(3))
            photo = app.icons.get(row.champion, px(30), grey=dim)
            Label(grid, image=photo, bg=bg).grid(row=r, column=1, padx=px(3)) if photo else None
            name = row.champion + (" ★" if row.in_pool and parent is self.right else "")
            self._name_cell(grid, r, name, row.unavailable, mine, bg)
            Label(grid, text=f"{row.win_rate:.2f}%", font=f["h2"], fg=fg, bg=bg).grid(row=r, column=3, sticky="e", padx=px(5))
            vs = row.vs_usual
            Label(grid, text="" if vs is None else f"{vs:+.1f}", font=f["cell"],
                     fg=C["muted"] if dim or vs is None else (C["green"] if vs >= 0 else C["red"]), bg=bg).grid(row=r, column=4, sticky="e", padx=px(5))
            Label(grid, text="" if self.narrow else f"{row.games:,}", font=f["body"], fg=C["muted"], bg=bg).grid(row=r, column=5, sticky="e", padx=px(5))
            badge = self.badge(grid, row.rating, dim)
            if yours:
                games = self.s.your_games(row.champion)
                Label(grid, text=games or "–", font=f["body"], fg=C["teal"] if games and not dim else C["muted"],
                         bg=bg).grid(row=r, column=6, sticky="e", padx=px(5))
            badge.grid(row=r, column=7, padx=px(5), pady=px(3))

    def _safe_rows(self, parent, rows, my_pick: str | None) -> None:
        """The table for when your opponent isn't known yet."""
        C, px, f, app, s = self.C, self.px, self.f, self.app, self.s
        grid = Frame(parent, bg=C["panel"])
        grid.pack(fill="x", padx=px(8), pady=(px(4), px(8)))
        grid.grid_columnconfigure(2, weight=1)
        yours = any(s.your_games(r.champion) for r in rows)

        bg = C["panel"]

        def cell(r, col, text, font, fg, sticky="w") -> None:
            Label(grid, text=text, font=font, fg=fg, bg=bg).grid(row=r, column=col, sticky=sticky, padx=px(5), pady=px(3))

        for col, label in ((2, "Champion"), (3, "Average"), (4, "Worst matchup"), (5, "Your games" if yours else "")):
            cell(0, col, label, f["small"], C["muted"], "w" if col in (2, 4) else "e")
        for r, row in enumerate(rows, start=1):  # the ones you can't pick are last
            dim, mine = bool(row.unavailable), row.champion == my_pick
            bg = self._first(grid, r, 7) if r == 1 and not dim else C["panel"]
            cell(r, 0, "" if dim else str(r), f["h2"], C["gold"] if r == 1 and not dim else C["muted"], "e")
            photo = app.icons.get(row.champion, px(30), grey=dim)
            if photo:
                Label(grid, image=photo, bg=bg).grid(row=r, column=1, padx=px(3))
            self._name_cell(grid, r, row.champion, row.unavailable, mine, bg)
            cell(r, 3, f"{row.win_rate:.1f}%", f["h2"], C["muted"] if dim else C["text"], "e")
            if row.worst:
                cell(r, 4, f"{row.worst[0]} {row.worst[1]:.1f}%", f["body"], C["muted"])
            if yours:
                games = s.your_games(row.champion)
                cell(r, 5, games or "–", f["body"], C["teal"] if games and not dim else C["muted"], "e")
            badge = self.badge(grid, row.rating, dim)
            badge.grid(row=r, column=6, padx=px(5), pady=px(3))
