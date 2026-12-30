"""The live screen between locking in your champion and the loading screen: which runes to take."""

from __future__ import annotations

import re
from dataclasses import dataclass

from .build_gui import CardView
from .gui import C, champion_slug
from .options_gui import Switch
from .runes import SHARD_ROWS, Advice, Rune, Setup
from .live import SPELL_NAMES
from .sheet import Button, Frame, Label, Other, paints
from .spells import Choice, SkillAdvice, Skills, SpellAdvice

TREE_COLORS = {8000: "#c8aa6e", 8100: "#dc4747", 8200: "#9faafc", 8400: "#a1d586", 8300: "#49aab9"}  # as in League
_NUMBERS = re.compile(r" of .+? players (?:take them|do that)")  # "27% of Darius players take them, 36% against ..."


@dataclass
class RuneState:
    champ: dict
    advice: Advice | str  # "loading" or "failed"
    spells: SpellAdvice | str | None = None  # which summoner spells to take. None: switched off
    have: frozenset[str] = frozenset()  # the ones you have now
    skills: SkillAdvice | str | None = None  # which skill to max first. None: switched off


class RuneView(CardView):
    def key(self, state: RuneState, ans) -> tuple:
        s, advice = self.s, state.advice
        mine = self._matchup(ans)
        base = (state.champ["key"], s.rune_asked, s.like_for(state.champ["key"]), s.status_of(state.champ["key"]),
                (ans.enemy, mine.win_rate, mine.games) if mine else ans.enemy if ans else None, tuple(sorted(s.builds.failed)),
                self.screen.narrow, self._big(), str(state.spells), state.have, s.spell_asked, str(state.skills), s.skill_asked,
                self.abilities_loaded(state.champ) if state.skills else (),
                tuple(self._spell_loaded(x) for c in state.spells.choices for x in c.spells) if isinstance(state.spells, SpellAdvice) else ())
        if not isinstance(advice, Advice):
            return base + (advice,)
        runes, pages = s.builds.runes, [advice.page, *(p for p, _note in advice.others)]
        trees = {runes.by_id[i].tree for i in advice.page.runes}
        shown = [r for tree in trees for row in runes.rows[tree] for r in row] + [r for row in SHARD_ROWS for r in row]
        shown += [runes.by_id[i] for p in pages[1:] for i in p.runes]
        return base + (str(advice), str(s.importing), tuple([self._loaded(r) for r in shown] + [self._tree_loaded(t) for t in trees]),
                       tuple(bool(self.item_picture(i, 26)) for p in pages for i in self._items_of(p)))

    def _big(self) -> bool:
        """Is there room for larger runes?"""
        return self.screen.room > 12 and not self.screen.narrow

    # ---- pictures (read in the background the first time)

    def _loaded(self, rune: Rune) -> bool:
        there = champion_slug(f"rune {rune.id}") in self.app.icons.raw
        if not there:
            self.s.builds.rune_icon(rune, self.send_icon)
        return there

    def _tree_loaded(self, tree: int) -> bool:
        there = champion_slug(f"tree {tree}") in self.app.icons.raw
        if not there and self.s.builds.runes.tree_icons.get(tree):
            self.s.builds.tree_icon(tree, self.send_icon)
        return there

    def _spell_loaded(self, spell: str) -> bool:
        there = champion_slug(f"spell {spell}") in self.app.icons.raw
        if not there:
            self.s.builds.spell_icon(spell, self.send_icon)
        return there

    def _rune(self, parent, rune: Rune, size: int, ring: str = "") -> Label:
        icons, size = self.app.icons, self.px(size)
        return Label(parent, image=icons.rune(f"rune {rune.id}", size, ring) or icons.blank(size), bg=parent.cget("bg"), bd=0)

    def _items_of(self, page: Setup) -> list:
        return [i for i in (self.s.builds.items.by_id.get(c) for c in page.items) if i]

    @staticmethod
    def _matchup(ans):
        return next((r for r in ans.picks if r.champion == ans.my_pick), None) if ans and ans.enemy else None

    # ---- left: the page to take

    @paints("left")
    def paint(self, state: RuneState) -> None:
        px, box, name = self.px, self.screen.left, state.champ["name"]
        advice = state.advice
        note = advice.note if isinstance(advice, Advice) else "from pros and u.gg"
        head = self.screen._card_head(box, "Runes to take", note, name, help_key="runes", border="gold")
        self.like_button(head, state.champ)
        if not isinstance(advice, Advice):
            text = f"Loading runes for {name}…" if advice == "loading" else f"Couldn't load any runes for {name} yet. Trying again…"
            self._label(box, text, fg="muted" if advice == "loading" else "yellow").pack(anchor="w", padx=px(14), pady=px(8))
            return
        if not self.s.rune_asked:
            self.screen.ask(box, "This is a rune suggestion.", self.screen.keep_runes)
        page = advice.page
        if self.s.rune_asked or self._big():  # no room for both in a small window
            self._goes_with(box, page, (px(4), px(10)), 0, side="bottom", anchor="center")
        self._import_line(box, state)
        middle = Frame(box, bg=C["panel"])
        middle.pack(expand=True)
        self._page(middle, page)

    def _page(self, box, page: Setup) -> None:
        """Like the rune page in League: the main tree on the left, the second one and the shards on the right,
        everything there is to choose from, and the ones to take lit up."""
        px, runes = self.px, self.s.builds.runes
        sizes = (54, 40, 26) if self._big() else (44, 32, 22)  # keystones, runes, shards
        chosen = [runes.by_id[i] for i in page.runes]
        main, second = chosen[0].tree, chosen[-1].tree
        for column, tree in enumerate((main, second)):
            side = Frame(box, bg=C["panel"])
            side.grid(row=0, column=column, sticky="n", padx=(0, 0) if column == 0 else (px(34), 0))
            title = self._line(side, anchor="center", pady=(px(2), px(6)))
            icon = self.app.icons.get(f"tree {tree}", px(20)) if self._tree_loaded(tree) else None
            Label(title, image=icon or self.app.icons.blank(px(20)), bg=C["panel"], bd=0).pack(side="left", padx=(0, px(6)))
            Label(title, text=runes.trees[tree], font=self.f["h2"], fg=TREE_COLORS.get(tree, C["gold"]), bg=C["panel"]).pack(side="left")
            for n, options in enumerate(runes.rows[tree]):
                if n or tree == main:
                    self._choice(side, options, next((o for o in options if o in chosen), None), TREE_COLORS.get(tree, C["gold"]),
                                 sizes[0] if n == 0 else sizes[1])
            if tree == second:
                Frame(side, bg=C["line"], height=px(1)).pack(fill="x", pady=(px(2), px(6)))
                for options, taken in zip(SHARD_ROWS, page.shards):
                    self._choice(side, options, next((o for o in options if o.id == taken), None), C["gold"], sizes[2], named=False)

    def _choice(self, side, options: list[Rune], taken: Rune | None, color: str, size: int, named: bool = True) -> None:
        """One row to choose from."""
        px = self.px
        row = self._line(side, anchor="center", pady=(0, 0 if named else px(3)))
        for option in options:
            self._rune(row, option, size, color if option is taken else "").pack(side="left", padx=px(5 if named else 9))
        if named:
            self._label(side, taken.name if taken else "", "small").pack(pady=(0, px(4)))

    # ---- into the League client

    def _import_line(self, box, state: RuneState) -> None:
        s, px, page = self.s, self.px, state.advice.page
        line = Frame(box, bg=C["panel"])
        line.pack(side="bottom", pady=(px(4), px(6)))
        how = s.importing if s.importing.runes == page.perks else type(s.importing)()
        gold = {"bg": C["gold"], "fg": "#10151a", "hover": "#e0c48a"}
        plain = {"bg": C["card"], "fg": C["text"], "hover": C["hover"]}
        text, look = {"": ("Import into League", gold), "busy": ("Importing…", plain), "done": ("✓  In League", {**plain, "fg": C["green"]}),
                      "failed": ("Try again", gold), "full": ("Replace it", gold)}[how.state]
        replace = how.replace[0] if how.state == "full" and how.replace else None
        if how.state == "failed":
            self._label(box, "League didn't take the runes.", "small", "yellow").pack(side="bottom")
        elif how.state == "full":
            self._label(box, "All your rune pages are in use." + (f" Replace \"{how.replace[1]}\"?" if replace else ""), "small",
                        "yellow").pack(side="bottom")
        if how.state != "full" or replace:
            Button(line, text, lambda: self._import(state, page, replace), font=self.f["btn"], padx=px(16), pady=px(6), **look).pack(side="left")

        def flip() -> None:
            s.rune_import.set(not s.rune_import.get())
            s.option_changed(s.rune_import)
            self.screen.redraw()
        switch = Other(line, "always import", lambda p: Switch(p, s.rune_import, px, self.app.icons))
        switch.pack(side="left", padx=(px(18), px(8)))
        label = Label(line, text="Always import", font=self.f["body"], fg=C["text"], bg=C["panel"], cursor="hand2")
        label.pack(side="left")
        for node in (switch, label):
            node.bind("<Button-1>", lambda _e: flip())

    def _import(self, state: RuneState, page: Setup, replace: int | None = None) -> None:
        self.s.import_runes(state.champ, page, replace)
        self.screen.redraw()

    def _goes_with(self, box, page: Setup, pady, padx, **where) -> None:
        items = self._items_of(page)[:4]
        while sum(len(i.name) for i in items) > (36 if self.screen.narrow else 50):  # what fits in the line
            items.pop()
        if not items:
            return
        line = self._line(box, padx=padx, pady=pady, **where)
        self._label(line, "Goes with", "small", "gold").pack(side="left", padx=(0, self.px(8)))
        for item in items:
            photo = self.item_picture(item, 22)
            if photo:
                Label(line, image=photo, bg=line.cget("bg"), bd=0).pack(side="left")
            self._label(line, item.name, "small").pack(side="left", padx=(self.px(4), self.px(10)))

    # ---- right: your matchup, other pages

    @paints("right")
    def paint_other(self, state: RuneState, ans) -> None:
        px, box = self.px, self.screen.right
        mine = self._matchup(ans)
        if mine:
            self.screen._card_head(box, f"You vs {ans.enemy}", "your champion's win rate in this matchup", ans.enemy)
            line = self._line(box, padx=px(14), pady=(px(2), px(6)))
            self._label(line, f"{mine.win_rate:.1f}%", "h1").pack(side="left")
            self.screen.badge(line, mine.rating).pack(side="left", padx=px(10))
            vs = "" if mine.vs_usual is None else f"{mine.vs_usual:+.1f} vs usual  ·  "
            self._label(line, f"{vs}{mine.games:,} games", fg="muted").pack(side="left")
        else:
            self.screen._card_head(box, "Your matchup", "shows up as soon as your lane opponent is known")
        if state.spells:
            self._spells(box, state)
        if state.skills:
            self._skills(box, state)
        advice = state.advice
        if not isinstance(advice, Advice):
            return
        runes = self.s.builds.runes
        if advice.others:
            self._label(box, "Other rune pages", "small", "gold").pack(anchor="w", padx=px(14), pady=(px(10), px(2)))
        for page, note in advice.others[:3]:
            card = Frame(box, bg=C["panel"])
            card.pack(anchor="w", fill="x", padx=px(14), pady=(px(4), px(6)))
            line = self._line(card)
            for n, rune in enumerate(runes.by_id[i] for i in page.runes):
                self._rune(line, rune, 34 if n == 0 else 26, TREE_COLORS.get(rune.tree, C["gold"])).pack(side="left", padx=(0, px(6)))
            there = self.s.importing.state == "done" and self.s.importing.runes == page.perks
            Button(line, "✓  In League" if there else "Import", lambda p=page: self._import(state, p), font=self.f["small"], bg=C["card"],
                   fg=C["green"] if there else C["text"], hover=C["hover"], padx=px(10), pady=px(3)).pack(side="left", padx=(px(6), 0))
            names = [runes.by_id[i].name for i in page.runes]
            self._label(card, names[0], "h2").pack(anchor="w")
            self._label(card, ", ".join(names[1:]), "small", wraplength=px(480), justify="left").pack(anchor="w")
            self._label(card, note, "small", "muted", wraplength=px(480), justify="left").pack(anchor="w")
            self._goes_with(card, page, (px(3), 0), 0)
        self.failures(box, state.champ)

    def _spells(self, box, state: RuneState) -> None:
        """Which summoner spells to take, and what else could make sense."""
        px, spells = self.px, state.spells
        if self.s.rune_asked and not self.s.spell_asked and isinstance(spells, SpellAdvice):  # one question at a time
            self.screen.ask(box, "This is a spell suggestion.", self.screen.keep_spells)
        head = self._line(box, padx=px(14), pady=(px(8), px(2)))
        self._label(head, "Summoner spells", "small", "gold").pack(side="left")
        self.screen.help_mark(head, "spells").pack(side="left", padx=px(6))
        if not isinstance(spells, SpellAdvice):
            self._label(head, "loading…" if spells == "loading" else "couldn't be loaded yet", "small", "muted").pack(side="left")
            return
        first, *others = spells.choices
        self._pair(box, first, 34, state.have)
        for choice in others[:self._alternatives(state)]:
            self._pair(box, choice, 22, state.have)

    @staticmethod
    def _alternatives(state: RuneState) -> int:
        """How many of them there's room for, next to the other rune pages."""
        return 1 if isinstance(state.advice, Advice) and state.advice.others else 2

    def _pair(self, box, choice: Choice, size: int, have: frozenset[str]) -> None:
        pictures = [self.app.icons.get(f"spell {s}", self.px(size)) if self._spell_loaded(s) else None for s in choice.spells]
        top = self._with_pictures(box, pictures, size, " + ".join(SPELL_NAMES[s] for s in choice.spells), choice.why)
        px = self.px
        if have == set(choice.spells):
            self._label(top, "✓ you have them" if size > 30 or self._big() else "✓", "small", "green").pack(side="left", padx=px(8))
        if choice.warning:
            self._label(top, choice.warning, "small", "yellow").pack(side="left", padx=px(8))

    def _with_pictures(self, box, pictures: list, size: int, title: str, why: str) -> Frame:
        """Pictures, and next to them a title with a reason below (in a small window, a short one behind it, if it's
        only an alternative). Returns the title's line."""
        px, first = self.px, size > 30
        line = self._line(box, padx=px(14), pady=px(3 if first or self._big() else 1))
        for photo in pictures:
            Label(line, image=photo or self.app.icons.blank(px(size)), bg=C["panel"], bd=0).pack(side="left", padx=(0, px(4)))
        text = Frame(line, bg=C["panel"])
        text.pack(side="left", padx=(px(6), 0))
        top = self._line(text)
        self._label(top, title, "h2" if first else "small").pack(side="left")
        if first or self._big():
            room = (385 if self.screen.narrow else 460) - len(pictures) * (size + 4)
            self._label(text, why, "small", "muted", wraplength=px(room), justify="left").pack(anchor="w")
        else:
            self._label(top, _NUMBERS.sub("", why), "small", "muted").pack(side="left", padx=(px(10), 0))
        return top

    def _skills(self, box, state: RuneState) -> None:
        """Which skill to max first, and what else players do."""
        px, s, skills = self.px, self.s, state.skills
        if s.rune_asked and (s.spell_asked or not state.spells) and not s.skill_asked and isinstance(skills, SkillAdvice):  # one question at a time
            self.screen.ask(box, "This is a skill suggestion.", self.screen.keep_skills)
        head = self._line(box, padx=px(14), pady=(px(8), px(2)))
        self._label(head, "Skills to max", "small", "gold").pack(side="left")
        self.screen.help_mark(head, "skills").pack(side="left", padx=px(6))
        if not isinstance(skills, SkillAdvice):
            self._label(head, "loading…" if skills == "loading" else "couldn't be loaded yet", "small", "muted").pack(side="left")
            return

        def show(choice: Skills, size: int) -> None:
            pictures = [self.ability_picture(state.champ, key, size) for key in choice.order] if any(self.abilities_loaded(state.champ)) else []
            top = self._with_pictures(box, pictures, size, "  ›  ".join(choice.order), choice.why)
            if choice.start and (size > 30 or self._big()):
                self._label(top, f"start with {', '.join(choice.start)}", "small", "text").pack(side="left", padx=px(12))
        show(skills.choices[0], 34)
        for choice in skills.choices[1:1 + self._alternatives(state)]:
            show(choice, 22)
