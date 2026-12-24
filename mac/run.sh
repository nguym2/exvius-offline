#!/bin/sh
# Starts the game. "run.sh web" plays it in browsers instead, see play.py. The first run also sets it up, which takes a minute or two.
# "run.sh autostart" lets macOS start the browser version when someone opens its page, also after a restart. It ends by itself when
# everyone has left. "run.sh autostart off" turns that off.
cd "$(dirname "$0")" || exit 1
fail() { echo "$1" >&2; exit 1; }
for f in ../client/libgame.so ../game/native ../game/static/client/game-assets.apk; do [ -e "$f" ] || fail "Missing: $(cd .. && pwd)/${f#../}"; done
xcrun -f clang >/dev/null 2>&1 || fail "Apple's Command Line Tools are needed. Install them with: xcode-select --install"
if [ ! -e data/.ready ]; then # safe to repeat after an interruption: the copies hold no save or settings, so yours are kept; -c makes them take almost no space
    echo "First start: preparing the game files..."
    unzip -qn ../game/static/client/game-assets.apk 'assets/*' -d . || fail "Could not unpack the client's images and fonts."
    mkdir -p data/exvius/data && cp -cR ../game/native/. data/ && cp -cR ../game/static data/exvius/data/ || fail "Could not copy the game files."
    touch data/.ready
fi
if [ ! -x loader ] || [ -n "$(find . -maxdepth 1 \( -name '*.[chm]' -o -name build.sh \) -newer loader)" ]; then echo "Building..."; ./build.sh || fail "The build failed."; fi
if [ "$1" = autostart ]; then
    name=local.exvius.web; plist=~/Library/LaunchAgents/$name.plist
    if [ "$2" = off ]; then rm -f "$plist"; launchctl bootout "gui/$(id -u)/$name" 2>/dev/null; echo "Autostart is off, and the game is stopped."; exit; fi
    ./play.py setup || exit 1
    launchctl bootout "gui/$(id -u)/$name" 2>/dev/null
    for i in 1 2 3 4 5 6 7 8 9 10; do nc -z 127.0.0.1 "$(python3 -c 'import players; print(players.PORT)')" 2>/dev/null || break; [ $i = 10 ] && fail "The game is still running in another window. Close it there with Control-C first."; sleep 1; done
    mkdir -p ~/Library/LaunchAgents && rm -f "$plist"
    # Interactive: without it macOS slows the game down as background work
    plutil -create xml1 "$plist" && plutil -insert Label -string $name "$plist" && plutil -insert ProgramArguments -json '["/bin/sh"]' "$plist" &&
        plutil -insert ProgramArguments.1 -string "$(pwd)/run.sh" "$plist" && plutil -insert ProgramArguments.2 -string web "$plist" &&
        plutil -insert ProgramArguments.3 -string on-visit "$plist" &&
        plutil -insert Sockets -json "{\"web\": {\"SockFamily\": \"IPv4\", \"SockServiceName\": \"$(python3 -c 'import players; print(players.PORT)')\"}}" "$plist" &&
        plutil -insert ProcessType -string Interactive "$plist" &&
        plutil -insert StandardOutPath -string "$(pwd)/autostart.log" "$plist" && plutil -insert StandardErrorPath -string "$(pwd)/autostart.log" "$plist" &&
        launchctl bootstrap "gui/$(id -u)" "$plist" || fail "Could not turn autostart on."
    echo "From now on the game starts when someone opens its page. Messages: $(pwd)/autostart.log"; exit
fi
if [ "$1" = web ]; then shift; exec ./play.py "$@"; fi
./loader ../client/libgame.so > last-run.log 2>&1; code=$?
[ $code = 0 ] || { grep -a '^loader:' last-run.log | tail -3 >&2; fail "The game stopped unexpectedly (code $code). Details: $(pwd)/last-run.log"; }
