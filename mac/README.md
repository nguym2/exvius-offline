# Exvius on a Mac, played in the browser

This is a fork of [Exvius Offline](https://github.com/Elvlin/exvius-offline); `mac/`, `dashboard/` and the notes in `docs/` are what it adds.
All commands here are typed in the top folder, the one above `mac/`.

| folder | what it is |
|---|---|
| `mac/` | the runner: loads the original game on macOS, streams it to browsers, handles sign-in, saves and updates |
| `dashboard/` | the web pages for friends, mail (lapis, tickets and materials), players and updates |
| `source/`, `data/`, `release/`, `update/` | the original Exvius Offline project, unmodified. Nothing here runs it. This folder leaves them on GitHub to save space; `git sparse-checkout disable` gets them |
| `docs/` | the goal and its milestones, and how the original project works |
| `game/`, `client/` | the game itself (17 GB). Not ours, so git leaves it out: see below |

The dashboard runs through `mac/`, so the two belong side by side.

**The game.** `python3 get_data.py mac/installed.json` downloads it from the Exvius Offline project's releases, checks it and
writes `game/` and `client/`. If you already have those two folders, put them here instead.
Where these files come from and how we first got them: [docs/GAME_FILES.md](../docs/GAME_FILES.md).

**Saves** are in `mac/data` and `mac/players`, and `mac/everyone-friends.json` has the shared friends. `.gitignore` keeps them,
the game and everything that is built or downloaded out of git. `extract_cpk.py` unpacks the game's art archives.

## Start

Start the game:

    mac/run.sh

The first start unpacks the client's images and clones the game files into `data/`, which takes well under a minute and almost
no disk space; `../game/` itself changes only when you install an update. Close the window or press Cmd-Q to quit. The game saves as you play.

The server is built into the client (`com.exvius.local.NativeRules`), so nothing else has to run and nothing goes over the
network. **Never point the Python server at the same save:** each would overwrite the other's progress.

Your save is `data/exvius/state` and your settings are `data/prefs`. To back up, quit and copy both.

## Play in a browser

    mac/run.sh web

shows an address and its QR code. Open it on a phone or computer on the same Wi-Fi and sign in. The game runs on this Mac
without a window and without sound here; picture, sound, typing and the game's own pages are in the browser. Control-C stops everything.

- **Players:** the first start asks you for a username and PIN for the save in `data/`, the one the window also uses, so only one
  of the two can be open. That player is the owner. Others choose **Create an account** on the sign-in page (up to 10
  players); their saves are in `players/NAME/data`.
- **PIN:** 4 to 8 digits. After 5 wrong ones there is a wait that doubles each time. `run.sh web pin NAME` sets a new PIN and
  signs that player out everywhere. A browser stays signed in until **Sign out**.
- **Starting and stopping:** **Play** starts that player's game. It pauses as soon as nobody is connected and closes
  after 10 minutes. That is like closing the window: a battle in progress continues only as far as the game itself allows.
- **Starting by itself:** `mac/run.sh autostart`, once; it also does the first setup. macOS then keeps the address, also after a restart
  (someone must be signed in to the Mac), and starts this when a page is opened. Two minutes after the last game has closed it ends too, so nothing runs while
  nobody plays; after a wrong PIN that takes an hour. `mac/run.sh autostart off` turns it off. Messages are in `mac/autostart.log`.
- **Full screen on an iPhone:** in Safari or Chrome, tap Share, then **Add to Home Screen**, and play from that icon; it asks you to sign in once. In the
  browser the bars stay: it only hides them on pages that scroll.
- **Chaining on a phone:** tap units with several fingers at once. The game itself follows one finger, so the taps reach it one after another, a frame or two apart (`node mac/check-touch.mjs` tests this). While one finger swipes or holds, the others do nothing.
- **Battle speed** starts at 3x each time the game starts; the button in battle still changes it.
- **Walking with a keyboard:** arrow keys or WASD. With a mouse, hold and drag as with a finger; short drags turn faster.
- **Sound** starts at the first tap. An iPhone in silent mode stays silent.
- Everything goes through port 8940. `/user/NAME` opens that player's game directly, after signing in as them; the games themselves
  listen only inside the Mac.
- One device at a time per player; the last one to press Play takes over.
- The Mac stays awake while someone plays, but not with its lid closed. It must be awake for the page to open.
- Nothing is encrypted unless you put HTTPS in front (below), so use this only on a network you trust. Do not open it to the internet.

### HTTPS

Put any reverse proxy that keeps the Host header in front of port 8940.

## Players and updates

The owner's sign-in page has **Players & updates** (`/admin`). It shows who plays, how much memory each game takes and when each
save last changed. From there you can stop a game, set a new PIN, and add or delete a player. A deleted player's folder moves to
`../backups`; to bring one back, move it to `players/NAME` and make an empty file `data/.ready` in it.

**Check for updates** asks the Exvius Offline project for its newest version. **Download and test** gets what is new, checks it,
and starts it on a copy of your save; the running games are not touched. **Install** then backs up all saves to `../backups`,
closes the games and switches, which takes a few seconds. If it is cut off, `run.sh web` finishes it at the next start.

- New content (units, events, banners) needs nothing changed here.
- A new game file has its code in other places. `fix_registers.py` and `places.py` find them again and the loader is rebuilt.
  A place that cannot be found only switches off what needs it (top-ups, or changing friends while the game runs); the page says so.
- The replaced version stays in `../updates/previous` until the next update. Each backup has the saves as they were before:
  `state` belongs in `data/exvius/`, everything else in `data/`. There is no button to go back.

## Friends, lapis and items

    dashboard/friends.py

opens a page in your browser with two parts, for the owner. Signed-in players get the same page from the browser version, under
**Friends, lapis & items**. It can stay open while you play.

**Friends** looks like the game's unit screen: click a slot to change the unit, gear, abilities, vision card or esper.
You do not need to own anything. Press Save and the companion screen in the game shows it right away, also
while it is open. A companion you have already picked stays as it was: go back and pick it again.

Each unit is listed once. Two switches above its picture, **NV+** and **Brave Shift**, change its form, so Slayer of God Fei
becomes Weltall-2. Each form has its own gear and abilities, as in the game; level, vision card and esper are shared. When
only one form has gear, the page warns you after **Auto build** and before saving: **Copy** (without what the other form cannot
wear), **Auto build**, **Customize**, or **Skip** to leave it empty. The friend starts a battle in the normal form
and can Brave Shift there. Neo Vision friends you save are fully EX awakened, which shifting needs. In the unit list, **NV+** (on)
picks which version you get and **Include JP** (off) adds units and cards that were only released in Japan, and NV+ for the 35 units that got it only there.
**Newest** and **Oldest** follow the Global release order, and **Include JP** the regions, of the Exvius Wiki's unit lists (`unit_list.json`).

The screen shows the stats, resistances and killers of the chosen form, before battle. They count the unit, EX awakening,
gear, abilities and vision card, added up like the client does (`BattleUnit::getTotalAtk`, `getTotalElementResist` and their
neighbours), so they match the game. As in the game, a friend's esper adds nothing.

Under each weapon is a button for its Steel Castle abilities, up to three, shown by what they do (ATK/MAG +35%). The page offers
only what the enhancement events allowed on that type of weapon (ATK/MAG +35% on bows), though the game's own permanent castle is less strict. They count in the stats and in the game.

The game's built-in rules have no place for a second set of gear, an EX level or Steel Castle abilities. `friends.py` and `players.py` append them to the last gear and
ability slot in `friends.json`, where `friend_field` in `java.h` and the client pick them up.

The page follows the game's own equip rules, read from the client (`UnitEquipUtil`) and its data:

- two weapons need Dual Wield, from the unit itself at its level or from an item such as Genji Glove, and one single skill
  must cover both weapon types
- a two-handed weapon leaves no room for anything in the other hand, even with Dual Wield
- gear made for certain units, roles or games stays with them; abilities that allow another gear type count

A unit that breaks a rule cannot be saved.
Search for `Dual Wield`, `TDW`, `Doublehand`, `TDH` or `Two-handed` to find gear and abilities that do that. Not checked:
wearing more copies of an ability than the game allows.

There are two kinds of list: each player's own friends (`data/my-friends.json`) and **Everyone's friends**
(`everyone-friends.json`), which all players see and can change. Only the owner can open other players' lists. The game shows
your own friends first, then everyone's, on the **Favorite** tab; `players.py` writes that whole list to `data/friends.json`, so
do not edit that file. The presets that came with the game are no longer shown.

**Random friends:** each tab of the companion screen (Favorite, Event 1, Event 2, Nemesis 1, Nemesis 2) also has ten random friends,
different for each player. After every finished quest 50 others take their place, none a unit you have as a friend or just had;
giving up a quest keeps them. In the game they have no FRIEND label, and **Friend Requests** after the quest adds one to your own list. **Random friends in the game** on the Friends page turns them off
(they stay while you have no other friend). They come from `dashboard/random_friends.json` and are kept in `data/random-friends.json`.

**10 random friends** adds ten
Global Neo Vision units that are not in the list yet, each with strong gear for its role in both forms and Steel Castle abilities on its weapons. If something is wrong with
the list, the game keeps the last good one and `last-run.log` says why.

**Auto build** on a unit fills equipment, abilities, vision card and esper of the form on screen with the best build for a goal:
damage, a stat, its limit burst, or one of its own abilities. It counts as FFBE Equip Reborn does by default: top level, full
pots, EX awakening, the unit's own leader skill, an enemy with 100 in every stat. **Steel Castle** (on) also gives every weapon the three abilities that raise
the goal's stats most, each once per weapon. **Include JP** also allows what only the
Japanese version has; the choice counts for the whole page, and is off at first. The search runs in the browser, on half of its
processor cores. Most units take a second or two; **Stop** keeps the best build so far. Once one form has gear, the other
is built around the same vision card and esper. A few old units with a late Neo Vision
form are not known to it.

**Unit search** and **Encyclopedia** (equipment, abilities and vision cards) have the filters of FFBE Equip Reborn: rarity, role,
chain family and casts, game series and version, buffs, breaks, imperils, resistances, killers, stats, where items come from, or
any words. Results show the amounts you asked for. **Japan** under Game version shows Japan-only things even with Include JP off.

**Share** shows a QR code and a link that hold the whole build, with the gear of both forms. Scan it with a phone's camera on
the same Wi-Fi, or paste the link under **Import a build**. The same box takes the text that FFBE Equip Reborn makes (Share this build,
Text) and can turn it into a QR code; the abilities it lists for weapons come along. Share can also put a copy straight into any player's list.

Unit search and Encyclopedia show what you own, at any rank, and can show only that. **Obtain** mails you the item or unit. **Edit** on a weapon lists your copies:
each has its own Steel Castle abilities, up to three. They can only be saved while your game is closed; the page offers to close it. When a party needs every copy without abilities, one of its units wears the new one. The save
from before the last change is kept as `data/campaign-before-castle.json`.

**Lapis & items** sends lapis, gil, summon tickets, the materials for espers, abilities, EX and unit awakening, and pots, doors, cactuars, over-level units, trust moogles, any vision card, rare items such as Star Quartz and Omniprisms, crafting materials, keys and battle items, in any amount, to the in-game mail of the player you pick; every player can send to every other. Open the
mail from the home screen and claim it. Each ticket shows which banners take it. The page only leaves a file in that player's
`data/gifts`; the game itself adds the mail, so the save stays safe.

`dashboard/friends.py --check` tests the page's own rules.

Not available here: the app's save export and import, the online raid ranking, web links, bug reports.

- `run.sh` first-time setup, build, start; the last run's messages are in `last-run.log`
- `loader.c` loads the game and replaces Android's basic functions
- `java.h` answers the calls the game makes to its Java side
- `web.h` hands the game's web requests to the built-in server
- `friends.py`, `friends.html` the friend editor and top-up page
- `random_friends.json` the units, gear and names of the random friends, made ahead of time with
  [FFBE Equip Reborn](https://github.com/dCurre/ffbe-equip-reborn) (ISC License, Copyright 2017 Lyrgard, 2026 dCurre)
- `builder/` Auto build, Unit search and Encyclopedia: `engine.js`, `worker.js` and `data.zip` are made from FFBE Equip Reborn
  (with the filter pictures the game has no file for) by `src/make.mjs`, which says how (it needs Node; playing does not). `src/check.mjs` tests them
- `art.py` reads pictures straight from the game's archives for that page
- `play.py` the host for browsers: signing in, starting games
- `update.py`, `admin.html` updates from the Exvius Offline project, and the owner's page; `installed.json` is the version here
- `places.h` made by `places.py`: addresses of the few functions of the game that have no name
- `players.py` players, PINs, and the friend list each game gets
- `stream.m`, `stream.html` picture, sound, touches, typing and pages in the browser
- `window.m`, `text.m` the Mac window, mouse, typing, web pages and text drawing
- `android.h`, `sound.h` packaged files, Linux system calls, graphics, sound
- `registers.h` made by `fix_registers.py`: keeps register x18 safe, which macOS wipes

For finding problems, put these before the command:

- `LIST_MISSING=1` lists Android functions not supplied yet
- `JAVA_LOG=1` logs every Java call, `SOUND_LOG=1` how much sound was sent and how loud
- `SOUND_FILE=x.raw` records the sound (16-bit stereo, 44,100 Hz)
- `SHOTS=60` saves a picture to `shots/` every 60 frames
- `SCRIPT=file` plays the steps in a file, also while they are being added: `tap x y`, `drag x y x2 y2`, `type text`,
  `wait frames`, `shot name.png`, `close`; positions are in the game's own 640 x 1136 units
