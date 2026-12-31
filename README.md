<p align="center">
  <img src="lol_matchup_checker/assets/icon.png" width="120" alt="Peel">
</p>

<h1 align="center">Peel</h1>

<p align="center">
  <b>Your best pick, runes and build for League of Legends, live next to the game.</b><br>
  Free, no ads, open source. <i>Formerly LoL Matchup Checker.</i><br>
  Live win rates from <a href="https://u.gg">u.gg</a>, colour-coded and saved to Excel.
</p>

<p align="center">
  <a href="https://github.com/MrVaxiZ/Lol-Matchup-Checker/releases/latest/download/Peel.exe"><b>⬇ Download for Windows</b></a>
  &nbsp;·&nbsp; <a href="#-how-to-use">How to use</a>
  &nbsp;·&nbsp; <a href="#-ratings">Ratings</a>
  &nbsp;·&nbsp; <a href="#-faq">FAQ</a>
</p>

<p align="center">
  <img src="docs/champ-select.webp" width="850" alt="Champ select in Peel: a ban suggestion, the best pick as soon as the opponent locks in, then the runes, imported into League with one click">
</p>

<p align="center"><sub>The recordings here show a pretend game. The win rates are u.gg's from patch 26.24; the other numbers are examples.</sub></p>

---

<p align="center">
  <img src="lol_matchup_checker/assets/zest-champ-select.webp" width="230" alt="Zest, an orange with long hair made of peel">
</p>

**Zest** says hi when you start the app, and on the front page she's somewhere else each time. On the live screen she shows at a glance what's going on: she sleeps until there's a champ select, looks at the picks with you, puts on a crown
when you're far ahead, and cries when you lose. While you play she keeps still. On the other pages she looks for counters with you, runs while your results load and cheers when they're ready. You can turn her off under **⚙ Options**.

---

## ⚡ Get started

**You only need one file.**

1. Download **[Peel.exe](https://github.com/MrVaxiZ/Lol-Matchup-Checker/releases/latest/download/Peel.exe)**.
2. Double-click it.

No Python and nothing else to install. A full matchup sheet takes seconds: the app reads u.gg's data directly.

> **"Windows protected your PC"?** Click **More info → Run anyway**. Windows shows this for any app that isn't code-signed.

---

## 🎮 How to use

| | |
|---|---|
| **1. Pick a mode** | **Find counters**: who beats an enemy champion. **Matchup sheet**: your champions vs every laner. |
| **2. Pick a lane** | Top, Jungle, Mid, ADC or Support. *Counters* also has **Auto** (the role the champion is played in most). |
| **3. Pick champions** | Click the icons, or type to search (`j4`, `robal`, `ksante` work too) and press **Enter**. |
| **4. Press START** | Watch the progress and the log. **Stop** cancels the run. |
| **5. Read the results** | Click a grade like **S** to highlight only those; click it again to show all. **Open Excel** opens the saved file. |

**Find counters**

<p align="center">
  <img src="docs/find-counters.webp" width="850" alt="Find counters: search for Darius, press START and see who beats him, best first">
</p>

**Matchup sheet**

<p align="center">
  <img src="docs/matchup-sheet.webp" width="850" alt="Matchup sheet: five champions against every top laner, filtered by grade and by enemy">
</p>

**Back and forward:** the side buttons of your mouse (4 and 5) go back to the page you were on and forward again, like in a browser. Your last results are kept too.

### ◉ Live champ select

Open **Live champ select** and leave the app running next to League. It connects to the League client by
itself, sees the role you queued for or were given, and shows **your best pick from your pool** the moment
your lane opponent locks in. You don't need to type anything.

Once the game starts, it shows what to build and what you're up against:

<p align="center">
  <img src="docs/in-game.webp" width="850" alt="In game: the next item and what to buy now, the enemies' damage types, summoner spell timers and tips">
</p>

- **Your pool:** add the champions you play for each role once. The app keeps them.
- **Who's your lane opponent?** The enemy team's roles aren't shown in champ select, so the app works them
  out from what each champion is usually played as, and no two enemies can share a lane. For example,
  Darius is usually top, but if Aatrox already locked in, Darius is probably the jungler. It shows how sure it is.
  If you know better (say Aatrox is the one jungling), **click Aatrox** in the enemy team: everything switches to
  that matchup. Click him again to go back to the automatic guess.
- **You pick first?** As long as your opponent isn't known, it shows the **safest pick right now**: how each of your
  champions does on average against everyone you could still meet (often-picked opponents count more, banned and taken
  ones don't count), and its worst matchup. It turns into the exact answer once your opponent locks in.
- **Your rank:** the numbers come from games at your own rank, read from the League client. Pick another rank under
  **⚙ Options**, or with the **Rank** button in the other two modes. Until your rank is known, it's Emerald+.
- **Your games:** your own wins and losses with each champion in your last 100 games (normals and ranked).
- **Team hints:** tells you if your team has no tank or hardly any magic or physical damage yet, and who in your pool
  would add it. It's only a hint and doesn't change the order. You can turn it off under **⚙ Options**.
- **Ban suggestion:** while you still have to ban, it suggests the champions your pool does worst against,
  counting how often each one is picked (a counter nobody plays isn't worth a ban). The first time, it asks
  whether to keep showing it. You can turn it on or off later under **⚙ Options**.
- **Runes, after you lock in:** from then until the loading screen it shows the full rune page to take, laid out like in
  League: both trees and the shards, with the ones to take lit up. It takes the keystone most pros use and the page usually played with it; other pages are next to it. When the game
  starts loading you can't change runes anymore, so they make room for the item build.
- **Import into League:** one click makes that page your current one in the League client. With **Always import** it happens by
  itself after you lock in: once per champ select (and again if you choose another player), so it doesn't undo what you change
  afterwards. The app keeps one page of its own there, called "Peel" and the champion, and only replaces that one. If all your
  pages are in use, it asks before it replaces one of yours. It's off until you switch it on.
- **Build like one player:** pros build quite differently. Click **Like: all pros** (or **⚙ Options → Runes and items
  like**) and pick a player who plays that champion a lot, say RaiderGO for Darius or Agurin for Elise. You get their runes
  and their first item; their other core items count a lot, but only if they make sense in this game. It's remembered for each champion. A red **S** marks
  streamers, a blue **P** pros. Only those who really play that champion are listed, not everyone who once did: who mainly
  plays it (DeepLoL), has a page about it on MID.GG, or has at least 3 of the latest ~45 games on ProBuilds. **More players…**
  shows all of them with team, server and number of games, and takes any Riot ID (`Name#TAG`), also a friend's. Their latest matches
  are read from [DeepLoL](https://www.deeplol.gg): the runes, and the items in the order they bought them.
  For streamers without recent matches there, it's [MID.GG](https://mid.gg)'s summary of their games.
- **Playing with a pro or streamer?** Once the game starts, their name and badge are shown under their champion.
- **What to build, once the game starts:** the screen turns into a build for this game. It starts from what pros build on
  your champion ([ProBuilds.net](https://probuilds.net)) and what players at your rank build (u.gg), and picks what fits
  both teams: the enemies' damage, tanks, healing, shields and crit, and what your own team lacks. Items go with
  runes: it uses the games played with the keystone you took. The next item is at the top, with what to buy right now for
  the gold you have. The reason is written under each item, and it follows what everyone buys. If at least four of them deal mostly the
  same kind of damage, it says so on top, and which items protect you from it. The first time, it asks whether
  to keep showing it. Summoner's Rift only.
- **Summoner spells next to the runes:** which two to take, from how often players of your champion really take them (LoLalytics,
  Emerald and above), in general and against each enemy you can already see. Jinx players take Cleanse in 5% of their games, for example,
  but in 32% against Leona. It also looks at what your lane partner has, so you don't both bring Heal. ✓ shows that you have them.
- **Which skill to max first**, and where the first three points go: from the same counted games, also against each enemy. It's next to
  the runes, and in one line under your build during the game.
- **Bot lane boots:** once the bot lane quest is done, your boots move to a slot of their own, and the game doesn't tell apps what's in it.
  The app remembers them, notices most later purchases from your gold, and plans six items plus boots. If it can't know (you
  started it in the middle of a game, for example), press **I have boots** next to them.
- **Items that make no sense in your game are left out:** Frozen Heart against four mages, for example, even if the player you
  follow always builds it. The app says which one it left out and why. It looks at armor and magic resist with League's own
  formula (so a third armor item is worth less than the first), at what an item's passive needs (enemies who live off basic attacks,
  crit, healing, shields), and at how you're doing: after three or more kills without dying, items that keep you alive count more,
  Guardian Angel most of all. If all of a tank's usual items protect from the wrong kind of damage, another tank item takes their
  place. How much each of these counts is a judgment, not a measured win rate.
- **Tips for this game:** a small table below the enemies, the most important first. Only what's certain from the game, and only if
  it says what to do. If there are many, the least important ones are left out.
  - **Important:** who is far ahead and the cheap part that already protects you, healing that nobody on your team cuts, most enemies
    dealing the same kind of damage, enemies who buy armor or magic resist against you, and that you still have no boots.
  - **Useful:** what to sell when your inventory is full, an elixir when your build is done, what to
    swap a used-up Guardian Angel for until it's ready again (with a full build and enough gold), who loses Mejai's stacks when they die,
    who can survive a kill or block an ability, whom control wards reveal, who cuts your healing, and Quicksilver Sash against
    ultimates that hold you in place.
  - **Info:** just so you know, like who turns really invisible (control wards don't help) or what your team doesn't have.
  - **Don't want one of them?** Press its **✕** and you'll never see that kind of tip again, in any game. To get it back, open the
    **garbage bin** under **⚙ Options**. The whole table can be switched off there too.
- **What you're up against:** one line per enemy, with how much of their damage is physical (AD), magic (AP) and true damage
  (TD, which ignores armor and magic resist), and what else matters: tanky, squishy, heals, shields, stuns, crits.
  - The numbers are averages from many real games of that champion ([LoLalytics](https://lolalytics.com)). The game doesn't show
    what the enemies really deal, so they're not a measurement of your game, but they're checked against it: AP and TD only count
    if something deals them, like an ability, Ignite, an item or the keystone. Point at a number to see exactly what.
  - The game doesn't show small runes. If someone may have Cheap Shot or Sudden Impact, it says **TD?** and doesn't count it.
  - If someone who can go either way, like Shaco or Kai'Sa, makes up their mind, or anyone builds something else than usual, a
    **Notice!** says so ("Shaco goes AP"). There's no average for that, so it then says "mostly AP" instead of numbers.
  - The border around each icon shows what they deal most: orange for AD, blue for AP, purple for both.
- **Summoner spells** are next to everyone's portrait. In champ select only your team's: League hides the enemies' until the game.
- **After the game** everything stays on the screen until your next champ select. If the game stops answering without having ended,
  because the connection was lost or it crashed, the title says **Disconnected** in red; once you're back in, it goes on by itself.
  **↻ Refresh** clears it and asks League and the websites for everything again. During a game it keeps the game and loads the rest again.
  If a website doesn't answer, the app tries again by itself after a few seconds.
- **Summoner spell timer:** off until you switch it on under **⚙ Options**. Saw someone use a summoner spell? Click it in the app: it
  counts down and shows when it's back on the game's clock. It takes the spell's normal cooldown minus 5 seconds, the time you
  need to get to the app. Clicked by mistake? Click again. The app can't see by itself when a spell is used.
- **Behind in lane?** If your lane opponent gets clearly ahead (about 700 gold, or two levels), the screen says by how much and
  changes the next two items: ones that protect you from that opponent, and cheaper ones. Armor or magic resist parts are bought
  first. They're still only items really built on your champion, and once you've caught up the usual build is back. The game
  doesn't show the enemy's gold, so it's worked out from minions, kills, assists and items. The first time, it asks whether to
  keep it; you can change that under **⚙ Options**.
- **Banned or taken** champions in your pool are greyed out. Your current pick is highlighted.
- **Best counters** lists anyone who beats your opponent; ★ marks the champions in your pool.
- **Fast:** while you're in the lobby or in queue, it already loads u.gg's data for your role and pool, and
  keeps a copy on disk. When your opponent locks in, it only looks the answer up in memory. How long
  that took (about 15–20 ms) is at the bottom left.
- **⚙ Options:** everything that can be switched on or off is in one window: the suggestions, whose runes and items you
  want, bringing the window to the front when your opponent locks in, keeping it always on top, and **opening this screen
  when the app starts**. When champ select starts, the app switches to this screen by itself.
- Not sure what a number means? Hover the small **?** next to it.
- It only **reads** champ select and the running game through League's own local connections (what the game shows is
  what you see on the scoreboard). The one thing it ever changes is its own rune page, if you import it. It never clicks or
  types anything in League.

### Start with Windows and wait in the tray

Switch on **Start with Windows and wait in the tray** under **⚙ Options**. The app then starts
hidden next to the clock, and opens by itself when champ select starts. Closing the window only hides it; to really
close it, right-click the icon and choose **Quit**. It hardly uses any CPU while it waits.

### Good to know

- **Remember my picks** keeps your champions and settings for next time.
- The window opens where you left it: same monitor, position and size, maximized or not. If that monitor isn't
  connected, it opens on your main one.
- Only one copy runs at a time: opening the app again brings the open window to the front.
- **Updates:** the app looks for a new version when it starts, when you open its window, and every 15 minutes. **⚙ Options → Check for
  updates** looks right away and shows which version you have. When a new version is out, the app asks whether to update. **Update now** downloads it, checks it
  against GitHub's checksum, replaces the .exe and restarts, keeping your champions and settings. **Skip this
  version** stays quiet until the next one. It never asks, and never restarts, during champ select or a game.
- A full run takes seconds, and every run gets u.gg's latest numbers.
- Excel files go to **Documents\Peel** (or **Documents\LoL Matchup Checker**, if you already have that folder).

---

## 🎨 Ratings

Your win rate in the matchup:

| Rating | Meaning | Win rate |
|:---:|---|:---:|
| 🟣 `S+` | Best possible pick | 60%+ |
| 🔵 `S` | Great pick | 55–60% |
| 🟢 `A` | Good pick | 53–55% |
| 🟩 `B` | Slight edge | 51–53% |
| 🟨 `C` | Skill matchup: even, it comes down to who plays better | 49–51% |
| 🟥 `D` | Don't pick | below 49% |

Matchups with few games (under 100 by default) are shown greyed out, because there isn't enough data to trust them.

---

## ❓ FAQ

<details>
<summary><b>It says "couldn't read u.gg's data"</b></summary>

Check your internet connection and try again. If it keeps happening while u.gg itself works, u.gg probably changed
its data files: look for a newer version of the app, or open an issue here on GitHub.
</details>

<details>
<summary><b>How do I get fresh numbers?</b></summary>

Every run downloads u.gg's latest data, so the numbers are always current. Live champ select keeps a copy on disk and refreshes it every few hours.
</details>

<details>
<summary><b>Where does the app keep its files?</b></summary>

| What | Where |
|---|---|
| Excel files | `Documents\Peel` (`Documents\LoL Matchup Checker` if you had the app under its former name) |
| Settings, champion icons, live data | `%LOCALAPPDATA%\lol-matchup-checker` |
| What went wrong, if anything did | `%LOCALAPPDATA%\lol-matchup-checker\errors.txt` |

To remove everything, turn off **Start with Windows** first, then delete the .exe and those folders. Versions up to 2.1
could download a browser to `%LOCALAPPDATA%\ms-playwright`. The app doesn't need it anymore, so you can delete that
folder too (unless you use Playwright for something else).
</details>

<details>
<summary><b>Live champ select says "League client not running"</b></summary>

The app finds League through the `lockfile` that the client writes into its install folder while it runs. It
checks Riot's record of where League is installed, then the usual folders. If League is somewhere unusual, it
reads the address from the running client instead, which takes a second. If it still can't find it, set the
environment variable `LMC_LEAGUE_DIR` to your League folder (the one with `LeagueClient.exe`).
</details>

<details>
<summary><b>The app starts slowly</b></summary>

A one-file .exe unpacks itself on every start, and Windows Defender checks what it unpacks, so it takes a moment
(most of all the first time). Newer versions are much lighter: if yours is over 20 MB, download the latest one.
</details>

<details>
<summary><b>A champion I want isn't on the list for a lane</b></summary>

By default, only champions picked in at least 0.5% of that lane's games are checked, the same as u.gg's tier list. Lower **Min pick %** (0 = everyone).
</details>

---

## 🧑‍💻 For developers

<details>
<summary><b>Run from source</b></summary>

Needs Python 3.10+.

```bash
git clone https://github.com/MrVaxiZ/Lol-Matchup-Checker
cd Lol-Matchup-Checker
pip install -r requirements.txt
```

Then double-click **`gui.cmd`**, or run `python -m lol_matchup_checker.gui`.
</details>

<details>
<summary><b>Command line</b></summary>

```bash
# Matchup sheet: your champions vs every jungler -> Matchups.xlsx
python -m lol_matchup_checker gen --lane jg --champs elise j4 robal sylas

# Counters: who beats Darius (role auto-detected) -> Counters.xlsx
python -m lol_matchup_checker.counters darius
python -m lol_matchup_checker.counters vlad --lane mid --top 15

# List champion aliases
python -m lol_matchup_checker alias
```

After `pip install -e .` the shortcuts `lol-matchup`, `lol-counters` and `lol-matchup-gui` work too.

| Option | What it does | Default |
|---|---|---|
| `--lane` | `top`, `jg`, `mid`, `adc`, `sup` (counters: optional, auto-detected) | |
| `--patch 26.18` | Data for a specific patch | latest |
| `--rank gold` | Whose games to count: `iron` ... `challenger`, `overall`, or `emerald_plus` and so on | `emerald_plus` |
| `--min-pick-rate` | Only check opponents picked in at least this % of games | `0.5` |
| `--out` | Excel file path | `Matchups.xlsx` / `Counters.xlsx` |
| `--top` / `--min-matches` | *Counters:* how many to print / low-sample cutoff | `10` / `100` |
</details>

<details>
<summary><b>Build the .exe</b></summary>

- **On your PC:** double-click **`build_exe.cmd`**. It produces `dist\Peel.exe` and runs a self-test.
- **Publish a release:** commit your changes, then double-click **`release.cmd`** and type the new version (e.g. `2.1.0`). It updates the version number, commits, tags and pushes. GitHub Actions (`.github/workflows/build-exe.yml`) then builds the exe on Windows, writes the release notes (download section, your commit messages since the last version, a checksum) and publishes the release as `Peel.exe`, which is the file the download link above points to. The same file is there a second time as `LoL-Matchup-Checker.exe`: versions from before the new name look for that when they update, so don't delete it.
- **VirusTotal scan (optional):** get a free API key at [virustotal.com](https://www.virustotal.com) (sign up, then your profile → *API key*) and add it on GitHub under **Settings → Secrets and variables → Actions → New repository secret** with the name `VT_API_KEY`. Every release then gets scanned, and the result with a link goes into the release notes. Without the secret, this step is skipped.

The icon is drawn by `packaging/make_icon.py`, and Zest by `packaging/make_zest.py` and `packaging/make_zest_home.py`. `"Peel.exe" --selftest` writes `selftest.txt` listing what was bundled.
</details>

<details>
<summary><b>How it works</b></summary>

1. u.gg's website loads its numbers from JSON files on `stats2.u.gg`. There's one **matchups file per champion** per patch (about 3 MB), holding that champion's games against every opponent, for every region, rank and role. The app reads the world part for your rank.
2. A matchup sheet downloads one file per champion you play; a counter list downloads the enemy's file. Opponents below the pick-rate cutoff are left out, and *Auto* picks the role the champion plays most.
3. Champion names come from Riot's Data Dragon. The files aren't documented: the format was decoded by checking it against numbers shown on u.gg's pages, and `tests/test_ugg_data.py` keeps that check.
</details>

<details>
<summary><b>Project layout and tests</b></summary>

```
lol_matchup_checker/
├── gui.py        desktop app
├── live_gui.py   live champ select screen (live.py: the draft and u.gg data, lcu.py: the League client)
├── zest_gui.py   Zest, the mascot (zest_home.py: on the front page)
├── window.py     remembers the window's monitor, position and size
├── single.py     only one copy of the app at a time
├── updater.py    finds and installs new releases (update_gui.py: the pop-up)
├── cli.py        `gen` / `alias` commands (matchup sheet)
├── counters.py   counter finder
├── ugg_data.py   u.gg's data files
├── builds.py     what to build: ProBuilds, u.gg's builds, fitting items to both teams (build_gui.py: the screen,
│                 tips.py: the advice)
├── runes.py      rune pages and single players' setups from MID.GG (rune_gui.py: the screen, rune_page.py: into the
│                 League client, pages.py: reading web pages)
├── deeplol.py    pros and streamers and their latest matches (people_gui.py: the window to pick one)
├── ingame.py     who has which items in the running game
├── player.py     your rank, your results and the team hints
├── tray.py       tray icon, start with Windows
├── excel.py      Excel export
├── models.py     ratings, champion names
├── data.py       lanes, aliases, URLs, patches
└── assets/       app icon, Zest's pictures
packaging/        .exe build (PyInstaller spec, entry script, icon, Zest)
docs/             the recordings on this page
tests/            offline tests, no internet needed
```

Run the tests with `pip install pytest` and then `pytest`.
</details>

---

<p align="center">
  Made by <a href="https://github.com/MrVaxiZ">MrVaxiZ</a> · MIT License · GLHF on the Rift!<br>
  <sub>Not affiliated with Riot Games or u.gg. Champion icons © Riot Games.</sub>
</p>

<p align="center">
  <sub>☕ If you enjoy the app and would like to support me, <a href="https://buymeacoffee.com/vaxiz"><b>buy me a coffee</b></a>! 💛✨</sub>
</p>
