"""The live screen during a game: what to build, and what about the two teams led to it."""

from __future__ import annotations

import tkinter as tk
from collections import Counter

from .builds import HIDDEN_TRUE, Ability, Build, Item, Mix, Situation, Source, Teams, ability_name, champion_of, icon_name, labels
from .data import Lane
from .gui import C, Popup, champion_slug
from .live import SPELL_NAMES
from .sheet import Button, Drawing, Frame, Label, Node, paints
from .spells import Skills
from .tips import cuts_healing

DAMAGE = {"AD": ("#ee8a5c", "#c1602f"), "AP": ("#7ea8f8", "#3f6fc4"), "TD": ("#f0f2f5", "#d5dae1"),  # text, bar
          "hybrid": ("#c9a2f2", "#8d63c0")}
HELPS = {"AD": "armor helps, magic resist hardly", "AP": "magic resist helps, armor hardly",
         "hybrid": "you need both armor and magic resist"}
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

    def failures(self, box, champ: dict) -> None:
        """Say so if a site couldn't be read, or has nothing about the chosen player."""
        s, cid = self.s, champ["key"]
        key, name = s.like_for(cid)
        lines = [f"{site} couldn't be read just now, so its numbers are missing." for site in sorted(s.builds.failed)]
        if key and s.builds.ready(cid, key) and not s.builds.setups.get((cid, key)) and not (
                key.startswith("pro:") and any(g.player == name for g in s.builds.pro.get(cid, []))):
            looked = s.builds.looked.get((cid, key), 0)
            lines.append(f"{name} has no games on {champ['name']}" + (f" in the latest {looked} matches" if looked else "")
                         + ": showing all pros.")
        for text in lines:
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

    def key(self, state, situation: Situation) -> tuple:
        """Changes when there's something new to draw."""
        s = self.s
        cid = situation.me.champ["key"]
        base = (s.build_asked, s.behind_asked, s.advice_asked, s.like_for(cid), s.status_of(cid), tuple(f.champ["name"] for f in situation.allies + situation.enemies),
                s.app.rank_text(),
                tuple(sorted(s.builds.failed)), self.screen.narrow, self.screen.room > 12)
        if not isinstance(state, Build):
            return base + (state,)
        shown = [r.item for r in state.rows] + state.start + state.buy_now
        b = state.behind
        return base + (b and (b.champ["name"], b.gold, b.levels, tuple(i.id for i in state.usual)), tuple((r.item.id, r.owned, *r.why) for r in state.rows), state.missing_gold, state.pro_games, state.keystone, state.like,
                       tuple(i.id for i in state.start + state.buy_now), str(state.teams), str(state.advice), str(state.watch), state.some_boots, str(state.skills), self.abilities_loaded(situation.me.champ) if state.skills else (), self._may_have_boots(state, situation), state.left_out and (state.left_out[0].id, state.left_out[1]), tuple(f.champ["key"] in s.builds.abilities for f in situation.enemies),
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
                s.spell_timers.get(), bool(s.game and not s.over and s.builds.cooldowns), self.screen.tight, tuple(s.spell_left(*x) for x in spells))

    @paints("teams")
    def paint_teams(self, situation: Situation) -> None:
        px, screen = self.px, self.screen
        ours, theirs = screen._team_cards()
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
                cell = screen._player(strip, n, name, "gold" if me else "panel", name, "gold" if me else "text", fighter.spells, whose)
                running = sorted((back, spell) for (w, spell), back in self.s.timers.items() if w == whose)
                if running:  # when they're back, on the game's clock
                    one = len(running) == 1 or screen.tight
                    text = "  ".join(f"{SPELL_NAMES[spell] if one else SPELL_NAMES[spell][0]} {back // 60}:{back % 60:02d}"
                                     for back, spell in running[:1 if one else 2])
                    self._label(cell, text, "small", "gold").pack(padx=(0, screen.beside(text, whose)))
                    continue
                who, status = fighter.known_as
                line = self._line(cell, anchor="center", padx=(0, screen.beside(who, whose)))
                mark = self.app.icons.badge(status, px(14)) if who else None
                if mark:  # you're playing with a pro or streamer
                    Label(line, image=mark, bg=C["panel"], bd=0).pack(side="left", padx=(0, px(4)))
                self._label(line, "you" if me else who if len(who) <= 11 else who[:10] + "…", "small", "gold" if me else "muted").pack(side="left")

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
        elif state.behind and not s.behind_asked and state.usual != [r.item for r in state.rows if not r.owned]:
            self.screen.ask(box, "Safer items, as you're behind.", self.screen.keep_behind)
        elif state.advice + state.watch and not s.advice_asked:
            self.screen.ask(box, "This is advice for this game.", self.screen.keep_advice)
        if state.behind:
            self._behind(box, state)
        self._advice(box, state.advice[:(2 if self.screen.room > 12 else 1) - bool(state.behind)])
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

    def _advice(self, box, tips: list) -> None:
        px, roomy = self.px, self.screen.room > 12
        for tip in tips:
            self._label(box, tip.title, "cell", "yellow").pack(anchor="w", padx=px(14), pady=(0, 0 if roomy and tip.more else px(5 if roomy else 2)))
            if roomy and tip.more:
                self._label(box, tip.more, "small", "muted").pack(anchor="w", padx=px(14), pady=(0, px(7)))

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
        notes = []
        if t.healers and cuts_healing(situation.me.items, self.s.builds.items):
            notes.append(("You already cut their healing.", "muted"))
        elif t.healers and not t.we_have_wounds:
            notes.append(("Nobody on your team cuts their healing yet.", "yellow"))
        elif t.healers:
            notes.append((f"{t.we_have_wounds} already cuts their healing.", "muted"))
        if any("nobody on your team cuts it" in tip.title for tip in state.advice[:2 if self.screen.room > 12 else 1]):
            notes.clear()  # it's said on the left
        notes += [(tip.title, "yellow") for tip in state.watch]
        lack = [x for x in ("" if t.we_have_tank else "no tank besides you" if self._i_am_tank(situation) else "no tank",
                            f"hardly any {t.we_lack} damage" if t.we_lack else "") if x]
        if lack:
            notes.append((f"Your team has {' and '.join(lack)}.", "muted"))
        for n, (text, color) in enumerate(notes[:5 if self.screen.room > 12 else 2]):
            self._label(box, text, "small" if color == "yellow" else "body", color, wraplength=px(420 if self.screen.narrow else 530), justify="left").pack(anchor="w", padx=px(14), pady=(px(10 if n == 0 else 2), 0))
        self.failures(box, situation.me.champ)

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


    @staticmethod
    def _i_am_tank(situation: Situation) -> bool:
        return "Tank" in situation.me.champ.get("tags", ())
