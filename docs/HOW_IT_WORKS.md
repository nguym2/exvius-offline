# How Exvius Offline v0.2.13 works

**Tested** = run on this Mac on 2026-12-23. **Read** = taken from the source or docs. **Guess** = not confirmed.

## The idea

The original game client runs almost unchanged. It still thinks it is talking to the online server, but its
requests are caught inside the app and answered by a Python copy of that server.

```
libgame.so (original client: screens, input, animation, battle engine)
   |  patched while running by Frida scripts      source/exvius/*.js
   |  sends an encrypted HTTP request
   v
LocalGameBridge / LocalGameConnection (Java)      source/memorial/android/.../com/exvius/local/
   |  file request  -> file from game data
   |  game request  -> Python, inside the same app
   v
android_game.py -> local_game.py -> capture_server.py
   |  decrypt, pick a base reply, run the pipeline, save, encrypt
   v
encrypted JSON reply -> the client draws it
```

## Who does what

| Job | Where | Source available? |
|---|---|---|
| Screens, input, animation, map walking | `libgame.so` | No |
| Battle: turns, damage, chains, enemy AI | `libgame.so` | No |
| Which enemies appear, their stats and skills | Python `battle_content.py` | Yes |
| Drops, mission results | Python `ffbe_battle.py` | Yes, not on `main` |
| Player, units, equipment, saves | Python `player_state.py`, `ffbe_player.py` | Yes |
| Summons, banners, rates | Python `ffbe_gacha.py`, `gacha_*.json` | Yes |
| Shops, arena, expeditions, other modes | Python `exvius_actions*.py` | Yes |
| Menu changes, raid and summon menus, fixes | Frida `source/exvius/*.js` | Yes |

## One request, step by step (read; tested in-process)

1. The client POSTs to `/lapisProd/app/php/gme/actionSymbol/<token>.php`.
   `source/server/endpoints.json` maps 222 request types to their token, ID and key.
2. The body is AES-128-CBC, then base64. The key is the request's 8-character key padded with zero bytes to
   16. The IV is always `dZMjkk8gFDzKHlsx`.
3. The server picks a base reply from `responses.json`, or builds a battle from `battle_content.py`.
4. `ffbe_pipeline.py` runs the reply through an ordered list of steps (drops, gacha, mail, shops, saving...).
5. The reply is encrypted with the same key.

Field names are scrambled 8-character codes. Examples: `G4L0YIB2` name, `9Tbns0eI` user ID, `7UR4J2SE` gil,
`3HriTp6B` unit ID, `qo3PECw6` mission ID, `xqartN26` monster ID. There is no single complete list: search a code in
`source/docs/` and in the comments of `source/server/*.py`, where most are explained.

## Game data (`game/`)

15,969 files, 17.4 GB. Later packs replace files from earlier ones.

| Folder | Contents | Browser-ready? |
|---|---|---|
| `static/mst_decoded` | Units, abilities, monsters, missions; one JSON object per line | Yes |
| `static/text_decoded` | Text | Yes |
| `static/cpk_extract` | Already unpacked map, banner and menu images | Yes |
| `native/common_lang/sd`, `native/en/sd` | `.cpk` art archives | After `extract_cpk.py` |
| `native/common_lang/sound` | `.acb` audio | Needs converting |
| `native/**/*.usm` | Video | Needs converting |
| `native/mst`, `native/localized_texts` | Encrypted originals of the tables and text | Use the decoded copies |

### Sprites

A unit has one sprite sheet plus small CSV files. For Rain (100000102), from `Ver8_unit1_common_tutorial.cpk`:

- `unit_anime_*.png`: the sheet of body parts and frames.
- `unit_cgg_*.csv`: one line per frame, listing which rectangles to draw and where.
- `unit_<action>_cgs_*.csv`: one animation, as `frame, x, y, duration`.

The column meanings are a guess from the values. The frame rate is unknown.

### Encryption

- **Art:** all 5,827 `.cpk` archives open. 48 contain scrambled files (over 2,100 in total). `extract_cpk.py`
  unscrambles them, using the same method as `source/exvius/decode_gl9_member.py`. No secret key is needed.
  **Tested:** every flagged scrambled file, and full unpacking of 4,598 archives.
- **Still unreadable (4 files):** `item_880000179.png`, `item_882000121.png`, `item_882000145.png` in
  `Ver26_item2_common.cpk`, and `world_map4_2_2.jpg` in `Ver39_world1_common.cpk`.
- **Audio:** 754 `.acb` files, each holding CRI HCA audio. 482 are unscrambled and ffmpeg decodes them once the HCA
  part is cut out. 272 use CRI's fixed "type 1" byte table: ffmpeg gives noise unless that is undone first.
  **Tested** on two tracks. No key needed.
- **Video:** ffmpeg reads the `.usm` files directly (MPEG-1 video, ADX audio). **Tested** on 4 of 26 loose files.
- **Tables:** use the decoded copies. `F_TEXT_SHOP` and `F_TEXT_EXCHANGE_SHOP_ITEM` contain some `key^text^text`
  lines among the JSON, so a strict JSON reader fails on them.
- Some images have the wrong extension (a `.jpg` that is really a PNG). Go by the contents, not the name.

## Server versions

| Version | State |
|---|---|
| `main` | Newest rules and data. Missing `capture_server.py`, `ffbe_battle.py`, `ffbe_pipeline.py`, `local_game.py` |
| `test/launch-repair` (5 Nov 2026) | Complete. **Tested:** starts, and answered startup, settings, user, home, summon list, shop, world and one battle request |
| `main` + those 4 files | **Tested:** starts and answers the same non-battle requests. The battle request fails until `EVENT_CURRENCY` is put back; `DROP_TABLE` is also missing. Both are in the old `ffbe_config.py` |

Not tested: performing a summon, finishing a battle, reloading a save, or anything with the real client.

## Where to make changes

| To change | Edit |
|---|---|
| Summon pools and rates | `ffbe_gacha.py`, `gacha_*.json` |
| Lapis from replays | `complete_attempt` in `exvius_repeat.py` |
| Enemies and stats | `battle_content.py`, `content/battle/*.tsv` |
| Shops | `exvius_actions_shops.py`, `content/permanent_shops.json` |
| Screens or combat rules | Not editable as source. This is what a web client has to replace |
