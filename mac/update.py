"""Brings in a new version of Exvius Offline: its game data packs and, if there is one, its game file.

prepare() downloads and builds everything beside the running version, in ../updates/new, and tries it there on a copy of the
owner's save. apply() backs up the saves and switches; it can be repeated if it was cut off. Used by play.py's admin page.
"""
import base64, hashlib, json, os, re, shutil, socket, struct, subprocess, sys, threading, time, zipfile
from pathlib import Path

import players as p
from players import HERE

HOME = HERE.parent
UPDATES = HOME / 'updates'
NEW = UPDATES / 'new'
READY = NEW / 'ready.json'  # written last by prepare(): what apply() will do
LATEST = 'https://raw.githubusercontent.com/Elvlin/exvius-offline/main/data/latest.json'
ASSETS = 'https://github.com/Elvlin/exvius-offline/releases/download/'
NATIVE = re.compile(r'native/(?:mst|localized_texts|common_lang|en|homeMarquee|exvius/equipment-enhancement)/.+')  # as in the official app
MADE = ('loader', 'registers.h', 'places.h')  # depend on the game file


def curl(url, *args):
    r = subprocess.run(['curl', '-sSfL', '--proto', '=https', '--proto-redir', '=https', '--retry', '3', '--connect-timeout', '15', *args, url], capture_output=True)
    if r.returncode:
        raise OSError('Download failed: ' + r.stderr.decode(errors='replace').strip()[-200:])
    return r.stdout


def valid(m):
    """The checks of the official app. Raises ValueError."""
    def good(x, most):
        return x['url'].startswith(ASSETS) and re.fullmatch('[a-f0-9]{64}', x['sha256']) and type(x['size']) is int and 0 < x['size'] < most
    try:
        ids = [x['id'] for x in m['packs']]
        assert m['schema'] == 1 and type(m['revision']) is int and m['revision'] > 0 and 0 < len(ids) <= 1000 and len(set(ids)) == len(ids)
        assert all(re.fullmatch(r'[\w.-]+', x['id']) and good(x, 4 << 30) for x in m['packs'])
        assert good(m['app'], 1 << 30) and type(m['app']['versionCode']) is int and re.fullmatch(r'[\w.-]+', m['app']['version'])
    except (AssertionError, KeyError, TypeError, AttributeError):
        raise ValueError('The update information looks wrong, or has a new form this program does not know.')
    return m


def installed():
    return p.read(HERE / 'installed.json', None)


def check():
    """-> what there is to get. Downloads only the list."""
    here, there = installed(), valid(json.loads(curl(LATEST, '--max-time', '30', '--max-filesize', '524288')))
    if not here:
        raise OSError('installed.json is missing, so the version here is not known.')
    have = {(x['id'], x['sha256']) for x in here['packs']}
    packs = [x for x in there['packs'] if (x['id'], x['sha256']) not in have]
    app = there['app'] if there['app']['sha256'] != here['app']['sha256'] else None
    return {'manifest': there, 'packs': packs, 'app': app, 'size': sum(x['size'] for x in packs) + (app or {'size': 0})['size']}


def fetch(item, name, say):
    file, part = UPDATES / name, UPDATES / (name + '.part')
    if not file.exists():
        size, over = item['size'], threading.Event()
        def watch():
            while not over.wait(1):
                say(f'Downloading {name}', part.stat().st_size if part.exists() else 0, size)
        t = threading.Thread(target=watch); t.start()
        try:
            if not part.exists() or part.stat().st_size < size:
                curl(item['url'], '-C', '-', '-o', str(part))
        finally:
            over.set(); t.join()
        say(f'Checking {name}')
        digest = hashlib.sha256()
        with open(part, 'rb') as f:
            for block in iter(lambda: f.read(1 << 20), b''):
                digest.update(block)
        if digest.hexdigest() != item['sha256']:
            part.unlink()
            raise OSError(f'{name} arrived damaged. Try again.')
        part.rename(file)
    return file


def clone(a, b):  # shares the contents until one of them changes, so it takes almost no time or space
    subprocess.run(['cp', '-cR', str(a), str(b)], check=True)


def in_save(name):  # where a pack's file goes in a player's data folder, or None
    return name[7:] if name.startswith('native/') else 'exvius/data/' + name if name.startswith('static/') else None


def unpack(file, game):
    with zipfile.ZipFile(file) as z:
        names = [i.filename for i in z.infolist() if not i.is_dir()]
        for n in names:
            if '..' in n.split('/') or '\\' in n or not (NATIVE.fullmatch(n) or n.startswith('static/') or n == 'metadata/registry.json'):
                raise ValueError('The data pack has a file in an unexpected place: ' + n)
        for n in names:
            (game / n).unlink(missing_ok=True)  # a clone: never write into the shared original
            z.extract(n, game)
    return names


def run(*command, folder):
    r = subprocess.run([str(c) for c in command], cwd=folder, capture_output=True, text=True, errors='replace')
    if r.returncode:
        raise ValueError('The new game file does not fit this program yet: ' + (r.stderr or r.stdout).strip()[-300:])
    return r.stdout


def new_client(apk, say):
    """The new game file, and the three files that go with it."""
    say('Fitting the new game file')
    (NEW / 'client').mkdir()
    with zipfile.ZipFile(apk) as z, z.open('lib/arm64-v8a/libgame.so') as a, open(NEW / 'client/libgame.so', 'wb') as b:
        shutil.copyfileobj(a, b)
    run(sys.executable, '-I', 'fix_registers.py', '../client/libgame.so', folder=NEW / 'mac')
    out = run(sys.executable, '-I', 'places.py', HOME / 'client/libgame.so', HERE / 'places.h', '../client/libgame.so', 'places.new', folder=NEW / 'mac')
    (NEW / 'mac/places.new').replace(NEW / 'mac/places.h')
    run('./build.sh', folder=NEW / 'mac')
    return out.strip()


def watch(port, key, until, seconds):
    """Stands in for a browser: takes pictures so that the game runs. -> (whether until() came true, pictures)"""
    end, n = time.time() + seconds, 0
    while time.time() < end:
        try:
            s = socket.create_connection(('127.0.0.1', port), 1); break
        except OSError:
            if until() is None:
                return False, 0
            time.sleep(.2)
    else:
        return False, 0
    with s, s.makefile('rb') as f:
        s.settimeout(20)
        s.sendall(f'GET /live?{key} HTTP/1.1\r\nSec-WebSocket-Key: {base64.b64encode(os.urandom(16)).decode()}\r\n\r\n'.encode())
        try:
            while f.readline().strip():
                pass
            while time.time() < end:
                size = f.read(2)[1]
                size = struct.unpack('>H', f.read(2))[0] if size == 126 else struct.unpack('>Q', f.read(8))[0] if size == 127 else size
                if f.read(size)[:1] == b'\0':
                    n += 1; s.sendall(b'\x81\x81\0\0\0\0a')
                done = until()
                if done is not False:
                    return bool(done), n
        except (OSError, IndexError, struct.error):
            pass
    return False, n


def attempt(say):
    """Starts the new version on a copy of the owner's save. -> what works; raises if the home screen is not reached."""
    say('Trying the new version on a copy of your save')
    mac, data = NEW / 'mac', NEW / 'mac/data'
    shutil.rmtree(data, ignore_errors=True)
    (data / 'exvius/data').mkdir(parents=True)
    clone(f'{NEW}/game/native/.', f'{data}/'); clone(NEW / 'game/static', data / 'exvius/data/')
    for name in ('exvius/state', 'prefs', 'LKCBK.dat'):
        if (HERE / 'data' / name).exists():
            clone(HERE / 'data' / name, data / name)
    p.versions(data, NEW / 'game')
    (data / 'gifts').mkdir(); (data / 'gifts/1.gift').write_text('50 0 1\n'); (data / '.ready').touch()
    with socket.socket() as s:
        s.bind(('127.0.0.1', 0)); port = s.getsockname()[1]
    key, log = 'tryout' + os.urandom(8).hex(), mac / 'last-run.log'
    (mac / 'steps').write_text('wait 240\n' + 'tap 320 975\nwait 90\n' * 8)
    with open(log, 'wb') as out:
        game = subprocess.Popen([mac / 'loader', '../client/libgame.so' if (NEW / 'client').exists() else HOME / 'client/libgame.so'], cwd=mac, stdin=subprocess.DEVNULL, stdout=out, stderr=out,
                                env={**os.environ, 'WEB': str(port), 'WEB_KEY': key, 'WEB_HOST': str(os.getpid()), 'SCRIPT': 'steps'})
    def seen(text):
        return True if text in log.read_bytes() else None if game.poll() is not None else False
    try:
        home, n = watch(port, key, lambda: seen(b'Scene=HomeScene'), 60)
        if not home or n < 60:
            why = [l for l in log.read_text(errors='replace').splitlines() if l.startswith('loader: ')]
            raise ValueError('The new version did not reach the home screen, so nothing was changed. ' + (why[-1] if why else 'Its messages are in updates/new/mac/last-run.log.'))
        with open(mac / 'steps', 'a') as f:
            f.write('wait 200\ntap 595 140\nwait 240\n' * 2)  # the letter on the home screen
        mail, _ = watch(port, key, lambda: seen(b'[gifts] 1 kinds'), 25)
        return {'editor': True, 'mail': mail}
    finally:
        if game.poll() is None:
            game.terminate()
        game.wait()


def prepare(say):
    if (UPDATES / 'applying').exists():
        raise OSError('An installation was cut off. Start run.sh web again to finish it.')
    todo = check()
    if not todo['packs'] and not todo['app']:
        return None
    UPDATES.mkdir(exist_ok=True)
    room = shutil.disk_usage(HOME).free
    if room < todo['size'] * 4 + (5 << 30):
        raise OSError(f'Not enough space: {room >> 30} GB free, and this needs about {(todo["size"] * 4 >> 30) + 5} GB.')
    packs = [(x, fetch(x, x['id'] + '-' + x['sha256'][:8] + '.zip', say)) for x in todo['packs']]
    apk = todo['app'] and fetch(todo['app'], 'app-' + todo['app']['sha256'][:8] + '.apk', say)
    say('Unpacking')
    shutil.rmtree(NEW, ignore_errors=True); (NEW / 'mac').mkdir(parents=True)
    clone(HOME / 'game', NEW / 'game'); clone(HOME / 'dashboard', NEW / 'dashboard')
    for f in [f for f in HERE.iterdir() if f.is_file() and f.suffix in ('.py', '.sh', '.h', '.c', '.m', '.html') or f.name == 'loader']:
        clone(f, NEW / 'mac' / f.name)
    names = list(dict.fromkeys(n for _, file in packs for n in unpack(file, NEW / 'game')))
    if 'static/client/game-assets.apk' in names:
        run('unzip', '-qo', '../game/static/client/game-assets.apk', 'assets/*', '-d', '.', folder=NEW / 'mac')
    else:
        clone(HERE / 'assets', NEW / 'mac/assets')
    places = new_client(apk, say) if apk else ''
    works = attempt(say)
    try:  # the friend editor reads the new data in full when it starts
        run(sys.executable, '-c', 'import friends', folder=NEW / 'dashboard')
    except ValueError:
        works['editor'] = False
    result = {'version': todo['manifest']['app']['version'], 'revision': todo['manifest']['revision'], 'works': works, 'places': places}
    p.write(READY, json.dumps({'names': names, 'manifest': todo['manifest'], 'result': result}))
    return result


def waiting():
    """What prepare() made, if it still fits what is installed."""
    ready, here = p.read(READY, None), installed()
    return ready['result'] if ready and here and ready['manifest'] != here else None


def swap(name, live):  # each step may already have been done by a run that was cut off
    new, old = NEW / name, UPDATES / 'previous' / name
    if new.exists():
        if live.exists():
            old.parent.mkdir(parents=True, exist_ok=True)
            live.rename(old)
        new.rename(live)


def apply(say):
    """No game may be running."""
    if waiting() is None and not (UPDATES / 'applying').exists():
        raise ValueError('There is no tested update to install.')
    ready = p.read(READY, None)
    if not (UPDATES / 'applying').exists():
        say('Backing up the saves')
        back = HOME / 'backups' / time.strftime('%Y-%m-%d %H.%M.%S')
        for name, folder in p.players().items():
            (back / name).mkdir(parents=True)
            for part in ('exvius/state', 'prefs', 'my-friends.json', 'player.json', 'LKCBK.dat'):
                if (folder / 'data' / part).exists():
                    clone(folder / 'data' / part, back / name / Path(part).name)
        shutil.rmtree(UPDATES / 'previous', ignore_errors=True)
        (UPDATES / 'applying').touch()
    say('Installing')
    swap('game', HOME / 'game'); swap('mac/assets', HERE / 'assets')
    if (NEW / 'client').exists() or (UPDATES / 'previous/client').exists():
        swap('client/libgame.so', HOME / 'client/libgame.so')
        for name in MADE:
            swap('mac/' + name, HERE / name)
    for name, folder in p.players().items():
        say(f'Updating the save of {name}')
        for n in ready['names']:
            if in_save(n):
                to = folder / 'data' / in_save(n); part = to.with_name(to.name + '.installing')
                to.parent.mkdir(parents=True, exist_ok=True); part.unlink(missing_ok=True)
                clone(HOME / 'game' / n, part); part.replace(to)
        p.versions(folder / 'data', HOME / 'game')
        p.publish(folder)  # the presets may have changed
    p.write(HERE / 'installed.json', json.dumps(ready['manifest']))
    (UPDATES / 'applying').unlink()
    shutil.rmtree(NEW, ignore_errors=True)
    for f in [*UPDATES.glob('*.zip'), *UPDATES.glob('*.apk')]:
        f.unlink()
