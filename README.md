<p align="center">
  <img src="lol_matchup_checker/assets/icon.png" width="120" alt="LoL Matchup Checker icon">
</p>

<h1 align="center">LoL Matchup Checker</h1>

<p align="center">
  <b>Find who counters your enemy, or see how your champions do against every laner.</b><br>
  Live win rates from <a href="https://u.gg">u.gg</a>, colour-coded and saved to Excel.
</p>

<p align="center">
  <a href="https://github.com/MrVaxiZ/Lol-Matchup-Checker_v2/releases/latest/download/LoL-Matchup-Checker.exe"><b>⬇ Download for Windows</b></a>
  &nbsp;·&nbsp; <a href="#-how-to-use">How to use</a>
  &nbsp;·&nbsp; <a href="#-ratings">Ratings</a>
  &nbsp;·&nbsp; <a href="#-faq">FAQ</a>
</p>

---

## ⚡ Get started

**You only need one file.**

1. Download **[LoL-Matchup-Checker.exe](https://github.com/MrVaxiZ/Lol-Matchup-Checker_v2/releases/latest/download/LoL-Matchup-Checker.exe)**.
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
| **4. Press START** | Watch the progress, the time left and the log. **Stop** cancels the run. |
| **5. Read the results** | Click a grade like **S** to highlight only those; click it again to show all. **Open Excel** opens the saved file. |

### ◉ Live champ select

Open **Live champ select** and leave the app running next to League. It connects to the League client by
itself, sees the role you queued for or were given, and shows **your best pick from your pool** the moment
your lane opponent locks in. You don't need to type anything.

- **Your pool:** add the champions you play for each role once. The app keeps them.
- **Who's your lane opponent?** The enemy team's roles aren't shown in champ select, so the app works them
  out from what each champion is usually played as, and no two enemies can share a lane. For example,
  Darius is usually top, but if Aatrox already locked in, Darius is probably the jungler. It shows how sure it is.
  If you know better (say Aatrox is the one jungling), **click Aatrox** in the enemy team: everything switches to
  that matchup. Click him again to go back to the automatic guess.
- **Ban suggestion:** while you still have to ban, it suggests the champions your pool does worst against,
  counting how often each one is picked (a counter nobody plays isn't worth a ban). The first time, it asks
  whether to keep showing it. You can turn it on or off later under **⚙ Options**.
- **Banned or taken** champions in your pool are greyed out. Your current pick is highlighted.
- **Best counters** lists anyone who beats your opponent; ★ marks the champions in your pool.
- **Fast:** while you're in the lobby or in queue, it already loads u.gg's data for your role and pool, and
  keeps a copy on disk. When your opponent locks in, it only looks the answer up in memory. The screen
  shows how long that took (about 15–20 ms).
- **⚙ Options:** bring the window to the front when your opponent locks in, keep it always on top, show ban
  suggestions, or **open this screen when the app starts** (also a checkbox on the home screen). When champ
  select starts, the app switches to this screen by itself.
- Not sure what a number means? Hover the small **?** next to it.
- It only **reads** champ select through the client's own local connection. It never clicks or types anything
  in League.

- **Remember my picks** keeps your champions and settings for next time.
- The window opens where you left it: same monitor, position and size, maximized or not. If that monitor isn't
  connected, it opens on your main one.
- Only one copy runs at a time: opening the app again brings the open window to the front.
- **Updates:** when a new version is out, the app asks whether to update. **Update now** downloads it, checks it
  against GitHub's checksum, replaces the .exe and restarts, keeping your champions and settings. **Skip this
  version** stays quiet until the next one. It never asks during champ select.
- A full run takes seconds, and every run gets u.gg's latest numbers.
- Excel files go to **Documents\LoL Matchup Checker**.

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
<summary><b>It says "Falling back to loading u.gg's pages in a browser"</b></summary>

The app normally reads u.gg's data files directly. If that fails (no internet, or u.gg changed something), it switches to the old, slower method: it loads u.gg's pages in a browser, which it downloads once (about 190 MB with its driver). That can get stuck at u.gg's Cloudflare check. If it does, tick **Show browser** (or **Use my Chrome**) and/or lower **Tabs** to 2, then try again.
</details>

<details>
<summary><b>How do I get fresh numbers?</b></summary>

Every run downloads u.gg's latest data, so the numbers are always current. (In the slower browser mode, results are reused for 24 hours; untick **Use saved results** to load everything again.)
</details>

<details>
<summary><b>Where does the app keep its files?</b></summary>

| What | Where |
|---|---|
| Excel files | `Documents\LoL Matchup Checker` |
| Settings, saved results, champion icons, live data | `%LOCALAPPDATA%\lol-matchup-checker` |
| Browser (only if the fallback is ever used) | `%LOCALAPPDATA%\ms-playwright`, and its driver next to the settings |

To remove everything, delete the .exe and those folders.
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
(most of all the first time). Newer versions are much lighter: if yours is over 50 MB, download the latest one.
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
git clone https://github.com/MrVaxiZ/Lol-Matchup-Checker_v2
cd Lol-Matchup-Checker_v2
pip install -r requirements.txt
scrapling install          # optional: browser for the fallback mode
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
| `--min-pick-rate` | Only check opponents picked in at least this % of games | `0.5` |
| `--workers` | *Browser method:* pages loaded in parallel; lower it if you get blocked | `4` |
| `--scrape` | Use the old browser method instead of u.gg's data files | off |
| `--no-cache` / `--cache-hours` | *Browser method:* ignore saved results / how long they stay fresh | `24` h |
| `--show-browser` / `--real-chrome` | *Browser method:* help against Cloudflare | off |
| `--out` | Excel file path | `Matchups.xlsx` / `Counters.xlsx` |
| `--top` / `--min-matches` | *Counters:* how many to print / low-sample cutoff | `10` / `100` |
| `--retries` / `--timeout` / `--debug` | Attempts per page / seconds per page / save failing pages to `./debug` | `3` / `60` / off |
</details>

<details>
<summary><b>Build the .exe</b></summary>

- **On your PC:** double-click **`build_exe.cmd`**. It produces `dist\LoL Matchup Checker.exe` and runs a self-test.
- **Publish a release:** commit your changes, then double-click **`release.cmd`** and type the new version (e.g. `2.1.0`). It updates the version number, commits, tags and pushes. GitHub Actions (`.github/workflows/build-exe.yml`) then builds the exe on Windows, writes the release notes (download section, your commit messages since the last version, a checksum) and publishes the release as `LoL-Matchup-Checker.exe`, which is the file the download link above points to.
- **VirusTotal scan (optional):** get a free API key at [virustotal.com](https://www.virustotal.com) (sign up, then your profile → *API key*) and add it on GitHub under **Settings → Secrets and variables → Actions → New repository secret** with the name `VT_API_KEY`. Every release then gets scanned, and the result with a link goes into the release notes. Without the secret, this step is skipped.

The icon is drawn by `packaging/make_icon.py`. `"LoL Matchup Checker.exe" --selftest` writes `selftest.txt` listing what was bundled.
</details>

<details>
<summary><b>How it works</b></summary>

1. u.gg's website loads its numbers from JSON files on `stats2.u.gg`. There's one **matchups file per champion** per patch (about 3 MB), holding that champion's games against every opponent, for every region, rank and role. The app reads the world / Emerald+ part.
2. A matchup sheet downloads one file per champion you play; a counter list downloads the enemy's file. Opponents below the pick-rate cutoff are left out, and *Auto* picks the role the champion plays most.
3. Champion names come from Riot's Data Dragon. The files aren't documented: the format was decoded by checking it against numbers shown on u.gg's pages, and `tests/test_ugg_data.py` keeps that check.
4. **Fallback:** if the files can't be read, the app opens u.gg's pages with [Scrapling](https://github.com/D4Vinci/Scrapling)'s stealth browser instead (one page per matchup, slower). Results from that mode are saved per patch and reused for 24 hours.
</details>

<details>
<summary><b>Project layout and tests</b></summary>

```
lol_matchup_checker/
├── gui.py        desktop app
├── live_gui.py   live champ select screen (live.py: the draft and u.gg data, lcu.py: the League client)
├── window.py     remembers the window's monitor, position and size
├── single.py     only one copy of the app at a time
├── updater.py    finds and installs new releases (update_gui.py: the pop-up)
├── cli.py        `gen` / `alias` commands (matchup sheet)
├── counters.py   counter finder
├── ugg_data.py   u.gg data files (fast mode)
├── scraper.py    u.gg page scraping (fallback): Scrapling, retries, Cloudflare
├── parsing.py    reading u.gg pages
├── cache.py      saved results
├── browser.py    browser download for the fallback
├── excel.py      Excel export
├── models.py     ratings, champion names
├── data.py       lanes, aliases, URLs, patches
└── assets/       app icon
packaging/        .exe build (PyInstaller spec, entry script, icon)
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
