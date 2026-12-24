# Where the game files come from

`game/` and `client/` are not our work and not in this folder. Both come from the releases of the Exvius Offline project:
<https://github.com/Elvlin/exvius-offline/releases>. No Android device was involved. We fetched them on 23 December 2026:
app version 0.2.13, content 57.

| Folder | What it is | How we got it |
|---|---|---|
| `game/` (17.4 GB, 15,969 files) | art, sound, story, unit and item data | 49 zip files (25.8 GB) from the releases, unpacked on top of each other |
| `client/libgame.so` (63 MB) | the game's own program, made for Android | taken out of the Android app, `exvius-offline-v0.2.13.apk` (42 MB), where it is `lib/arm64-v8a/libgame.so` |

## How it went

1. The project's repo has a list, `data/latest.json`: every zip file with its address, size and checksum (SHA-256),
   and the same for the app.
2. `get_data.py` read that list, downloaded the zip files to `packs/`, and compared each with its checksum.
3. It unpacked them into `game/`. Later zip files replace files from earlier ones, so the order matters; it uses only the newest copy
   of each file. That is why 25.8 GB of downloads become 17.4 GB.
4. The app was downloaded separately and `libgame.so` copied out of it. `get_data.py` here now does this step too.

`mac/loader.c` loads `libgame.so` directly, and changes it only in memory. The first start copies `game/` into each save.

## Getting them again

Either copy the folders from an older setup (from this folder; takes almost no space on the same disk):

    mkdir -p client
    cp -cR ../game .
    cp -c ../client/libgame.so client/

or download everything again. This needs about 45 GB free, and continues where it stopped if you repeat it:

    python3 get_data.py mac/installed.json

`mac/installed.json` is the list from step 1 for exactly the version `mac/` is made for. Do not use a newer list here: a newer
`libgame.so` needs other addresses. Set up this version first, then use **Check for updates** on the Players & updates page.

`packs/` and the app file are only needed for unpacking and can be deleted afterwards (about 24 GB). Keep them if you want a
copy in case the project's downloads disappear.

To check that `libgame.so` is the right one, `shasum -a 256 client/libgame.so` must give
`19905540be06d1987fa2f1697dc0a95d92f5ef50548393ec4b59e1811cc70d75` (version 0.2.13; an update changes it).
