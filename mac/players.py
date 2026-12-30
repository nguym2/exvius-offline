"""Who plays here: names, PINs and saves, and the friend lists the game gets. Used by play.py and friends.py."""
import contextlib, fcntl, hashlib, hmac, json, os, random, re, secrets, shutil, socket, subprocess, sys, unicodedata
from pathlib import Path

HERE = Path(__file__).resolve().parent
POOL = HERE.parent / 'dashboard/random_friends.json'  # units with their gear and names
MST = HERE.parent / 'game/static/mst_decoded'  # the game's own tables
PORT = int(os.environ.get('PORT', 8940))
CROWD = 50  # random friends at once, ten on each tab
MOST = 10  # players; anyone on the network can make a new one
MINE, EVERYONE = 910000001, 920000001  # where the friend ids of each list start
VISITORS = 930000000  # random friends; the last digit of their ids is the tab of the companion screen (1 to 5), see java.h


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


def presets():  # the friends that come with the game; no longer shown, but old lists may hold them
    return read(HERE / 'assets/rules/friends.json', None)['friends']


def pack(f, ex):
    """The form the game's file needs. Its rules know no second set of gear and no EX awakening, but pass the last slot on as
    it is, and there the client and friend_field (java.h) read them."""
    u, slots = f['unit'], lambda ids: '@'.join('%d-%d' % x for x in enumerate(ids, 1))
    gear, abilities = list(u['equipment']), list(u['abilities'])
    if 'shift' in u:
        gear[5], abilities[3] = '%d|%s' % (gear[5], slots(u['shift']['equipment'])), '%d|%s' % (abilities[3], slots(u['shift']['abilities']))
    if ex:
        gear[5] = '%s;%d,%s' % (gear[5], ex[0], ','.join(map(str, ex[1])))
    return dict(f, unit=dict(u, equipment=gear, abilities=abilities))


def friends_of(folder):
    return read(own_file(folder), None)['friends'] + read(everyone_file(), {'friends': []})['friends']


def visitors(folder):
    """The random friends of a player: whether the game shows them, how many there have been, and those of now."""
    return read(folder / 'data/random-friends.json', None) or new_visitors(folder)


def new_visitors(folder):
    """Ten other random friends for each tab, none of them a unit the player has as a friend or just had here."""
    had = read(folder / 'data/random-friends.json', {'on': True, 'count': 0, 'friends': []})
    if not had['on']:
        return had
    pool, before = read(POOL, None), friends_of(folder) + had['friends']
    known, names = {f['unit']['master_id'] // 100 for f in before}, {f['display_name'] for f in before}  # // 100: the same unit, whatever its form
    units = [u for u in pool['units'] if u['master_id'] // 100 not in known]
    names = [n for n in pool['names'] if n not in names]
    units = random.sample(units if len(units) >= CROWD else pool['units'], CROWD)
    names = random.sample(names if len(names) >= CROWD else pool['names'], CROWD)
    now = []
    for n, (u, name) in enumerate(zip(units, names)):  # always new ids: the client keeps the vision card of an id it has seen
        now.append(pack({'display_name': name, 'friend_id': VISITORS + (had['count'] + n) % 1000000 * 10 + n % 5 + 1, 'rank': random.randint(150, 200),
                         'unit': {k: v for k, v in u.items() if k != 'ex'}}, u['ex']))
    had = {'on': True, 'count': had['count'] + CROWD, 'friends': now, 'last': had['friends']}
    write(folder / 'data/random-friends.json', json.dumps(had, ensure_ascii=False, indent=1))
    return had


def befriend(folder, asked):
    """A friend request in the game: that random friend becomes one of the player's own. It is mostly asked right after the
    quest, when the others have already come."""
    had, mine = visitors(folder), read(own_file(folder), None)['friends']
    f = next((f for f in had['friends'] + had.get('last', []) if str(f['friend_id']) == asked), None)
    if not f or len(mine) >= 200:  # as many as friends.py allows
        return print('[friends] this random friend could not be added', file=sys.stderr)
    used = {x['friend_id'] for x in mine}
    write(folder / 'data/my-friends.json', json.dumps({'friends': [dict(f, friend_id=next(i for i in range(MINE, EVERYONE) if i not in used))] + mine}, ensure_ascii=False, indent=1))
    for x in ('friends', 'last'):  # asking twice adds it once
        had[x] = [v for v in had.get(x, []) if v is not f]
    write(folder / 'data/random-friends.json', json.dumps(had, ensure_ascii=False, indent=1))


def awakenings():
    """What the abilities of each unit series become when fully awakened: {series: {ability: ability}}."""
    steps = {}
    with open(MST / 'F_SUBLIMATION_RECIPE_MST.ndjson', encoding='utf-8') as f:
        for r in map(json.loads, f):
            for series in r['25oxcKwN'].split(','):
                steps.setdefault(series, {})[r['hxu12ZFS']] = r['Q1n9iYgz']
    for step in steps.values():
        for first in step.keys() - set(step.values()):
            for _ in step:  # never round in circles
                step[first] = step.get(step[first], step[first])
    return steps


CASTLE = 1529000000  # a weapon with Steel Castle abilities has a number of its own, from 1520000000; these are far from the player's


def castled(friends):
    """The same friends, holding weapons with the Steel Castle abilities the page gave them. The game's rules have no place for these:
    they go after a ^ behind the last gear, where friend_field (java.h) passes them on as "number:weapon:24@ability:...,..."."""
    out = []
    for f in friends:
        u, found = f['unit'], []
        gear = list(u['equipment'])

        def number(c):
            found.append(':'.join([str(CASTLE + len(found)), str(c['item']), *('24@' + a for a in c['abilities'])]))
            return CASTLE + len(found) - 1
        for n, c in enumerate(u.get('castle') or []):
            if c and gear[n] == c['item']:
                gear[n] = number(c)
        for n, c in enumerate(u.get('shift', {}).get('castle') or []):
            slot = r'(?<=[|@])%d-%d(?=[@;])' % (n + 1, c['item'] if c else 0)
            if c and re.search(slot, gear[5]):
                gear[5] = re.sub(slot, '%d-%d' % (n + 1, number(c)), gear[5])
        out.append(dict(f, unit=dict(u, equipment=gear[:5] + ['%s^%s' % (gear[5], ','.join(found))])) if found else f)
    return out


def awake(friends):
    """The same friends with every ability fully awakened. The game's rules know nothing of that for friends; it goes after a ~
    behind the last gear, where friend_field (java.h) passes it on. A Neo Vision unit gets those of all its forms, for shifting."""
    if not (MST / 'F_SUBLIMATION_RECIPE_MST.ndjson').exists():
        return friends
    best, forms, series = awakenings(), {}, {}
    with open(MST / 'F_UNIT_MST.ndjson', encoding='utf-8') as f:
        for r in map(json.loads, f):
            forms.setdefault(r['JPW8Vs40'] if r['5Mgpv8hJ'] != '0' else r['3HriTp6B'], set()).add(r['woghJa61'])
            series[r['3HriTp6B']] = r['JPW8Vs40'] if r['5Mgpv8hJ'] != '0' else r['3HriTp6B']
    out = []
    for f in friends:
        u = f['unit']; changes = {a: b for s in sorted(forms.get(series.get(str(u['master_id'])), ())) for a, b in best.get(s, {}).items()}
        *gear, last = u['equipment']
        out.append(dict(f, unit=dict(u, equipment=gear + ['%s~%s' % (last, ','.join('1:%s:%s' % x for x in sorted(changes.items())))])) if changes else f)
    return out


def show_visitors(folder, on):
    write(folder / 'data/random-friends.json', json.dumps(dict(visitors(folder), on=on), ensure_ascii=False, indent=1))
    publish(folder)


def publish(folder):
    """Makes the list the game reads: the player's own friends, everyone's, and the random ones. A running game picks it up."""
    found, seen, more = [], set(), visitors(folder)
    for f in friends_of(folder):
        if f['friend_id'] not in seen:
            seen.add(f['friend_id']); found.append(f)
    if more['on'] or not found:  # the companion screen is never empty
        found += more['friends']
    text, f = json.dumps({'friends': awake(castled(found))}, ensure_ascii=False, indent=1), folder / 'data/friends.json'
    if not f.exists() or f.read_text(encoding='utf-8') != text:
        write(f, text)


def addresses():  # the .local name stays the same when the router hands out new numbers, but some Android phones do not know it
    found = [subprocess.run(['ipconfig', 'getifaddr', f'en{i}'], capture_output=True, text=True).stdout.strip() for i in range(10)]
    name = subprocess.run(['scutil', '--get', 'LocalHostName'], capture_output=True, text=True).stdout.strip()
    return [f'http://{h}:{PORT}' for h in [*(ip for ip in found if ip and not ip.startswith('169.254.')), *([name + '.local'] if name else [])]] or [f'http://localhost:{PORT}']


if __name__ == '__main__':  # the game runs this in the folder of its player (java.h): after a finished quest, or with the id of a friend request
    with locked():
        befriend(Path.cwd(), sys.argv[1]) if sys.argv[1:] else new_visitors(Path.cwd())
        publish(Path.cwd())
