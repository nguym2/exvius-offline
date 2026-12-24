#!/bin/sh
# Copies the game and all saves to another Mac:  move.sh NAME@ADDRESS   (Remote Login must be on there)
# It ends up in ~/Exvius, because macOS keeps remote logins out of Documents. Run it again to continue after an interruption,
# or later to update the program: saves that have arrived are never overwritten.
fail() { echo "$1" >&2; exit 1; }
cd "$(dirname "$0")/.." || exit 1
to=$1; case $to in ''|-*|*[!A-Za-z0-9@._-]*) fail "Use: move.sh NAME@ADDRESS, for example move.sh anna@mac-mini.local";; esac
if pgrep -qx loader || pgrep -qf '[p]lay\.py|[f]riends\.py'; then fail "Close the game, the browser host and the friend editor first, so that nothing changes during the copy."; fi
[ -e mac/data/.ready ] || fail "There is no save here to copy."
RSYNC_RSH="ssh -o ControlMaster=auto -o ControlPath=/tmp/exvius-%C -o ControlPersist=120" # asks for the password once
export RSYNC_RSH
on() { $RSYNC_RSH "$to" "$1"; }
lost="The copy was interrupted. Run the same command again to continue."

on 'mkdir -p Exvius/mac Exvius/client' || fail "Cannot reach $to. Is Remote Login on there, and are the name and address right?"
new=1; on '[ -e Exvius/mac/.saves-arrived ]' && new=
# once the saves are there, that Mac gets its own updates of the game (see update.py): then only the program is sent, and built there
own=; if [ $new ]; then
    echo "Copying the game (about 17 GB the first time)..."
    rsync -a client/libgame.so "$to:Exvius/client/" && rsync -a game "$to:Exvius/" || fail "$lost"
else own="--exclude /assets --exclude /installed.json --exclude /loader --exclude /registers.h --exclude /places.h"; fi
rsync -a --exclude '__pycache__' dashboard "$to:Exvius/" || fail "$lost"
rsync -a $own --exclude /data --exclude /players --exclude /everyone-friends.json --exclude '*.log' --exclude '__pycache__' --exclude .players.lock mac/ "$to:Exvius/mac/" || fail "$lost"
[ $new ] || { on 'rm -f Exvius/mac/loader' || fail "$lost"; echo "Updated the program. The saves on $to were left as they are."; exit; }

on '[ ! -e Exvius/mac/data/.ready ]' || fail "$to already has a save of its own in ~/Exvius/mac/data. Move that folder away first if you want the one from here."
echo "Copying the saves..."
[ ! -e mac/everyone-friends.json ] || rsync -a mac/everyone-friends.json "$to:Exvius/mac/" || fail "$lost"
for d in mac/data mac/players/*/data; do
    [ -e "$d/.ready" ] || continue
    # the game's files are cloned from the copy over there, so that a save takes almost no space; after that only what differs is sent
    on "cd Exvius && { [ -e '$d/.cloned' ] || { mkdir -p '$d/exvius/data' && cp -cR game/native/. '$d/' && cp -cR game/static '$d/exvius/data/' && touch '$d/.cloned'; }; }" || fail "$lost"
done
for d in data players; do
    [ ! -d mac/$d ] || rsync -a --exclude .ready --exclude .lock --exclude last-run.log mac/$d "$to:Exvius/mac/" || fail "$lost"
done
for d in mac/data mac/players/*/data; do
    [ ! -e "$d/.ready" ] || on "touch 'Exvius/$d/.ready'" || fail "$lost"
done
on 'touch Exvius/mac/.saves-arrived' || fail "$lost"
echo "Done. On the other Mac, open Terminal and run: ~/Exvius/mac/run.sh web"
echo "From now on play only there: the saves here no longer follow."
