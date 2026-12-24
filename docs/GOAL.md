# Goal

**The full game runs on this Mac, client and server, with no Android device and no Android emulator.**

Done means: one command (`mac/run.sh`) starts everything and opens a Mac window, and in that window you can
reach the home screen, play a mission from start to finish with sound, summon, quit, reopen,
and find your progress saved.

## How

The original client (`client/libgame.so`) is arm64 machine code, and so is this Mac. A small Mac
program (`mac/loader.c`) loads it directly and supplies what Android would have supplied.
The server is the copy built into the client, called directly inside the same process. The Python server is not used.

A browser version is a separate, later project. This one keeps the original client.

## Milestones

Each one is finished only when its check passes.

- [x] **1. Original code runs on macOS.** Check: `./loader ../client/libgame.so` runs all 3,464 startup functions and two game functions return the right answers. Passed 23 Dec 2026.
- [x] **2. Client starts up.** Stand in for the Java side (JNI) and Android's file access. Check: the game's own start function returns without a missing call. Passed 24 Dec 2026, 8 of 8 runs from clean and reused folders. Sound output and graphics calls were connected early because startup needs them.
- [x] **3. First picture.** A Mac window with the graphics calls (OpenGL ES) connected. Check: the title screen is recognisable in a screenshot. Passed 24 Dec 2026, 3 of 3 runs from fresh folders, each past 1,800 frames.
- [x] **4. Client talks to the server.** Send the client's requests to its built-in server. Check: login finishes and the home screen shows. Passed 24 Dec 2026.
- [x] **5. Playable.** Mouse as touch, text input, files and saves. Check: finish a mission, summon, quit, reopen, progress is still there. Passed 24 Dec 2026: two missions including a boss, one ticket summon, a rename and a search, all kept after reopening.
- [x] **6. Sound and video.** Check: battle music, effects and one movie play. Passed 24 Dec 2026 by measuring the recorded sound (nobody has listened yet) and by pictures of the opening and a limit burst movie. This check first said "summon movie", but the game has none: summons are drawn live.
- [x] **7. One command.** Check: a fresh terminal can start everything with a single command. Passed 24 Dec 2026, from an empty setup and 3 of 3 times in this folder.

## Known gaps

1. **Not everything has been opened.** Untested: espers, crafting, arena, later story, finishing an exploration, 10+1 summons, sessions longer than about 15 minutes. Memory use is about 2.4 GB in repeated battles and rises a little with each new character seen. A missing piece stops the game with its name in `mac/last-run.log`; the save is written as you play.
2. **Not available:** several saves, the app's save export and import, online raid ranking, bug reports, web links.
3. **Old graphics system.** The game draws through macOS's built-in OpenGL, which Apple no longer updates. A future macOS could remove it.
4. **Cosmetic, from the original app:** after a rank up, the results screen counts the 100 Lapis bonus twice. The saved amount is right.

## Rules

- `client/libgame.so`, the original project and `game/` stay unmodified. The loader changes the client only in memory.
- An Android call that is not supplied yet must stop with its name, never be silently ignored, unless a comment in `loader.c` says why.
