"""The "Live champ select" screen of the desktop app.

Connects to the League client (lcu.Watcher), follows the draft, and shows your best pick from your
pool against your lane opponent the moment that opponent locks in. All u.gg data is loaded ahead
of time (live.LiveData), so the screen only does lookups in memory when it matters.
"""

from __future__ import annotations

import math
import queue
import sys
import threading
import time
import tkinter as tk
from dataclasses import dataclass
from tkinter import font as tkfont

from .data import CHAMP_ALIASES, Lane, champion_slug
from .live import SPELL_NAMES, Answer, Draft, LiveData, lobby_lane, parse_session
from .lcu import Http, Watcher
from .gui import C, FlatButton, Popup, WakingQueue
from .options_gui import OptionsWindow
from .player import team_gaps
from .builds import Behind, Build, BuildData, Fighter, Situation, far_ahead, is_behind
from .deeplol import SERVERS
from .ingame import Game, GameWatcher, QuestBoots
from . import tips
from .build_gui import BuildView
from .rune_gui import RuneState, RuneView
from .rune_page import Full, put
from .runes import Advice, Setup
from .sheet import Button, Frame, Label, Node, Other, Sheet, paints
from .spells import PARTNER, SpellAdvice
from .zest_gui import Zest

LANE_LABELS = {Lane.TOP: "Top", Lane.JG: "Jungle", Lane.MID: "Mid", Lane.ADC: "ADC", Lane.SUP: "Support"}
GUI_LANE_KEYS = {"top": Lane.TOP, "jg": Lane.JG, "mid": Lane.MID, "adc": Lane.ADC, "sup": Lane.SUP}
LANE_NOUNS = {Lane.TOP: "top laner", Lane.JG: "jungler", Lane.MID: "mid laner", Lane.ADC: "ADC", Lane.SUP: "support"}
PHASES = {"Lobby": "in the lobby", "Matchmaking": "in queue", "ReadyCheck": "match found", "ChampSelect": "in champ select",
          "GameStart": "game starting", "InProgress": "in game", "EndOfGame": "after the game", "None": "connected"}

IN_GAME = ("GameStart", "InProgress", "Reconnect")
OVER = ("WaitingForStats", "PreEndOfGame", "EndOfGame")
ZEST_BIG, ZEST_MIDDLE, ZEST_CORNER, ZEST_BAR = 230, 140, 104, 44  # how high she is: see LiveScreen.zest_spot
SMALLEST_PORTRAIT = 42  # in the team strips
FIRST_TRY_MS = 3000  # after something failed to load. Then twice as long every time, up to 30 s
ALL_MAXED = 16  # from this level on, there's nothing left to choose
REACTION_SECONDS = 5  # from seeing a summoner spell used to clicking it in the app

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
    "build": "Items that pros or many players really build on this champion (or another tank item, if all of a tank's usual ones "
             "protect from the wrong damage). Which of them, and in which order, "
             "depends on both teams: their damage, tanks, healing, shields and crit, and what your own team lacks. "
             "What you already have counts too, and so does a kill streak. "
             "The later the item, the more this decides.\n\nIt follows what everyone buys during the game. "
             "The yellow lines say why an item fits this game.",
    "tips": "What to do in this game, the most important first. If there are many, the least important ones are left out.\n\n"
            "Important: can change what you buy right now.\nUseful: good to know before the next fight.\n"
            "Info: just so you know.\n\n"
            "✕ throws a tip away: you'll never see that kind of tip again, in any game. Want it back? It's in the garbage bin under "
            "⚙ Options.",
    "garbage": "The tips you threw away with ✕ during a game. They're not shown in any game until you bring them back.",
    "spells": "How often players of your champion take these spells, in Emerald and above, also counted separately for the games "
              "against each of these enemies (LoLalytics).\n\nThe suggestion puts together what all enemies change, and looks at "
              "what your lane partner already has. That part is an estimate. The percentages are counted.",
    "skills": "Which skill players of your champion max first, second and last (R whenever you can), and where their first three points "
              "go. Counted like the summoner spells: in general and against each of these enemies. What they change together is an estimate.",
    "quest_boots": "When a bot laner's role quest is done, the boots move to a slot of their own, and the game doesn't tell apps "
                   "what's in it. The app remembers your boots and notices most purchases from your gold. If it missed them, press the button.",
    "left_out": "It's usually built on your champion, but it would do too little in this game, so another item takes its place. "
                "It's a judgment, not a measured win rate: build it anyway if you see it differently.",
    "damage": "AD = physical damage, armor protects you.\nAP = magic damage, magic resist protects you.\n"
              "TD = true damage: armor and magic resist do nothing, only more health helps.\n\n"
              "The numbers are averages from many real games of that champion (LoLalytics), not a measurement of this one: the game "
              "doesn't show what the enemies really deal. AP and TD are only counted if something in this game deals them: an "
              "ability, Ignite, an item or the keystone. Point at a number to see what.\n\n"
              "If someone builds another way than usual, or can go both ways like Shaco, there's no average for that: then it says what "
              "they deal most, from what they buy. A ~ means it's worked out with one of those in it.",
    "behind": "Compared with whoever plays your role on the other team. The game doesn't show the enemy's gold, so it's worked out "
              "from minions, kills, assists and items.\n\nThe next two items are then cheaper ones and ones that protect you "
              "from this opponent, still only what's really built on your champion. Once you've caught up, it's the usual build again.",
    "runes": "The page the chosen player uses most, or with \"all pros\" the keystone most pros take, filled in with the most "
             "played page that has it. The ones lit up are the ones to take.\n\nImporting makes a page called \"Peel\" in League "
             "and only ever replaces that one, never your own pages without asking.\n\nItems go with runes: the build you get during the game "
             "is made for the keystone you really took.",
    "roles": "Champ select doesn't show the enemy's roles, so they're guessed from what each champion is usually "
             "played as. Two enemies can't share a lane: if Aatrox is top, Darius is probably the jungler.\n\n"
             "Wrong guess? Click your real opponent. Click again to go back to the guess.",
    "ban": "The champions your pool does worst against, counting how often each one is picked: banning a counter "
           "that's rarely played wastes your ban.\n\nYour teammates' picks and champions already banned are skipped.",
}


def clock(seconds: float) -> str:
    """Like the game writes it: 14:05."""
    return f"{int(seconds) // 60}:{int(seconds) % 60:02d}"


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
        self.tip = Popup(screen.px)
        self.w.bind("<Enter>", lambda e: self.show())
        self.w.bind("<Leave>", lambda e: self.tip.hide())
        self.w.bind("<Button-1>", lambda e: self.tip.hide() if self.tip.open() else self.show())

    def show(self) -> None:
        px = self.screen.px
        self.tip.show(self.w, self.text, lambda box: tk.Label(
            box, text=self.text, justify="left", wraplength=px(330), bg=C["card"], fg=C["text"], font=self.screen.f["body"],
            padx=px(12), pady=px(10)).pack())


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
        self.game: Game | None = None  # who has what. Stays after the game, until the next champ select or "Refresh"
        self.over = False  # that game is over, for sure
        self.won: bool | None = None  # and whether you won it. None: not known for sure
        self.was_ahead = False  # far ahead a moment ago
        self.zest_did: set[str] = set()  # what Zest does only once in a game
        self.latest_game: Game | None = None  # the same, but not forgotten: to know a new one from the same one again
        self.quest_boots = QuestBoots()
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
        self.spell_timers = tk.BooleanVar(value=bool(live.get("spell_timers", False)))  # click a summoner spell to time it
        self.timers: dict[tuple[str, str], int] = {}  # (whose, summoner spell) -> when it's back, on the game's clock
        self.advice_tips = tk.BooleanVar(value=bool(live.get("advice_tips", True)))
        self.advice_asked = bool(live.get("advice_asked", False))
        self.garbage: list[str] = [k for k in live.get("garbage") or [] if isinstance(k, str)]  # kinds of tips you never want to see again
        self.was_behind = False  # the lane opponent was ahead a moment ago
        self.their_damage: tuple | None = None  # (enemies, (share of physical damage, each one's mix)) a moment ago
        self.build_asked = bool(live.get("build_asked", False))
        self.rune_tips = tk.BooleanVar(value=bool(live.get("rune_tips", True)))
        self.rune_asked = bool(live.get("rune_asked", False))
        self.spell_tips = tk.BooleanVar(value=bool(live.get("spell_tips", True)))
        self.spell_asked = bool(live.get("spell_asked", False))
        self.skill_tips = tk.BooleanVar(value=bool(live.get("skill_tips", True)))
        self.skill_asked = bool(live.get("skill_asked", False))
        self.mascot = tk.BooleanVar(value=bool(live.get("mascot", True)))
        self.rune_import = tk.BooleanVar(value=bool(live.get("rune_import", False)))  # by itself, after you lock in
        self.importing = Import()
        self.imported_for: tuple | None = None  # (champion, chosen player, role) of the page that was imported by itself
        self.region = str(live.get("region") or "EUW")
        self.typed: list[list[str]] = [list(p) for p in live.get("typed") or []]  # players you typed in: [key, name]
        # champion -> the player to build like: [key, name]. ("All pros" was saved as if it were a player's key)
        self.like: dict[str, list[str]] = {c: list(p) for c, p in (live.get("like") or {}).items() if ":" in p[0]}
        self.ban_asked = bool(live.get("ban_asked", False))  # the "keep it or never show it again?" question
        self.ensure_data()

    # ---- settings

    def save(self) -> None:
        self.app.settings.save_live({"pools": self.pools, "lane": self.saved_lane.value,
                                     "on_top": self.on_top.get(), "pop_up": self.pop_up.get(),
                                     "ban_tips": self.ban_tips.get(), "ban_asked": self.ban_asked,
                                     "team_tips": self.team_tips.get(), "build_tips": self.build_tips.get(),
                                     "build_asked": self.build_asked, "behind_tips": self.behind_tips.get(),
                                     "behind_asked": self.behind_asked,
                                     "advice_tips": self.advice_tips.get(), "advice_asked": self.advice_asked, "garbage": self.garbage,
                                     "rune_tips": self.rune_tips.get(), "spell_tips": self.spell_tips.get(), "spell_asked": self.spell_asked,
                                     "skill_tips": self.skill_tips.get(), "skill_asked": self.skill_asked,
                                     "mascot": self.mascot.get(), "rune_asked": self.rune_asked, "rune_import": self.rune_import.get(), "spell_timers": self.spell_timers.get(), "like": self.like, "region": self.region,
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
            if self.build_tips.get():  # so it's there when the game starts
                for cid in self.draft.enemy_ids:
                    self.builds.prefetch_damage(cid)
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
                self.builds.prefetch_players(cid, "later")
                self.builds.prefetch_person(cid, self.like_for(cid), "later")
            self.builds.prefetch_people()

    def trouble(self) -> bool:
        """Did something fail to load that's worth another try?"""
        return bool(self.data and (self.data.trouble() or self.builds.trouble()))

    def retry(self) -> None:
        """Ask again for what's needed now and failed."""
        self.prefetch()
        s = self.situation()
        if s:
            self.prefetch_builds(s.me.champ["key"])
            for f in s.enemies:
                self.builds.prefetch_damage(f.champ["key"])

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
                self.typed[:] = [[key, name]] + [p for p in self.typed if p[0].lower() != key.lower()][:19]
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
        state = RuneState(champ, advice or ("loading" if loading else "failed"), have=frozenset(d.me.spells))
        if self.spell_tips.get() or self.skill_tips.get():
            lane, foe = d.my_lane or self.lane()[0], self.enemy()[0]
            opponent = next((c for c in d.enemy_ids if foe and self.name(c) == foe), 0)
            enemies = {c: lane if c == opponent else None for c in d.enemy_ids}
            self.builds.prefetch_played(cid, lane, enemies)
            if self.spell_tips.get():
                state.spells = self.spells_now(d, cid, lane, enemies)
            if self.skill_tips.get():
                self.builds.prefetch_abilities(cid)
                state.skills = self.builds.skill_advice(cid, lane, enemies)
        return state

    def spells_now(self, d: Draft, cid: int, lane: Lane, enemies: dict[int, Lane | None]) -> SpellAdvice | str:
        """Which summoner spells to take against the enemies that are known so far."""
        other = next((p for p in d.allies if not p.me and p.champion and p.lane and p.lane == PARTNER.get(lane)), None)
        return self.builds.spell_advice(cid, lane, enemies, (self.name(other.champion), other.spells) if other else ("", ()))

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

    # ---- summoner spells you've seen someone use

    def can_time(self, spell: str) -> bool:
        """Smite has charges, so there's nothing to wait for."""
        return bool(self.spell_timers.get() and self.game and not self.over and self.builds.cooldowns.get(spell, 0) > 60)

    def click_spell(self, who: str, spell: str) -> None:
        """It was just used. Or, if its timer is running, that was a mistake."""
        if self.timers.pop((who, spell), None) is None and self.can_time(spell):
            self.timers[who, spell] = round(self.game.clock) + self.builds.cooldowns[spell] - REACTION_SECONDS

    def spell_left(self, who: str, spell: str) -> int:
        """Seconds until it's back, 0 if no timer is running."""
        back = self.timers.get((who, spell))
        if back is None or not self.game:
            return 0
        left = math.ceil(back - self.game.clock)
        if left <= 0:
            del self.timers[who, spell]
        return max(0, left)

    # ---- the game: running, over, or gone

    def playing(self) -> bool:
        """Are you in a game, from the loading screen on?"""
        return self.phase in IN_GAME or bool(self.game and not self.over and not self.game.lost)

    def stage(self) -> str:
        if self.over:
            return "Game ended"
        return "Disconnected" if self.phase == "Reconnect" or self.game and self.game.lost else "In game"

    def forget_game(self) -> None:
        self.game, self.over, self.won = None, False, None
        self.was_behind, self.their_damage = False, None
        self.was_ahead, self.zest_did = False, set()

    def phase_changed(self, phase: str) -> None:
        """What's shown of a game stays when it's over or the connection is lost, until a new one starts."""
        before, self.phase = self.phase, phase
        if phase == "ChampSelect":
            self.timers.clear()
            self.forget_game()
        elif phase in IN_GAME and self.game and (
                before not in IN_GAME and self.over or phase == "GameStart" != before):  # a new one, without champ select
            self.forget_game()
            self.last_draft = None
        elif phase in OVER and self.game:
            self.over = True
            self.timers.clear()
        if phase in IN_GAME:
            self.game_watcher.start()
        elif phase == "ChampSelect" or self.over or not self.game:
            self.game_watcher.stop()
        # else: the League client may be gone while the game goes on, so keep looking
        if phase not in IN_GAME and phase != "ChampSelect" and not self.game:
            self.last_draft = None

    def game_seen(self, game: Game | None) -> bool:
        if game is None or not (self.phase in IN_GAME or self.game):
            return False
        last = self.latest_game
        if not last or [p.champion for p in last.allies + last.enemies] != [p.champion for p in game.allies + game.enemies] or (
                game.clock < last.clock - 60):  # another game
            self.timers.clear()
            self.was_behind, self.their_damage = False, None
            self.won, self.was_ahead, self.zest_did = None, False, set()
            self.quest_boots = QuestBoots()
        self.quest_boots.follow(game, self.builds.items if self.builds else None)
        self.game = self.latest_game = game
        if game.over:
            self.over = True
            self.timers.clear()
            self.ended(game.won)
        if self.builds and self.build_tips.get():
            self.builds.look_up([p.riot_id for p in game.allies + game.enemies if p.riot_id and not p.me],
                                SERVERS.get(self.region, self.region))
        return True

    def ended(self, won: bool | None) -> None:
        """The game or the League client says who won. If they ever disagree, nobody knows."""
        if won is None or not self.over:
            return
        self.won = won if self.won in (None, won) else None

    def mood(self, situation: Situation | None) -> str:
        """What Zest is up to: one of her pictures' names, or "" if she's switched off."""
        if not self.mascot.get():
            return ""
        if self.phase == "ChampSelect":
            return "champ-select"
        if self.game and self.over:
            return {True: "win", False: "lose"}.get(self.won, "calm")
        if not situation:
            return "calm" if self.playing() else "waiting"
        if self.stage() == "Disconnected":
            return "disconnected"
        if situation.gold is None or not self.builds.items:
            return "calm"  # still loading
        self.was_ahead = far_ahead(situation, self.builds.items, self.was_ahead)
        return "behind" if situation.behind else "far-ahead" if self.was_ahead else "calm"

    def refresh(self) -> None:
        """Start afresh: forget a game that's over or gone, ask League for everything again, and try the sites again."""
        if self.game and self.phase in IN_GAME and self.stage() == "In game":  # it's running: nothing to forget
            if self.data and self.data.unfinished():
                self.reload()  # whatever something hangs on, it's gone then
            elif self.builds:
                self.builds.try_again()
        else:
            self.forget_game()
            self.last_draft = self.draft
            self.game_watcher.stop()
            if self.phase in IN_GAME:
                self.game_watcher.start()
            self.reload()
        self.watcher.refresh()

    def situation(self) -> Situation | None:
        """Both teams in the running game. While it loads, the teams from champ select."""
        if self.phase == "ChampSelect" or not (self.phase in IN_GAME or self.game) or not self.build_tips.get() or not self.data:
            return None
        game, draft = self.game, self.last_draft
        lane = draft.my_lane if draft else None
        if game and game.me:
            known = self.builds.by_riot_id
            me = known.get(game.me.champion)
            if not me:
                return None

            def team(players) -> list[Fighter]:
                return [Fighter(known[p.champion], p.items, p.lane, p.spells, p.keystone, p.trees,
                                self.builds.tags.get(p.riot_id.lower(), ("", "")))
                        for p in players if not p.me and p.champion in known]

            enemies = team(game.enemies)
            return Situation(Fighter(me, game.me.items, spells=game.me.spells), game.me.lane or lane or self.lane()[0], team(game.allies),
                             enemies, game.gold, game.seconds, game.me.keystone, self.behind(game), game.me.runes,
                             self.shown_damage(enemies), streak=game.me.streak, full=game.me.full, quest_done=game.me.quest_done,
                             normal_boots=not game.me.quest_done and any(i.boots for c in game.me.items if (i := self.builds.items and self.builds.items.by_id.get(c))))
        if draft and draft.me and draft.me.champion in self.builds.champions:
            by_key = self.builds.champions
            return Situation(Fighter(by_key[draft.me.champion], spells=draft.me.spells), lane or self.lane()[0],
                             [Fighter(by_key[p.champion], spells=p.spells) for p in draft.allies if not p.me and p.champion in by_key],
                             [Fighter(by_key[c]) for c in draft.enemy_ids if c in by_key])
        return None

    def have_boots(self) -> None:
        """You said so: after the bot lane quest the game doesn't show them (ingame.QuestBoots)."""
        self.quest_boots.say()
        me, items = self.game and self.game.me, self.builds.items
        if me and items:
            me.quest_done = True
            me.items = [i for i in me.items if i not in items.by_id or not items.by_id[i].boots]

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
        if self.spell_timers.get():
            self.builds.prefetch_cooldowns()
        for f in s.enemies:
            self.builds.prefetch_damage(f.champ["key"])
        like = self.like_for(cid)
        build = self.builds.suggest(s, like)
        if build and s.gold is not None and self.advice_tips.get():
            build.tips = tips.tips(s, build, self.builds.items, self.garbage)
        if build and self.skill_tips.get() and not (self.game and self.game.me and self.game.me.level >= ALL_MAXED):
            enemies = {f.champ["key"]: s.lane if f.lane == s.lane else None for f in s.enemies}
            self.builds.prefetch_played(cid, s.lane, enemies)
            self.builds.prefetch_abilities(cid)
            advice = self.builds.skill_advice(cid, s.lane, enemies)
            build.skills = None if isinstance(advice, str) else advice.choices[0]
        if build and s.gold is not None:
            self.their_damage = _champions(s.enemies), (build.teams.physical, build.teams.mixes)
        return build or ("failed" if self.builds.gave_up(cid, like[0]) else "loading")

    def option_changed(self, var: tk.BooleanVar) -> None:
        """Switched by hand: no need to ask about it any more."""
        for switch, asked in ((self.ban_tips, "ban_asked"), (self.build_tips, "build_asked"), (self.behind_tips, "behind_asked"), (self.advice_tips, "advice_asked"),
                            (self.rune_tips, "rune_asked"), (self.spell_tips, "spell_asked"), (self.skill_tips, "skill_asked")):
            if var is switch:
                setattr(self, asked, True)
        if not self.spell_timers.get():
            self.timers.clear()
        self.app.root.attributes("-topmost", self.on_top.get())
        self.save()
        self.app.mascot_changed()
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
            self.phase_changed(data or "None")
            if self.phase == "Lobby" and not self.game:
                self.app.refresh_if_old()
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
            return self.game_seen(data)
        elif kind == "result":
            self.ended(data)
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
                try:
                    if kind == "data":
                        changed = True
                    elif self.handle(kind, data, t):
                        changed = True
                        if kind == "session":
                            at = t
                except Exception:  # noqa: BLE001 - one thing went wrong: write it down, and go on with the rest
                    self.app.root.report_callback_exception(*sys.exc_info())
                    changed = True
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
        self.next_second: str | None = None  # the running timers' next look
        self.next_try: str | None = None  # something failed to load: when to try again
        self.try_after = FIRST_TRY_MS
        self.build_view, self.rune_view = BuildView(self), RuneView(self)
        self.tip = Popup(self.px)
        self.empty_middle: Node | None = None  # room for Zest on the right, while there are no counters to show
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
        self.refresh_btn = FlatButton(bar, "↻  Refresh", self.refresh, bg=C["panel"], font=f["btn"], padx=px(12), pady=px(6))
        self.refresh_btn.pack(side="right")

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
        self.tight = False  # no room for a time next to a summoner spell
        self.right_height = self.px(460)
        self.time_fonts = self.app.time_fonts
        self.kind = ""  # what the screen shows: that decides how much room there is
        self.room, self.narrow = 12, False  # lines of the counter list that fit; little width: leave out what matters least
        self.zest = Zest(self)
        self.right.widget.bind("<Configure>", self._resized)
        body.bind("<Configure>", self.zest.look_around)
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
        self.zest.look_around()
        self._measured(event.width, event.height)

    def _measured(self, width: int, height: int) -> None:
        sizes = max(1, (height - self.px(92)) // self.px(34)), width < self.px(500), width < self.px(535), height
        if len(self.app.live_sizes) > 100:  # (the window's border is being dragged)
            self.app.live_sizes.clear()
        self.app.live_sizes[self._size_key()] = sizes
        if self._take_sizes(sizes) and self.sig:
            self.app.root.after_idle(lambda: self.app.live_screen is self and self.redraw())

    def _size_key(self) -> tuple:
        return self.kind, self.app.screen.winfo_width(), self.app.screen.winfo_height()

    def _take_sizes(self, sizes: tuple) -> bool:
        """How big the card on the right is. True if that's new."""
        room, narrow, tight, height = sizes
        if sizes == (self.room, self.narrow, self.tight, self.right_height):
            return False
        if room != self.room:
            self.sig.pop("counters", None)
        if narrow != self.narrow:
            for part in ("results", "counters", "header"):
                self.sig.pop(part, None)
        self.room, self.narrow, self.tight, self.right_height = sizes
        return True

    def _expect(self, kind: str) -> None:
        """This is shown now. If it was before, in a window of this size, it's known how much room there will be: then
        nothing has to be drawn a second time once everything has its place."""
        if kind != self.kind:
            self.kind = kind
            sizes = self.app.live_sizes.get(self._size_key())
            if sizes and self._take_sizes(sizes):
                self.app.root.after(30, self._check_sizes)

    def _check_sizes(self) -> None:
        """Was that right? (If the card didn't change its size at all, nobody would say so.)"""
        if self.app.live_screen is self and self.right.widget.winfo_width() > 1:
            self._measured(self.right.widget.winfo_width(), self.right.widget.winfo_height())

    def current(self) -> bool:
        return self.app.live_screen is self

    def done_once(self) -> set[str]:
        return self.s.zest_did

    def zest_spot(self, mood: str) -> tuple[int, str, tuple]:
        """Where there's room for Zest: (her height, the color behind her, where to put her). As big as fits: in the middle
        of an empty screen or card, else in the free corner below what's on the right, else in the bar at the top."""
        px, C, right = self.px, self.C, self.right.widget
        if not self.split:
            top = self.left.widget.winfo_y() + self.left.widget.winfo_height()
            room = self.body.winfo_height() - top
            if room >= px(120):
                return min(px(ZEST_BIG), int(0.8 * room) // 8 * 8), C["bg"], (("in_", self.body), ("relx", 0.5), ("rely", 0), ("x", 0), (
                    "y", top + room // 2), ("anchor", "center"))
        elif self.empty_middle and any(self.empty_middle in n.everything() for n in self.right.shown):
            return px(ZEST_MIDDLE), C["panel"], (("in_", self.empty_middle.widget), ("relx", 0.5), ("rely", 0.5), ("x", 0), ("y", 0), ("anchor", "center"))
        elif right.winfo_height() - right.winfo_reqheight() >= px(ZEST_CORNER + 14) and not any(
                n.where.get("side") == "bottom" or n.where.get("expand") for n in self.right.shown):
            return px(80 if mood == "calm" else ZEST_CORNER), C["panel"], (("in_", right), ("relx", 1.0), ("rely", 1.0), ("x", -px(14)), ("y", -px(8)), ("anchor", "se"))
        gap = self.refresh_btn.winfo_x() - self.status_lbl.winfo_x() - self.status_lbl.winfo_reqwidth()
        bar = self.refresh_btn.master.winfo_height()  # with Windows' font it's lower than she'd like
        if gap < px(100) or bar < px(20):
            return 0, "", ()
        return min(px(ZEST_BAR), bar), C["panel"], (("in_", self.refresh_btn), ("relx", 0.0), ("rely", 0.5), ("x", -px(12)), ("y", 0), ("anchor", "e"))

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

    def spells_loaded(self, spells) -> bool:
        """Are the pictures of these summoner spells there? If not, get them."""
        missing = [x for x in {spell.rstrip("+") for spell in spells} if champion_slug(f"spell {x}") not in self.app.icons.raw]
        for spell in missing:
            if self.s.builds:
                self.s.builds.spell_icon(spell, lambda name, data: self.app.events.put(("icon", name, data)))
        return not missing

    def _team_strip(self, card: Node) -> Node:
        """Five places of the same width."""
        strip = Frame(card, bg=self.C["panel"])
        strip.pack(fill="x", padx=self.px(8), pady=(self.px(6), self.px(8)))
        for n in range(5):
            strip.grid_columnconfigure(n, weight=1, uniform="five")
        return strip

    def time_font(self, width: int) -> tuple:
        """The biggest one in which a time like 4:07 isn't wider than this: cut off, it would be a wrong time."""
        if width not in self.time_fonts:
            family = self.f["cell"][0]
            sizes = range(self.px(14), 5, -1)  # in pixels: that's what a negative size means
            self.time_fonts[width] = next(((family, -n, "bold") for n in sizes if tkfont.Font(font=(family, -n, "bold")).measure("0:00") <= width - 2),
                                          (family, -6, "bold"))
        return self.time_fonts[width]

    def portrait(self, biggest: int) -> int:
        """How big the portraits in the team strips can be, so that five of them fit next to their summoner spells."""
        px = self.px
        width = self.teams.widget.master.winfo_width()
        if width <= 1:  # not on the screen yet: this is how wide it will be
            width = self.app.screen.winfo_width() - 2 * px(16)
        if width <= 1:
            return SMALLEST_PORTRAIT
        room = ((width / 2 - px(5) - px(18)) / 5 - px(14)) / 1.5  # (the spells are half as big)
        return min(biggest, max(SMALLEST_PORTRAIT, int(room * 100 / px(100)) // 4 * 4))

    def _player(self, strip: Node, n: int, name: str | None, border: str, title: str, title_color: str, spells=(), whose: str = "",
                size: int = SMALLEST_PORTRAIT) -> Node:
        """One of the five: the portrait, the summoner spells and the name. Returns the cell, for the line below.
        whose: the summoner spells can be clicked to time them."""
        cell = Frame(strip, bg=self.C["panel"])
        cell.grid(row=0, column=n, sticky="n")
        top = Frame(cell, bg=self.C["panel"])
        top.pack()
        self._icon_tile(top, name, self.px(size), self.C[border], self.C["panel"]).pack(side="left")
        if spells:
            column = Frame(top, bg=self.C["panel"])
            column.pack(side="left", padx=(self.px(3), 0))
            small = self.px(size // 2)
            for k, spell in enumerate(spells[:2]):
                spell = spell.rstrip("+")
                left = self.s.spell_left(whose, spell) if whose else 0
                photo = self.app.icons.get(f"spell {spell}", small, grey=bool(left)) or self.app.icons.blank(small)
                # the countdown is written on the picture, which keeps its size: so nothing moves when one starts
                time_ = {"text": clock(left), "font": self.time_font(small), "fg": self.C["gold"], "compound": "center", "width": small, "height": small} if left else {}
                icon = Label(column, image=photo, bg=self.C["panel"], bd=0, padx=0, pady=0, **time_)
                icon.pack(anchor="w", pady=(self.px(2) if k else 0, 0))
                if whose and self.s.can_time(spell):
                    icon.configure(cursor="hand2")
                    icon.bind("<Button-1>", lambda e, x=spell: self._click_spell(whose, x))
                    icon.bind("<Enter>", lambda e, x=spell: self._explain_spell(e.widget, whose, x))
                    icon.bind("<Leave>", lambda _e: self.tip.hide())
        title = title[:12] + "…" if title == name and len(title) > 13 else title
        Label(cell, text=title, font=self.f["small"], fg=self.C[title_color], bg=self.C["panel"]).pack(
            pady=(self.px(2), 0))
        return cell

    def _click_spell(self, whose: str, spell: str) -> None:
        self.tip.hide()
        self.s.click_spell(whose, spell)
        self.redraw()

    def _explain_spell(self, by: tk.Widget, whose: str, spell: str) -> None:
        s, px = self.s, self.px
        base, back = s.builds.cooldowns.get(spell, 0), s.timers.get((whose, spell))
        text = (f"Back at {clock(back)} on the game's clock. Sooner with cooldown boots or Cosmic Insight.\nClick to stop the timer." if back else
                f"Click when it's used: starts a timer of {clock(base - REACTION_SECONDS)}. That's its normal {clock(base)}, "
                f"minus {REACTION_SECONDS} seconds for you to get here.")

        def fill(box: tk.Frame) -> None:
            tk.Label(box, text=SPELL_NAMES[spell], font=self.f["cell"], fg=C["gold"], bg=C["card"]).pack(anchor="w", padx=px(12), pady=(px(9), 0))
            tk.Label(box, text=text, font=self.f["body"], fg=C["text"], bg=C["card"], justify="left", wraplength=px(280)).pack(
                padx=px(12), pady=(px(3), px(9)))
        self.tip.show(by, (whose, spell, back), fill)

    def like_menu(self, parent, champ: dict, changed=lambda: None) -> tk.Menu:
        """All pros, or one of the players who play this champion a lot."""
        s, cid = self.s, champ["key"]
        for old in parent.winfo_children() if isinstance(parent, FlatButton) else ():
            old.destroy()
        menu = self.app.menu(parent)
        everyone = "all pros"  # not "": then Tk uses the entry's label instead
        var = menu.chosen = tk.StringVar(menu, value=s.like_for(cid)[0] or everyone)
        players = s.builds.players(cid)
        names = {p.key: p.name for p in players}
        current, name = s.like_for(cid)
        if current and current not in names and not current.startswith("riot:"):  # found on another site by now: it's the same player
            current = next((p.key for p in players if p.name.lower() == name.lower()), current)
        var.set(current or everyone)
        icons, size = self.app.icons, self.px(16)

        def pick() -> None:
            key = "" if var.get() == everyone else var.get()
            s.set_like(cid, key, names.get(key, s.like_for(cid)[1]) if key else "")
            self.redraw()
            changed()

        def add(label: str, key: str, status: str) -> None:
            menu.add_radiobutton(label="   " + label, variable=var, value=key, command=pick,
                                 image=icons.badge(status, size) or icons.blank(size), compound="left")

        menu.add_radiobutton(label="All pros", variable=var, value=everyone, command=pick)
        menu.add_separator()
        if current and current not in names:
            add(name + (f"#{current.rpartition('#')[2]}" if current.startswith("riot:") else ""), current, s.status_of(cid))
        for p in players[:15]:  # only who really plays this champion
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

    def refresh(self) -> None:
        self.app.updates.check()
        self.s.refresh()
        self.sig.clear()  # draw everything, also what seems to be up to date
        self.redraw()

    def leave(self) -> None:
        self.app.go_up()

    def keep_skills(self, keep: bool) -> None:
        self.s.skill_asked = True
        self.s.skill_tips.set(keep)
        self.s.save()
        self.redraw()

    def keep_spells(self, keep: bool) -> None:
        self.s.spell_asked = True
        self.s.spell_tips.set(keep)
        self.s.save()
        self.redraw()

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

    def keep_advice(self, keep: bool) -> None:
        self.s.advice_asked = True
        self.s.advice_tips.set(keep)
        self.s.save()
        self.redraw()

    def throw_away(self, kind: str) -> None:
        """Never show this kind of tip again, until it's taken out of the garbage bin under Options."""
        if kind not in self.s.garbage:
            self.s.garbage.append(kind)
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

    def paint_spells(self, situation: Situation) -> None:
        """Both teams during the game. While a summoner spell's timer is running, only this is drawn every second."""
        if self.next_second:
            self.app.root.after_cancel(self.next_second)
            self.next_second = None
        if self._changed("spells", self.build_view.teams_key(situation)):
            self.build_view.paint_teams(situation)
        if self.s.timers and self.s.game:
            wait = 1 - self.s.game.clock % 1  # they all end on a full second
            self.next_second = self.app.root.after(int(1000 * wait) + 5, lambda: self._second(situation))

    def _second(self, situation: Situation) -> None:
        self.next_second = None
        if self.app.live_screen is self and "build" in self.sig:
            self.paint_spells(situation)

    def _changed(self, part: str, key) -> bool:
        if part in self.sig and self.sig[part] == key:
            return False
        self.sig[part] = key
        return True

    def redraw(self, at: float | None = None, from_client: bool = True) -> None:
        """Bring everything on the screen up to date. Only what changed is drawn."""
        try:
            self.zest.feel(self.s.mood(self._draw(at, from_client)))
        except Exception:
            self.sig.clear()  # nobody knows how far it got: draw everything the next time
            raise
        if not self.s.trouble():
            self.try_after = FIRST_TRY_MS
        elif not self.next_try:
            self.next_try = self.app.root.after(self.try_after, self._try_again)
            self.try_after = min(30_000, 2 * self.try_after)

    def _try_again(self) -> None:
        self.next_try = None
        if self.app.live_screen is self:
            self.s.retry()
            self.redraw()

    def _draw(self, at: float | None, from_client: bool) -> Situation | None:
        s = self.s
        s.ensure_data()
        lane, source = s.lane()
        situation = s.situation()
        if situation:
            self._expect("game")
            state = s.build(situation)
            if self._changed("build", self.build_view.key(state, situation)):
                for part in ("results", "teams", "counters", "bans", "runes"):
                    self.sig.pop(part, None)  # they're drawn over now
                self.paint_bans(lane, [])
                self._halves(True)
                self.sig.pop("spells", None)
                self.build_view.paint_build(state, situation)
                self.build_view.paint_why(state, situation)
            self.paint_spells(situation)
            self.redraw_header(lane, source, s.stage())
            return situation
        self.sig.pop("build", None)
        self.sig.pop("spells", None)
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
                   ans.counters_loading if ans else False, s.mascot.get())
        draft_key = None if not s.draft else (tuple((p.champion, p.intent, p.locked, p.lane, p.spells) for p in s.draft.allies + s.draft.enemies),
                                               self.spells_loaded([x for p in s.draft.allies + s.draft.enemies for x in p.spells]),
                                               enemy, s.chosen_enemy, bool(d and d.ranking), self.portrait(52))
        new_enemy = bool(enemy and enemy != s.shown_enemy and at)
        runes = s.rune_state()
        self._expect("runes" if runes else f"draft {bool(ans and ans.bans)}" if s.draft else f"none {bool(enemy)}")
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
        return None

    def redraw_header(self, lane: Lane, source: str, stage: str) -> None:
        self._show_setup(stage in ("Champ select", "Live"))
        s, d = self.s, self.s.data
        loaded = frozenset(d.files) if d else frozenset()
        pool = tuple(s.pool(lane))
        head_key = (s.status, s.phase, s.lobby_lane, lane, source, pool, loaded & frozenset(pool), d and d.patch_label,
                    len(d.failed) if d else 0, d is None, self.app.rank_text(), stage, s.last_timing)
        if self._changed("header", head_key):
            gone = stage in ("Disconnected", "Game ended")
            self.title_lbl.configure(text=stage, fg="#ff3b3b" if stage == "Disconnected" else C["gold"])
            self.refresh_btn.set_colors(*((C["gold"], "#10151a", "#e0c48a") if gone else (C["panel"], C["text"], C["hover"])))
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
        if stage == "Disconnected":
            text, color = "goes on once you're back in the game", C["muted"]
        elif stage == "Game ended":
            text, color = "stays until the next champ select", C["muted"]
        elif s.status == "waiting":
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
        size = self.portrait(52)

        def below(cell: Node, text: str, color: str) -> None:
            Label(cell, text=text, font=f["small"], fg=C[color], bg=C["panel"]).pack()

        self._team_head(ours, "Your team", "teal")
        strip = self._team_strip(ours)
        order = list(LANE_LABELS)
        for n, p in enumerate(sorted(d.allies, key=lambda p: order.index(p.lane) if p.lane in order else 9)[:5]):
            cid = p.champion or p.intent
            name = s.name(cid) if cid else None
            cell = self._player(strip, n, name, "gold" if p.me else "panel", name or "picking…", "text" if p.locked else "muted", p.spells, size=size)
            below(cell, LANE_LABELS.get(p.lane, ""), "gold" if p.me else "muted")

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
            cell = self._player(strip, n, name, "gold" if hi else "panel", name or "", "text" if name else "muted", p.spells, size=size)
            sure = best and lanes[best] >= 0.9
            below(cell, "your pick" if hi and s.chosen_enemy else "" if not best else LANE_LABELS[best] if sure else
                  f"{LANE_LABELS[best]}? {round(100 * lanes[best])}%", "gold" if hi else "muted")
            if name:  # enemies are clickable: "that one is my laner"
                for w in cell.everything():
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
        Label(subrow, text=sub, font=f["small"], fg=C["muted"], bg=C["panel"], anchor="w").pack(side="left")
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
            if self.s.mascot.get() and not self.zest.broken:
                self.empty_middle = Frame(middle, bg=C["panel"], width=px(210), height=px(ZEST_MIDDLE))
                self.empty_middle.pack()
            else:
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
