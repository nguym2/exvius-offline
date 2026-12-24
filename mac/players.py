"""Who plays here: names, PINs and saves, and the friend lists the game gets. Used by play.py and friends.py."""
import contextlib, fcntl, hashlib, hmac, json, os, re, secrets, shutil, socket, subprocess, unicodedata
from pathlib import Path

HERE = Path(__file__).resolve().parent
PORT = int(os.environ.get('PORT', 8940))
MOST = 10  # players; anyone on the network can make a new one
MINE, EVERYONE = 910000001, 920000001  # where the friend ids of each list start; the presets have 900000103 and up


@contextlib.contextmanager
def locked():
    """One change at a time, also between the two programs."""
    with open(HERE / '.players.lock', 'w') as f:
        fcntl.flock(f, fcntl.LOCK_EX)
        yield


def write(path, text):
    new = f'{path}.new'
    with os.fdopen(os.open(new, os.O_CREAT | os.O_TRUNC | os.O_WRONLY, 0o600), 'w', encoding='utf-8') as f:
        f.write(text)
    os.replace(new, path)  # nobody ever sees a half-written file


def read(path, default):
    try:
        with open(path, encoding='utf-8') as f:
            return json.load(f)
    except FileNotFoundError:
        return default


def owner():  # plays the save in data/, the same one as the window, and may edit everyone's friends
    return read(HERE / 'data/player.json', {}).get('name', 'Me')


def players():  # name -> folder that holds "data"
    more = sorted(p for p in (HERE / 'players').glob('*') if (p / 'data/.ready').exists())
    return {owner(): HERE, **{p.name: p for p in more}}


def key(folder):  # what a browser gets for the right PIN, and shows from then on
    f = folder / 'data/web-key'
    if not f.exists() or not re.fullmatch('[a-z0-9]{10,}', f.read_text().strip()):
        write(f, ''.join(secrets.choice('abcdefghjkmnpqrstuvwxyz23456789') for _ in range(20)))
    return f.read_text().strip()


def by_key(given):  # -> name or None
    return next((n for n, folder in players().items() if hmac.compare_digest(given.encode(), key(folder).encode())), None)


def named(name):  # the name as it was first written, or None
    wanted = unicodedata.normalize('NFC', str(name)).strip().casefold()
    return next((n for n in players() if unicodedata.normalize('NFC', n).casefold() == wanted), None)


def scramble(pin, salt):
    return hashlib.pbkdf2_hmac('sha256', pin.encode(), bytes.fromhex(salt), 300000).hex()


def set_pin(folder, pin, name=None):
    if not re.fullmatch('[0-9]{4,8}', pin):
        raise ValueError('A PIN is 4 to 8 digits.')
    f, salt = folder / 'data/player.json', secrets.token_hex(16)
    write(f, json.dumps({**read(f, {}), **({'name': name} if name else {}), 'salt': salt, 'pin': scramble(pin, salt)}))
    (folder / 'data/web-key').unlink(missing_ok=True)  # signs out every browser


def pin_fits(folder, pin):  # None: no PIN has been chosen yet
    kept = read(folder / 'data/player.json', {})
    return hmac.compare_digest(scramble(str(pin), kept['salt']), kept['pin']) if 'pin' in kept else None


def new_name(name):
    name = unicodedata.normalize('NFC', str(name)).strip()
    if not re.fullmatch(r'\w[\w -]{0,19}', name):
        raise ValueError('A username has up to 20 letters, digits, spaces or dashes.')
    if named(name):
        raise ValueError('That username is taken.')
    return name


def versions(data, game):
    """Tells a save which version of each table it has; the game loads those. The official app sets them the same way."""
    (data / 'prefs').mkdir(exist_ok=True)
    for name, value in read(game / 'metadata/registry.json', None).items():
        if not re.fullmatch(r'keyF_\w+', name):
            raise ValueError('The table of versions has an unexpected entry.')
        write(data / 'prefs' / name, str(value))


def add(name, pin):
    with locked():
        name = new_name(name)
        if len(players()) >= MOST:
            raise ValueError(f'There are already {MOST} players.')
        if not re.fullmatch('[0-9]{4,8}', pin):
            raise ValueError('A PIN is 4 to 8 digits.')
        folder = HERE / 'players' / name
        shutil.rmtree(folder, ignore_errors=True)  # only ever a copy that was cut off: finished ones are in players()
        (folder / 'data/exvius/data').mkdir(parents=True)
        (folder / 'assets').symlink_to('../../assets')
        # -c shares the files with the originals until they change, so another player takes almost no space
        for a, b in (('game/native/.', 'data/'), ('game/static', 'data/exvius/data/')):
            subprocess.run(['cp', '-cR', f'{HERE.parent}/{a}', f'{folder}/{b}'], check=True)
        if not (folder / 'data/mst').is_dir():
            raise OSError('the game files were not copied as expected')
        versions(folder / 'data', HERE.parent / 'game')
        set_pin(folder, pin)
        publish(folder)
        (folder / 'data/.ready').touch()
    return name


def in_use(folder):  # the game holds this lock while it runs, in a window or not
    with open(folder / 'data/.lock', 'a') as f:
        try:
            fcntl.flock(f, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError:
            return True
    return False


def everyone_file():
    return HERE / 'everyone-friends.json'


def own_file(folder):
    f = folder / 'data/my-friends.json'
    if not f.exists():  # before there were several players, the player's own friends were in the game's file itself, sometimes with the presets
        supplied = {x['friend_id'] for x in presets()}
        old = [x for x in read(folder / 'data/friends.json', {'friends': []})['friends'] if x['friend_id'] not in supplied]
        write(f, json.dumps({'friends': old}, ensure_ascii=False, indent=1))
    return f


def presets():
    return read(HERE / 'assets/rules/friends.json', None)['friends']


def publish(folder):
    """Makes the list the game reads: the player's own friends, everyone's, and the presets. A running game picks it up."""
    found, seen = [], set()
    for f in read(own_file(folder), None)['friends'] + read(everyone_file(), {'friends': []})['friends'] + presets():
        if f['friend_id'] not in seen:
            seen.add(f['friend_id']); found.append(f)
    text, f = json.dumps({'friends': found}, ensure_ascii=False, indent=1), folder / 'data/friends.json'
    if not f.exists() or f.read_text(encoding='utf-8') != text:
        write(f, text)


def addresses():  # the .local name stays the same when the router hands out new numbers, but some Android phones do not know it
    found = [subprocess.run(['ipconfig', 'getifaddr', f'en{i}'], capture_output=True, text=True).stdout.strip() for i in range(10)]
    name = subprocess.run(['scutil', '--get', 'LocalHostName'], capture_output=True, text=True).stdout.strip()
    return [f'http://{h}:{PORT}' for h in [*(ip for ip in found if ip and not ip.startswith('169.254.')), *([name + '.local'] if name else [])]] or [f'http://localhost:{PORT}']
