"""The live screen during a game: what to build, and what about the two teams led to it."""

from __future__ import annotations

import time
import tkinter as tk
from collections import Counter
from tkinter import font as tkfont

from .builds import HIDDEN_TRUE, Ability, Build, Item, Mix, Situation, Source, Teams, ability_name, champion_of, icon_name, labels
from .data import Lane
from .gui import C, Popup, champion_slug
from .live import SPELL_NAMES
from .sheet import Button, Drawing, Frame, Label, Node, paints
from .spells import Skills
from .tips import GROUPS, INFO, Tip, fitting

DAMAGE = {"AD": ("#ee8a5c", "#c1602f"), "AP": ("#7ea8f8", "#3f6fc4"), "TD": ("#f0f2f5", "#d5dae1"),  # text, bar
          "hybrid": ("#c9a2f2", "#8d63c0")}
HELPS = {"AD": "armor helps, magic resist hardly", "AP": "magic resist helps, armor hardly",
         "hybrid": "you need both armor and magic resist"}
GROUP_COLORS = (C["red"], C["yellow"], C["muted"])  # of the tips: important, useful, info
MOST_TIPS = 6
BIG_PORTRAIT = 60
DOUBLE_CLICK_S = 0.6
QUEST_POSSIBLE = 480  # seconds: hardly any bot laner has the role quest done before
KINDS = {"AD": "physical damage", "AP": "magic damage", "TD": "true damage"}


class CardView:
    """What the build and the rune view share."""

    def __init__(self, screen):
        self.screen, self.app, self.s = screen, screen.app, screen.s
        self.f, self.px = screen.f, screen.px

    def send_icon(self, name: str, data: bytes) -> None:
        self.app.events.put(("icon", name, data))

    def item_picture(self, item: Item, size: int, grey: bool = False):
        photo = self.app.icons.get(icon_name(item), self.px(size), grey=grey)
        if photo is None:
            self.s.builds.icon(item, self.send_icon)
        return photo

    def _label(self, parent, text, font="body", fg="text", **kw) -> Node:
        """(Text that doesn't fit is cut off at its end: "57%" must never look like "7%".)"""
        return Label(parent, text=text, font=self.f[font], fg=C[fg], bg=parent.cget("bg"), **{"anchor": "w", **kw})

    def _line(self, parent, **pack) -> Node:
        line = Frame(parent, bg=parent.cget("bg"))
        line.pack(**{"anchor": "w", **pack})
        return line

    def like_button(self, head, champ: dict) -> None:
        """"Build like" in the corner of a card: all pros, or one player."""
        _key, name = self.s.like_for(champ["key"])
        status = self.s.status_of(champ["key"])
        mark = self.app.icons.badge(status, self.px(16))

        def menu() -> None:
            b = button.widget
            self.screen.like_menu(b, champ).tk_popup(b.winfo_rootx(), b.winfo_rooty() + b.winfo_height())
        button = Button(head, f"  {name}  ▾" if mark else f"Like: {name or 'all pros'}  ▾", menu, font=self.f["body"],
                        padx=self.px(10), pady=self.px(4), **({"image": mark, "compound": "left"} if mark else {}))
        button.place(relx=1.0, rely=0.0, anchor="ne")  # over the title's empty end, however long the line below is

    def _failures(self, champ: dict) -> list[str]:
        s, cid = self.s, champ["key"]
        key, name = s.like_for(cid)
        lines = [f"{site} couldn't be read just now, so its numbers are missing." for site in sorted(s.builds.failed)]
        if key and s.builds.ready(cid, key) and not s.builds.setups.get((cid, key)) and not (
                key.startswith("pro:") and any(g.player == name for g in s.builds.pro.get(cid, []))):
            looked = s.builds.looked.get((cid, key), 0)
            lines.append(f"{name} has no games on {champ['name']}" + (f" in the latest {looked} matches" if looked else "")
                         + ": showing all pros.")
        return lines

    def failures(self, box, champ: dict) -> None:
        """Say so if a site couldn't be read, or has nothing about the chosen player."""
        for text in self._failures(champ):
            self._label(box, text, "small", "yellow").pack(side="bottom", anchor="w", padx=self.px(14), pady=self.px(4))

    # ---- your champion's skills

    def _ability(self, champ: dict, key: str) -> Ability | None:
        return next((a for a in self.s.builds.abilities.get(champ["key"], ()) if a.key == key), None)

    def abilities_loaded(self, champ: dict) -> tuple[bool, ...]:
        """Which of their pictures are there. Gets the others."""
        out = []
        for ability in filter(None, (self._ability(champ, k) for k in "QWER")):
            out.append(champion_slug(ability_name(ability)) in self.app.icons.raw)
            if not out[-1]:
                self.s.builds.ability_icon(ability, self.send_icon)
        return tuple(out)

    def ability_picture(self, champ: dict, key: str, size: int):
        ability = self._ability(champ, key)
        return self.app.icons.get(ability_name(ability), self.px(size)) if ability else None


class BuildView(CardView):
    """Draws into the live screen's team strip and its two cards."""

    def __init__(self, screen):
        super().__init__(screen)
        self.tip = Popup(self.px)
        self.heights: dict[str, int] = {}
        self.thrown_at = 0.0

    def key(self, state, situation: Situation) -> tuple:
        """Changes when there's something new to draw."""
        s = self.s
        cid = situation.me.champ["key"]
        base = (s.build_asked, s.behind_asked, s.advice_asked, s.like_for(cid), s.status_of(cid), tuple(f.champ["name"] for f in situation.allies + situation.enemies),
                s.app.rank_text(),
                tuple(sorted(s.builds.failed)), self.screen.narrow)
        if not isinstance(state, Build):
            return base + (state,)
        tips, with_more, asking = self._tips_shown(state, situation)
        shown = [r.item for r in state.rows] + state.start + state.buy_now + [t.item for t in tips if t.item]
        b = state.behind
        return base + (b and (b.champ["name"], b.gold, b.levels, tuple(i.id for i in state.usual)), tuple((r.item.id, r.owned, *r.why) for r in state.rows), state.missing_gold, state.pro_games, state.keystone, state.like,
                       tuple(i.id for i in state.start + state.buy_now), str(state.teams), tuple((t.kind, t.title, t.more, t.why) for t in tips), with_more, asking, state.some_boots, str(state.skills), self.abilities_loaded(situation.me.champ) if state.skills else (), self._may_have_boots(state, situation), state.left_out and (state.left_out[0].id, state.left_out[1]), tuple(f.champ["key"] in s.builds.abilities for f in situation.enemies),
                       tuple(bool(self.item_picture(i, 32)) for i in shown))

    @staticmethod
    def _may_have_boots(state: Build, situation: Situation) -> bool:
        """The boots are still to buy, but they could be in the bot laner's quest slot, which the game doesn't show."""
        return (situation.lane == Lane.ADC and situation.gold is not None and any(r.item.boots and not r.owned for r in state.rows)
                and (situation.quest_done or situation.seconds >= QUEST_POSSIBLE and not situation.normal_boots))

    def _have_boots(self, parent) -> None:
        px = self.px

        def yes() -> None:
            self.s.have_boots()
            self.screen.redraw()
        line = self._line(parent, pady=(px(3), 0))
        Button(line, "I have boots", yes, font=self.f["small"], bg=C["line"], hover=C["hover"], padx=px(8), pady=px(1)).pack(side="left")
        self.screen.help_mark(line, "quest_boots").pack(side="left", padx=px(6))

    # ---- top: both teams

    @staticmethod
    def _whose(fighter, situation: Situation) -> str:
        """Whose summoner spell it is, for the timers. Your own are on your screen anyway."""
        for side, team in (("enemy", situation.enemies), ("ally", situation.allies)):
            for f, label in zip(team, labels(team)):
                if f is fighter:
                    return f"{side} {label}"
        return ""

    def teams_key(self, situation: Situation) -> tuple:
        s, everyone = self.s, [situation.me, *situation.allies, *situation.enemies]
        spells = [(self._whose(f, situation), x.rstrip("+")) for f in everyone for x in f.spells]
        return (tuple((f.champ["name"], f.known_as, f.lane, f.spells) for f in everyone), self.screen.spells_loaded([x for _w, x in spells]),
                s.spell_timers.get(), bool(s.game and not s.over and s.builds.cooldowns), self.screen.tight, self.screen.portrait(BIG_PORTRAIT), tuple(s.spell_left(*x) for x in spells))

    @paints("teams")
    def paint_teams(self, situation: Situation) -> None:
        px, screen = self.px, self.screen
        ours, theirs = screen._team_cards()
        size = screen.portrait(BIG_PORTRAIT)
        second_line = any(f.known_as[0] for f in situation.allies + situation.enemies)  # below the names: pros and streamers
        for card, title, color, fighters in ((ours, "Your team", "teal", [situation.me, *situation.allies]),
                                             (theirs, "Enemy team", "red", situation.enemies)):
            head = screen._team_head(card, title, color)
            if fighters is situation.enemies and self.s.spell_timers.get() and self.s.game and not self.s.over and not self.s.timers:
                self._label(head, "click a spell when it's used", "small", "muted").pack(side="right")
            strip = screen._team_strip(card)
            lanes = list(Lane)
            if all(f.lane in lanes for f in fighters):  # the same place in both teams is the same lane
                fighters = sorted(fighters, key=lambda f: lanes.index(f.lane))
            for n, fighter in enumerate(fighters[:5]):
                me = fighter is situation.me
                name = fighter.champ["name"]
                whose = self._whose(fighter, situation)
                running = sorted((back, spell) for (w, spell), back in self.s.timers.items() if w == whose)
                one = len(running) == 1 or screen.tight
                when = "  ".join(f"{SPELL_NAMES[spell] if one else SPELL_NAMES[spell][0]} {back // 60}:{back % 60:02d}"
                                 for back, spell in running[:1 if one else 2])  # when they're back, on the game's clock
                # (without a second line it takes the place of the name: the portrait says that too, and nothing moves)
                title, gold = (name, me) if second_line or not when else (when, True)
                cell = screen._player(strip, n, name, "gold" if me else "panel", title, "gold" if gold else "text", fighter.spells, whose, size)
                if not second_line:
                    continue
                if when:
                    self._label(cell, when, "small", "gold").pack()
                    continue
                who, status = fighter.known_as
                line = self._line(cell, anchor="center")
                mark = self.app.icons.badge(status, px(14)) if who else None
                if mark:  # you're playing with a pro or streamer
                    Label(line, image=mark, bg=C["panel"], bd=0).pack(side="left", padx=(0, px(4)))
                self._label(line, who if len(who) <= 11 else who[:10] + "…", "small", "muted").pack(side="left")

    # ---- left: the build

    @paints("left")
    def paint_build(self, state, situation: Situation) -> None:
        px, s, box = self.px, self.s, self.screen.left
        name = situation.me.champ["name"]
        if isinstance(state, Build):
            runes = s.builds.runes
            with_ = f" with {runes.by_id[state.keystone].name}" if state.keystone and runes else ""
            source = " and ".join(([f"{state.pro_games} pro games{with_}"] if state.pro_games else []) + ["u.gg"])
            if state.like:
                source = f"{state.like} first, then {source}"
            head = self.screen._card_head(box, "What to build", source, name,
                                   help_key="build", border="gold")
        else:
            head = self.screen._card_head(box, "What to build", "from pro games and u.gg, fitted to both teams", name,
                                          border="gold")
            self.like_button(head, situation.me.champ)
            text = (f"Loading builds for {name}…" if state == "loading" else
                    f"Couldn't load any builds for {name} yet. Trying again…")
            self._label(box, text, fg="muted" if state == "loading" else "yellow").pack(anchor="w", padx=px(14), pady=px(8))
            return
        if state.skills:  # before everything else: so it's always at the very bottom, and there's always room for it
            self._skills(box, state.skills, situation.me.champ)
        self.like_button(head, situation.me.champ)
        if not s.build_asked:  # one question at a time
            self.screen.ask(box, "This is a build suggestion.", self.screen.keep_builds)
        elif self._ask_about_behind(state):
            self.screen.ask(box, "Safer items, as you're behind.", self.screen.keep_behind)
        if state.behind:
            self._behind(box, state)
        if state.next:
            self._next(box, state, next(row for row in state.rows if row.item.id == state.next.id), situation)
        if state.left_out:
            self._left_out(box, state)
        self._then(box, state, situation)

    def _skills(self, box, skills: Skills, champ: dict) -> None:
        """Which skill to max first: one line, for when you level up."""
        px = self.px
        border = Frame(box, bg=C["card"], highlightthickness=px(1), highlightbackground=C["gold"])
        border.pack(side="bottom", fill="x", padx=px(12), pady=(px(6), px(10)))
        line = self._line(border, padx=px(10), pady=px(6))
        self._label(line, "Max", "small", "gold").pack(side="left", padx=(0, px(8)))
        for n, key in enumerate(skills.order):
            if n:
                self._label(line, "›", "small", "muted").pack(side="left", padx=px(6))
            photo = self.ability_picture(champ, key, 22)
            if photo:
                Label(line, image=photo, bg=C["card"], bd=0).pack(side="left", padx=(0, px(4)))
            self._label(line, key, "cell").pack(side="left")
        if skills.start:
            self._label(line, f"start with {', '.join(skills.start)}", "small", "muted").pack(side="left", padx=px(14))

    def _next(self, box, state: Build, row, situation: Situation) -> None:
        """What to buy now, bigger than the rest: that's what you look for between two fights."""
        px = self.px
        card = Frame(box, bg=C["card"])
        card.pack(fill="x", padx=px(12), pady=(px(2), px(8)))
        tile = Frame(card, bg=C["gold"], padx=px(2), pady=px(2))
        tile.pack(side="left", padx=(px(10), px(12)), pady=px(10), anchor="n")
        self._picture(tile, row.item, 44)
        text = Frame(card, bg=C["card"])
        text.pack(side="left", fill="x", expand=True, pady=px(8))
        line = self._line(text, fill="x")
        if state.missing_gold is not None and not state.start:
            done = not state.missing_gold
            self._label(line, "you can buy it" if done else f"{state.missing_gold:,} gold to go", "h2", "green" if done else "text").pack(
                side="right", padx=px(12))
        self._label(line, row.item.name, "h1", "gold").pack(side="left")
        self._why(text, row)
        if row.item.boots and self._may_have_boots(state, situation):
            self._have_boots(text)
        line = self._line(text, pady=(px(6), 0))
        if state.start:
            self._label(line, "Start with", "small", "muted").pack(side="left", padx=(0, px(8)))
            self._items(line, state.start, 22)
        elif state.missing_gold:
            self._label(line, "Buy now", "small", "muted").pack(side="left", padx=(0, px(8)))
            self._items(line, state.buy_now, 22)
            if not state.buy_now:
                self._label(line, "nothing yet, keep farming", "small", "muted").pack(side="left")

    def _left_out(self, box, state: Build) -> None:
        """What the player or the pros build, but this game speaks against: so you know, and can still do it."""
        px, (item, why) = self.px, state.left_out
        line = self._line(box, padx=px(14), pady=(0, px(6)))
        photo = self.item_picture(item, 22, grey=True)
        if photo:
            Label(line, image=photo, bg=C["panel"], bd=0).pack(side="left", padx=(0, px(8)))
        self._label(line, f"No {item.name}: ", "small", "text").pack(side="left")
        self._label(line, why, "small", "muted").pack(side="left")
        self.screen.help_mark(line, "left_out").pack(side="left", padx=px(6))

    def _then(self, box, state: Build, situation: Situation) -> None:
        """The items after that, and what you already have."""
        px = self.px
        grid = Frame(box, bg=C["panel"])
        grid.pack(fill="x", padx=px(8), pady=(0, px(6)))
        grid.grid_columnconfigure(2, weight=1)
        later = [(n, row) for n, row in enumerate(state.rows, start=1) if not row.owned and (not state.next or row.item.id != state.next.id)]
        if later:
            self._label(grid, "Then", "small", "muted").grid(row=0, column=0, columnspan=2, sticky="w", padx=px(6))
            if state.pro_games:
                self._label(grid, f"in {state.like}'s games" if state.own_shares else "pros who build it", "small", "muted").grid(
                    row=0, column=2, columnspan=2, sticky="e", padx=px(8))
        for n, row in later:
            self._label(grid, str(n), "h2", "muted").grid(row=n, column=0, sticky="e", padx=(px(8), px(4)))
            tile = Frame(grid, bg=C["panel"])
            tile.grid(row=n, column=1, pady=px(4), padx=px(4))
            self._picture(tile, row.item, 32)
            cell = Frame(grid, bg=C["panel"])
            cell.grid(row=n, column=2, sticky="we", padx=px(6))
            self._label(cell, row.item.name, "h2").pack(anchor="w")
            self._why(cell, row)
            if row.item.boots and self._may_have_boots(state, situation):
                self._have_boots(cell)
            share = "" if not state.pro_games else "–" if row.pro_share is None else f"{100 * row.pro_share:.0f}%"
            self._label(grid, share, "body", "muted").grid(row=n, column=3, sticky="e", padx=px(8))
        owned = [row.item for row in state.rows if row.owned]
        if owned or state.some_boots:
            line = self._line(box, padx=px(14), pady=(0, px(8)))
            self._label(line, "✓ Done", "small", "green").pack(side="left", padx=(0, px(8)))
            for item in owned:
                tile = Frame(line, bg=C["panel"])
                tile.pack(side="left", padx=(0, px(6)))
                self._picture(tile, item, 26)
            if state.some_boots:
                self._label(line, "and boots" if owned else "boots", "small", "muted").pack(side="left")

    def _picture(self, tile, item: Item, size: int) -> None:
        photo = self.item_picture(item, size)
        if photo:
            Label(tile, image=photo, bg=C["card"], bd=0).pack()
        else:
            Frame(tile, bg=C["line"], width=self.px(size), height=self.px(size)).pack()

    def _why(self, cell, row) -> None:
        if not row.core_of and not row.why:
            return
        line = self._line(cell)
        if row.core_of:
            self._label(line, f"{row.core_of}'s core item" + ("  ·  " if row.why else ""), "small", "teal").pack(side="left")
        if row.why:  # the first reason is the important one
            why = "  ·  ".join(row.why) if not row.core_of and sum(map(len, row.why)) < 52 else row.why[0]
            self._label(line, why, "small", "yellow", anchor="w").pack(side="left")

    def _behind(self, box, state: Build) -> None:
        """Your lane opponent is ahead: say so, and what that changes."""
        px, b = self.px, state.behind
        todo = [r.item for r in state.rows if not r.owned]
        if not todo:
            return
        changed = todo != state.usual
        text = (f"{todo[0].name} comes before {state.usual[0].name} now." if todo[0] != state.usual[0] else
                f"After {todo[0].name} come safer or cheaper items." if changed else
                "Your usual items are still the best ones.")
        gap = " and ".join(([f"{b.gold:,} gold"] if b.gold else []) + ([f"{b.levels} level{'s' if b.levels > 1 else ''}"] if b.levels else []))
        line = self._line(box, padx=px(14))
        self._label(line, f"{b.champ['name']} is about {gap} ahead.", "cell", "red").pack(side="left")
        self.screen.help_mark(line, "behind").pack(side="left", padx=px(6))
        self._label(box, text, "small", "muted").pack(anchor="w", padx=px(14), pady=(0, px(8)))

    def _items(self, line, items: list[Item], size: int) -> None:
        for item, count in Counter(items).items():
            photo = self.item_picture(item, size)
            if photo:
                Label(line, image=photo, bg=line.cget("bg"), bd=0).pack(side="left")
            self._label(line, (f"{count}× " if count > 1 else "") + item.name).pack(side="left", padx=(self.px(4), self.px(12)))

    # ---- right: why

    @paints("right")
    def paint_why(self, state, situation: Situation) -> None:
        px, box = self.px, self.screen.right
        self.screen._card_head(box, "What you're up against", "average damage in real games, checked against this one", help_key="damage")
        if not isinstance(state, Build):
            return
        t = state.teams
        found, with_more, asking = self._tips_shown(state, situation)
        if asking:  # first what's at the bottom: so there's always room for it
            self.screen.ask(box, "These are tips for this game.", self.screen.keep_advice)
        self.failures(box, situation.me.champ)
        if t.going:
            self._notice(box, t.going)
        grid = Frame(box, bg=C["panel"])
        grid.pack(fill="x", padx=px(14), pady=(px(2), 0))
        grid.grid_columnconfigure(2, weight=1)
        self._label(grid, "All together", "h2").grid(row=0, column=0, columnspan=2, sticky="w", pady=(0, px(6)))
        self._damage(grid, t.total, 8, None, t).grid(row=0, column=2, sticky="we", pady=(0, px(6)))
        lanes = list(Lane)
        enemies = list(zip(situation.enemies, labels(situation.enemies)))
        if all(f.lane in lanes for f, _label in enemies):  # the same order as above, under "Enemy team"
            enemies.sort(key=lambda e: lanes.index(e[0].lane))
        sturdy = {*t.armored, *t.resistant, *t.healthy}
        for r, name in enumerate((label for _f, label in enemies if label in t.mixes), start=1):
            for sources in t.sources.get(name, {}).values():  # so the pictures are there when you point at a number
                for source in sources:
                    self._source(source)
            p = t.mixes[name].physical
            way = t.going.get(name) or ("AD" if p >= 0.6 else "AP" if p <= 0.4 else "hybrid")
            tile = Frame(grid, bg=DAMAGE[way][1], padx=px(2), pady=px(2))
            tile.grid(row=r, column=0, sticky="w", pady=px(3))
            photo = self.app.icons.get(champion_of(name), px(32))
            Label(tile, image=photo or self.app.icons.blank(px(32)), bg=C["panel"], bd=0).pack()
            who = Frame(grid, bg=C["panel"])
            who.grid(row=r, column=1, sticky="w", padx=(px(8), px(14)))
            self._label(who, name, "cell").pack(anchor="w")
            what = [word for word, names in (("tanky", sturdy), ("squishy", t.squishy), ("heals", t.healers), ("shields", t.shielders),
                                             ("stuns", t.stunners), ("crits", t.crit)) if name in names]
            if what:
                self._label(who, " · ".join(what), "small", "muted").pack(anchor="w")
            self._damage(grid, t.mixes[name], 5, name, t).grid(row=r, column=2, sticky="we")
        if found:
            self._tips(box, found, with_more)

    # ---- the tips

    def _tips_shown(self, state: Build, situation: Situation) -> tuple[list[Tip], bool, bool]:
        """As many as there's room for below the enemies, whether the second line of each fits too, and whether to
        ask about them (not if the question would leave no room for a tip)."""
        s = self.s
        if state.tips and not s.advice_asked and s.build_asked and not self._ask_about_behind(state):
            found, with_more = self._tips_for(state, situation, asking=True)
            if found:
                return found, with_more, True
        return (*self._tips_for(state, situation), False)

    def _tips_for(self, state: Build, situation: Situation, asking: bool = False) -> tuple[list[Tip], bool]:
        px, small, cell = self.px, self._height("small"), self._height("cell")
        enemies = len(state.teams.mixes)
        room = (self.screen.right_height - px(76) - max(px(30), small + px(12)) - enemies * max(px(43), cell + small + px(8))
                - px(48) * bool(state.teams.going) - px(42) * asking - (small + px(9)) * len(self._failures(situation.me.champ))
                - self._height("h2") - px(28))
        long, short = max(px(31), 2 * small + px(1)), max(px(31), small + px(4))
        rows = min(len(state.tips), MOST_TIPS)
        if room >= long * min(rows, 3):  # better three that say everything than five that don't
            return fitting(state.tips, min(rows, max(0, room // long))), True
        return fitting(state.tips, min(rows, max(0, room // short))), False

    def _height(self, font: str) -> int:
        """Of a line of text."""
        if font not in self.heights:
            self.heights[font] = tkfont.Font(font=self.f[font]).metrics("linespace") + 2
        return self.heights[font]

    def _ask_about_behind(self, state: Build) -> bool:
        return bool(state.behind and not self.s.behind_asked and state.usual != [r.item for r in state.rows if not r.owned])

    def _tips(self, box, found: list[Tip], with_more: bool) -> None:
        """A table: how important, a picture, what to do, and an X to never see that kind again."""
        px = self.px
        line = self._line(box, padx=px(14), pady=(px(12), px(4)))
        self._label(line, "Tips", "h2").pack(side="left")
        self.screen.help_mark(line, "tips").pack(side="left", padx=px(6))
        table = Frame(box, bg=C["panel"])
        table.pack(fill="x", padx=px(12))
        table.grid_columnconfigure(2, weight=1)
        for r, tip in enumerate(found):
            color = GROUP_COLORS[tip.group]
            first = r == 0 or found[r - 1].group != tip.group
            gap = (px(4) if first and r else 0, px(1))

            def cell(column: int, r: int = r, gap: tuple = gap) -> Node:
                f = Frame(table, bg=C["card"])
                f.grid(row=r, column=column, sticky="nsew", pady=gap)
                return f
            group = cell(0)
            Frame(group, bg=color, width=px(3)).pack(side="left", fill="y")
            if not self.screen.narrow:
                self._label(group, GROUPS[tip.group] if first else "", "small", width=9).pack(side="left", padx=(px(8), 0))
                group.children[-1].cfg["fg"] = color
            photo = self.item_picture(tip.item, 24) if tip.item else self.app.icons.get(champion_of(tip.who), px(24)) if tip.who else None
            Label(cell(1), image=photo or self.app.icons.blank(px(24)), bg=C["card"], bd=0).pack(padx=(px(8), 0), pady=px(3), expand=True)
            text = cell(2)
            inner = Frame(text, bg=C["card"])
            inner.pack(anchor="w", fill="x", expand=True, padx=(px(10), 0))
            labels_ = [self._label(inner, tip.title, "small", "text" if tip.group != INFO else "muted")]
            if with_more and tip.more:
                labels_.append(self._label(inner, tip.more, "small", "muted"))
            for one in labels_:
                one.pack(anchor="w")
                one.bind("<Enter>", lambda e, tip=tip, more=with_more: self._whole_tip(e.widget, tip, more))
                one.bind("<Leave>", lambda _e: self.tip.hide())
            Button(cell(3), "✕", lambda tip=tip: self._throw_away(tip), font=self.f["small"], bg=C["card"], fg=C["muted"], hover=C["hover"],
                   padx=px(9), pady=px(3)).pack(expand=True, fill="both")

    def _throw_away(self, tip: Tip) -> None:
        now = time.monotonic()
        if now - self.thrown_at < DOUBLE_CLICK_S:  # the next one has just moved under the mouse
            return
        self.thrown_at = now
        self.tip.hide()
        self.screen.throw_away(tip.kind)

    def _whole_tip(self, by: tk.Widget, tip: Tip, with_more: bool) -> None:
        """If not everything can be read in the table."""
        px, f = self.px, self.f
        if not (tip.why or tip.more and not with_more or by.winfo_reqwidth() > by.winfo_width()):
            return

        def fill(box: tk.Frame) -> None:
            for n, (text, font, fg) in enumerate(((tip.title, "cell", "text"), (tip.more, "body", "text"), (tip.why, "body", "muted"))):
                if text:
                    tk.Label(box, text=text, font=f[font], fg=C[fg], bg=C["card"], justify="left", wraplength=px(340)).pack(
                        anchor="w", padx=px(12), pady=(px(9) if n == 0 else 0, px(4)))
            tk.Frame(box, bg=C["card"], height=px(5)).pack()
        self.tip.show(by, (tip.kind, tip.title, tip.more, tip.why), fill)

    def _notice(self, box, going: dict[str, str]) -> None:
        """Someone who can go either way has made up their mind, or someone builds what nobody expects."""
        px = self.px
        line = Frame(box, bg=C["card"])
        line.pack(fill="x", padx=px(14), pady=(0, px(8)))
        first = next(iter(going.values()))
        Frame(line, bg=DAMAGE[first][1], width=px(4)).pack(side="left", fill="y")
        self._label(line, "Notice!", "cell", "gold").pack(side="left", padx=(px(10), px(6)), pady=px(7))
        for name, way in list(going.items())[:2 if self.screen.narrow else 3]:
            photo = self.app.icons.get(champion_of(name), px(20))
            if photo:
                Label(line, image=photo, bg=C["card"], bd=0).pack(side="left", padx=(px(4), px(5)))
            self._label(line, f"{name} goes", "cell").pack(side="left")
            Label(line, text=way, font=self.f["cell"], fg=DAMAGE[way][0], bg=C["card"]).pack(side="left", padx=(0, px(6)))
        if len(going) == 1 and not self.screen.narrow:
            self._label(line, HELPS[first], "small", "muted").pack(side="right", padx=px(10))

    def _source(self, source: Source) -> tuple[str, str, str]:
        """(its picture's name, the key in front of it, its name). Gets the picture if it isn't there yet."""
        b, of = self.s.builds, source.of
        rune = b.runes.by_id.get(of) if source.what == "rune" and b.runes else None
        picture, key, name, load = {
            "ability": lambda: (ability_name(of), of.key, of.name, lambda: b.ability_icon(of, self.send_icon)),
            "item": lambda: (icon_name(of), "", of.name, lambda: b.icon(of, self.send_icon)),
            "spell": lambda: (f"spell {of.rstrip('+')}", "", SPELL_NAMES[of.rstrip("+")], lambda: b.spell_icon(of.rstrip("+"), self.send_icon)),
            "rune": lambda: (f"rune {of}", "", rune.name if rune else "Keystone", lambda: rune and b.rune_icon(rune, self.send_icon)),
        }[source.what]()
        if champion_slug(picture) not in self.app.icons.raw:
            load()
        return picture, key, name

    def _damage(self, parent, mix: Mix, height: int, name: str | None, teams: Teams) -> Node:
        """How much of it is AD, AP and true damage: in numbers, and as a bar below. Point at one to see what deals it.
        name: the champion, None for all together."""
        px, box = self.px, Frame(parent, bg=C["panel"])
        parts = mix.percent()
        line = self._line(box, anchor="w")

        def word(text: str, kind: str = "", gap: int = 12) -> None:
            label = Label(line, text=text, font=self.f["small"], fg=DAMAGE[kind][0] if kind in DAMAGE else C["muted"], bg=C["panel"],
                          **({"cursor": "hand2"} if kind else {}))
            label.pack(side="left", padx=(0, px(gap)))
            if kind:
                label.bind("<Enter>", lambda e: self._explain(e.widget, kind, name, teams))
                label.bind("<Leave>", lambda _e: self.tip.hide())
        if mix.source == "games" or not name and mix.source == "items":
            for kind, share in parts.items():
                word(f"{'~' if mix.source == 'items' else ''}{share}% {kind}", kind)
        else:  # there's no average for this: no numbers that only look exact
            if 0.35 < mix.physical < 0.65:
                word("AD", "AD", 0)
                word("and", gap=0)
                word("AP", "AP")
            else:
                word("mostly", gap=0)
                word("AD" if mix.physical >= 0.65 else "AP", "AD" if mix.physical >= 0.65 else "AP")
            if name and teams.sources.get(name, {}).get("TD"):
                word("TD", "TD")
        if mix.maybe:
            word("TD?", "maybe")

        def draw(bar, parts: dict[str, int]) -> None:
            width, x = bar.winfo_width(), 0.0
            bar.delete("all")
            for kind, share in parts.items():
                bar.create_rectangle(x, 0, x + width * share / 100, bar.winfo_height(), fill=DAMAGE[kind][1], outline="")
                x += width * share / 100

        def point(event) -> None:
            left = 0.0
            for kind, share in parts.items():
                width = event.widget.winfo_width() * share / 100
                if event.x < left + width or kind == list(parts)[-1]:
                    return self._explain(event.widget, kind, name, teams, round(left))
                left += width
        bar = Drawing(box, draw, parts, height=px(height), bg=C["card"], cursor="hand2")
        bar.pack(fill="x", pady=(px(1), 0))
        bar.bind("<Motion>", point)
        bar.bind("<Leave>", lambda _e: self.tip.hide())
        return box

    def _explain(self, by: tk.Widget, kind: str, name: str | None, teams: Teams, x: int | None = None) -> None:
        """The box with everything in this game that deals this kind of damage, or with everyone who does."""
        px, f, icons = self.px, self.f, self.app.icons
        rows: list[tuple[str, str, str, str]] = []  # (picture, before the name, name, after it)
        color, notes = DAMAGE.get(kind, (C["text"],))[0], []
        if kind == "maybe":
            title = f"{name}: maybe true damage"
            rows = [(*self._source(Source("rune", rune)), "") for rune in HIDDEN_TRUE]
            notes = ["Has the Domination tree, but the game doesn't", "show which of its small runes. Not counted."]
        elif name:
            title = f"{name}'s {KINDS[kind]}"
            rows = [(*self._source(source), "") for source in teams.sources.get(name, {}).get(kind, ())]
            if name not in teams.sources:
                notes = ["The abilities aren't loaded yet."]
            elif kind == "AD":
                notes = ["and basic attacks" if rows else "Basic attacks"]
        else:
            title = f"Who deals {KINDS[kind]}"
            shares = sorted(((m.percent().get(kind, 0), who) for who, m in teams.mixes.items() if m.source == "games"), reverse=True)
            rows = [(champion_of(who), "", who, f"{share}%") for share, who in shares if share]
            rows += [(champion_of(who), "", who, "mostly") for who, m in teams.mixes.items() if m.source != "games" and (
                m.physical >= 0.65 if kind == "AD" else m.physical <= 0.35 if kind == "AP" else False)]
            notes = ["of their own damage"]

        def fill(box: tk.Frame) -> None:
            def label(parent, text: str, font: str, fg: str) -> tk.Label:
                return tk.Label(parent, text=text, font=f[font], fg=fg, bg=C["card"])
            grid = tk.Frame(box, bg=C["card"])
            grid.pack(padx=px(12), pady=px(9))
            grid.grid_columnconfigure(2, weight=1)
            label(grid, title, "cell",
                  color).grid(row=0, column=0, columnspan=4, sticky="w", pady=(0, px(4)))
            for n, (picture, before, what, after) in enumerate(rows, start=1):
                photo = icons.get(picture, px(24)) or icons.blank(px(24))
                tk.Label(grid, image=photo, bg=C["card"], bd=0).grid(row=n, column=0, sticky="w", pady=px(2))
                if before:
                    label(grid, before, "cell", C["gold"]).grid(row=n, column=1, sticky="w", padx=(px(8), 0))
                label(grid, what, "body", C["text"]).grid(row=n, column=2, sticky="w", padx=(px(8), 0))
                if after:
                    label(grid, after, "body", C["muted"]).grid(row=n, column=3, sticky="e", padx=(px(16), 0))
            for n, note in enumerate(notes, start=len(rows) + 1):
                label(grid, note, "body", C["muted"] if rows else C["text"]).grid(row=n, column=0, columnspan=4, sticky="w")
        self.tip.show(by, (name, kind), fill, x)
