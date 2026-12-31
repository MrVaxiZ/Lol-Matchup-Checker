"""Entry point for the packaged app (PyInstaller needs a script, not `-m`).

`"Peel.exe" --selftest` checks that everything needed was bundled, then exits.
"""

import sys


def selftest() -> int:
    from pathlib import Path

    # same as the GUI: a windowed .exe has no console, so print into a file next to the exe
    log_path = Path(sys.executable).with_name("selftest.txt") if getattr(sys, "frozen", False) else None
    out = open(log_path, "w", encoding="utf-8") if log_path else sys.stdout  # noqa: SIM115
    ok = True

    def check(label, fn):
        nonlocal ok
        try:
            detail = fn()
            print(f"OK    {label}" + (f": {detail}" if detail else ""), file=out)
        except Exception as exc:
            ok = False
            print(f"FAIL  {label}: {type(exc).__name__}: {exc}", file=out)

    check("gui", lambda: __import__("lol_matchup_checker.gui", fromlist=["App"]) and None)
    check("u.gg data reader", lambda: __import__("lol_matchup_checker.ugg_data", fromlist=["UggData"]).UggData.__name__
          and __import__("curl_cffi").__version__)
    check("live champ select", lambda: __import__("lol_matchup_checker.live_gui", fromlist=["LiveScreen"]).LiveScreen.__name__
          and __import__("ssl").OPENSSL_VERSION)
    check("builds", lambda: __import__("lol_matchup_checker.rune_gui", fromlist=["RuneView"]).RuneView.__name__
          and __import__("lol_matchup_checker.ingame", fromlist=["GameWatcher"]).GameWatcher.__name__)
    check("updates", lambda: __import__("lol_matchup_checker.update_gui", fromlist=["Updates"]).Updates.__name__)
    check("excel (openpyxl)", lambda: __import__("openpyxl").__version__)
    check("icons (Pillow)", lambda: __import__("PIL").__version__)
    check("badge letters", lambda: __import__("PIL.ImageFont", fromlist=["x"]).load_default(20).getlength("S") > 0 or 1 / 0)

    def window():
        """A real window (only for a moment) with text, a picture and the list's scrollbar."""
        import io
        import tkinter as tk
        from tkinter import ttk

        from PIL import ImageTk
        from PIL.WebPImagePlugin import WebPImageFile

        from lol_matchup_checker.gui import asset

        root = tk.Tk()
        try:
            root.attributes("-alpha", 0.0)
            ttk.Style(root).theme_use("clam")
            photo = ImageTk.PhotoImage(WebPImageFile(io.BytesIO(asset("home-sit.webp").read_bytes())).convert("RGBA"), master=root)
            for part in (tk.Label(root, image=photo), tk.Label(root, text="Łódź 한국 ⚙"), ttk.Scrollbar(root), tk.Entry(root)):
                part.pack()
            root.update()
            return f"{photo.width()}x{photo.height()}, Tk {root.tk.call('info', 'patchlevel')}, {root.tk.call('encoding', 'system')}"
        finally:
            root.destroy()

    check("window and pictures", window)
    if sys.platform == "win32":
        check("tray", lambda: __import__("pystray").Icon.__module__)
    check("Zest", lambda: __import__("PIL.WebPImagePlugin", fromlist=["x"]).WebPImageFile(
        __import__("lol_matchup_checker.gui", fromlist=["asset"]).asset("zest-waiting.webp")).convert("RGBA").size)
    check("Zest on the front page", lambda: __import__("lol_matchup_checker.zest_home", fromlist=["x"]) and len(__import__("json").loads(
        __import__("lol_matchup_checker.gui", fromlist=["asset"]).asset("home.json").read_text(encoding="utf-8"))))
    check("Zest on the other pages", lambda: [__import__("PIL.Image", fromlist=["x"]).open(
        __import__("lol_matchup_checker.gui", fromlist=["asset"]).asset(f"zest-{mood}.webp")).convert("RGBA").width
        for mood in ("seek", "notes", "loading", "ready", "calm")])
    check("window icon", lambda: __import__("lol_matchup_checker.gui", fromlist=["asset"]).asset("icon.png").exists() or 1 / 0)

    def online(label, fn):  # only for information: being offline isn't a broken build
        try:
            print(f"net   {label}: {fn()}", file=out)
        except Exception as exc:
            print(f"net   {label}: NOT READABLE ({type(exc).__name__}: {exc})", file=out)

    def sources():
        from lol_matchup_checker import builds, runes, ugg_data
        from lol_matchup_checker.data import Lane

        version = ugg_data._get_json(f"{ugg_data.DDRAGON}/api/versions.json")[0]
        items = builds.Items(ugg_data._get_json(f"{ugg_data.DDRAGON}/cdn/{version}/data/en_US/item.json"))
        patch = "_".join(version.split(".")[:2])

        def pros():
            games = builds.read_probuilds(ugg_data._get_bytes(builds.PROBUILDS + "Darius").decode("utf-8", "replace"), items, rune_list)
            known, runes_known = sum(bool(g.versus) for g in games), sum(bool(g.keystone) for g in games)
            return (f"{len(games)} Darius games ({known} with the opponent, {runes_known} with the keystone, "
                    f"{len({g.player for g in games})} players), latest: " + ", ".join(i.name for i in items.finished(games[0].items)))

        def players():
            raw = ugg_data._get_json(f"{ugg_data.BASE}/overview/{patch}/ranked_solo_5x5/122/1.5.0.json")
            o = builds.read_overview(raw, Lane.TOP, ugg_data.EMERALD_PLUS)
            return f"{o.games} Darius games, core: " + ", ".join(i.name for i in items.finished(o.core))

        def streamers():
            found = runes.read_mid(ugg_data._get_bytes(f"{runes.MID}/champion/Darius").decode("utf-8", "replace"), rune_list, items)
            his = runes.read_mid(ugg_data._get_bytes(f"{runes.MID}/streamer/raidergo/Darius").decode("utf-8", "replace"), rune_list, items)
            return (f"{len(found.setups)} Darius setups, players: " + ", ".join(n for _s, n, _g in found.players)
                    + "; RaiderGO: " + "; ".join(f"{s.games} games {rune_list.by_id[s.keystone].name}" for s in his.setups))
        rune_list = runes.Runes(ugg_data._get_json(f"{ugg_data.DDRAGON}/cdn/{version}/data/en_US/runesReforged.json"))
        online("ProBuilds.net", pros)
        online("MID.GG", streamers)
        def latest():
            from lol_matchup_checker import deeplol

            people = deeplol.People()
            site = deeplol.DeepLol(ugg_data._get_json, people)
            _puuid, who = site.summoner(deeplol.Account("EUW1", "EMPEROR AGURIN", "ROYAL"))
            games = [g for g in site.latest(deeplol.Account("KR", "RaiderGO", "R1GO"), 122)["games"] if g["champion"] == 122]
            last = ", ".join(i.name for i in items.finished(games[0]["items"])) if games else "none"
            return f"{who}; RaiderGO: {len(games)} latest Darius games, last one: {last}; pros seen on the way: {len(people.known)}"
        online("DeepLoL", latest)

        def playing():
            """Who's listed for Darius, and can they be loaded?"""
            from collections import Counter

            from lol_matchup_checker import deeplol

            site = deeplol.DeepLol(ugg_data._get_json, deeplol.People())
            mains = site.mains(122)
            games = builds.read_probuilds(ugg_data._get_bytes(builds.PROBUILDS + "Darius").decode("utf-8", "replace"), items, rune_list)
            pros = {n: [g.match for g in games if g.player == n] for n, many in Counter(g.player for g in games).items() if many >= builds.PRO_PLAYS_IT}
            loaded = {n: sum(bool(runes.tidy(g["runes"], rune_list)) for g in site.played(ids, 122)[0].values()) for n, ids in pros.items()}
            first = max(mains, key=lambda m: m["games"])
            his = site.latest(deeplol.Account(*first["account"]), 122, puuid=first["puuid"])["games"]
            return (f"{len({m['name'] for m in mains})} pros and streamers mainly play Darius; {first['name']}: {sum(g['champion'] == 122 for g in his)} games loaded; "
                    "ProBuilds: " + ", ".join(f"{n} {loaded[n]} of {len(pros[n])} games with runes" for n in pros))
        online("Players of a champion", playing)

        def dealt():
            page = ugg_data._get_bytes(builds.LOLALYTICS.format("shaco")).decode("utf-8", "replace")
            return "Shaco's damage: " + ", ".join(f"{v}% {k}" for k, v in builds.read_damage(page).percent().items())
        online("LoLalytics", dealt)

        def taken():
            from lol_matchup_checker import spells

            page = ugg_data._get_bytes(builds.LOLALYTICS_VS.format("jinx", "leona") + "?lane=bottom").decode("utf-8", "replace")
            found = spells.as_played(spells.read_played(page), Lane.ADC)
            return ("Jinx against Leona: " + ", ".join(f"{'+'.join(s[8:] for s in p)} {g}" for p, (_w, g) in list(found.spells.items())[:4])
                    + "; max " + ", ".join(f"{o} {g}" for o, (_w, g) in list(found.skills.items())[:2]) + f"; {len(found.paths)} paths")
        online("LoLalytics' summoner spells and skills", taken)
        online("u.gg builds", players)
        return f"{sum(i.finished for i in items.by_id.values())} finished items, patch {version}"

    online("Riot's item list", sources)
    print("ALL OK" if ok else "SOME CHECKS FAILED", file=out)
    if log_path:
        out.close()
    return 0 if ok else 1


if __name__ == "__main__":
    if "--selftest" in sys.argv:
        sys.exit(selftest())
    from lol_matchup_checker.gui import main

    sys.exit(main())
