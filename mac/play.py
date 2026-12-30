#!/usr/bin/env python3
"""Play in a browser. Everyone signs in with a username and PIN and has a save of their own.

run.sh web              start, and show the address to open
run.sh web pin NAME     choose a new PIN for a player, for example a forgotten one
"""
import ctypes, getpass, http.client, json, os, re, secrets, signal, socket, struct, subprocess, sys, threading, time, urllib.parse
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

import players as p
import update
from players import HERE, PORT

games, lock = {}, threading.Lock()
wrong, pins = {}, threading.Lock()  # username -> (wrong PINs in a row, no more tries before)
editor = None  # (process, port, secret) of friends.py
stopped = set()  # players whose game was stopped while their page was open; it would start it again at once
job = {'running': False, 'text': '', 'done': 0, 'total': 0, 'error': ''}  # what the update is doing
installing = False  # no game may start
seen = time.time()  # the last request


def port_open(port):
    try:
        socket.create_connection(('127.0.0.1', port), 1).close()
        return True
    except OSError:
        return False


def free_port():
    used = {port for g, port, _ in games.values() if g.poll() is None} | ({editor[1]} if editor and editor[0].poll() is None else set())
    return next(n for n in range(PORT + 1, PORT + 100) if n not in used and not port_open(n))


def start(name):  # -> (port, None) or (None, what went wrong)
    with lock:
        if installing:
            return None, 'The game is being updated. This page goes on by itself.'
        folder = p.players()[name]
        game, port, key = games.get(name, (None, 0, ''))
        if game and game.poll() is None and key != p.key(folder):  # the PIN was changed: the old key must stop working
            game.terminate(); game.wait()
        if not game or game.poll() is not None:
            port, key = free_port(), p.key(folder)
            env = {**os.environ, 'WEB': str(port), 'WEB_KEY': key, 'WEB_HOST': str(os.getpid()),
                   'MallocSpaceEfficient': '1'}  # macOS then packs the game's millions of small blocks tighter: 200 MB less per game
            with open(folder / 'last-run.log', 'wb') as log:
                game = subprocess.Popen([HERE / 'loader', HERE.parent / 'client/libgame.so'], cwd=folder, env=env, stdin=subprocess.DEVNULL, stdout=log, stderr=log, start_new_session=True)
            games[name] = game, port, key
            print(time.strftime('%H:%M'), name, 'started', flush=True)
    for _ in range(100):
        if game.poll() is not None:
            log = (folder / 'last-run.log').read_text(errors='replace')
            why = [l[8:] for l in log.splitlines() if l.startswith('loader: ')]
            return None, 'The game did not start: ' + (why[-1] if why else 'see last-run.log on the Mac') + '.'
        if port_open(port):
            return port, None
        time.sleep(.2)
    return None, 'The game is taking too long to start.'


def sign_in(name, pin):
    """-> the player's name, or raises ValueError."""
    name = p.named(name)
    with pins:  # one try at a time, so that many at once do not get around the wait
        fails, until = wrong.get(name, (0, 0))
        if time.time() < until:
            raise ValueError(f'Too many wrong PINs. Try again in {int((until - time.time()) / 60) + 1} min.')
        fits = p.pin_fits(p.players()[name], pin) if name else False
        if fits is None:
            raise ValueError('This player has no PIN yet. On the Mac: run.sh web pin NAME')
        if not fits:
            if name:
                wrong[name] = fails + 1, time.time() + (min(3600, 60 * 2 ** (fails - 4)) if fails >= 4 else 0)
            raise ValueError('Wrong username or PIN.')
        wrong.pop(name, None)
    return name


def stop(name):
    with lock:
        game = games.pop(name, (None,))[0]
        if game and game.poll() is None:
            game.terminate(); game.wait()


def close(name):
    """Stops a game for good: an open page of it asks before it plays on."""
    if any(r['name'] == name and r['state'] == 'playing' for r in overview()['players']):
        stopped.add(name)
    stop(name)


def work(what):
    """Runs a part of the update in the background; the page asks how far it is."""
    def say(text, done=0, total=0):
        job.update(text=text, done=done, total=total)

    def run():
        try:
            what(say)
            job.update(text='', running=False)
        except Exception as e:  # whatever it was, the owner should see it
            print(time.strftime('%H:%M'), 'The update failed:', repr(e), flush=True)
            job.update(text='', error=str(e), running=False)
    with lock:
        if job['running']:
            raise ValueError('That is still going on.')
        job.update(running=True, text='Starting', done=0, total=0, error='')
    threading.Thread(target=run, daemon=True).start()


def install(say):
    global installing
    with lock:
        installing = True
        for process in [g[0] for g in games.values()] + ([editor[0]] if editor else []):
            if process.poll() is None:
                process.terminate(); process.wait()
        games.clear()
    try:
        with p.locked():
            open_now = [n for n, folder in p.players().items() if p.in_use(folder)]
            if open_now:
                raise ValueError('Close the game window on the Mac first: ' + ', '.join(open_now))
            update.apply(say)
    finally:
        installing = (update.UPDATES / 'applying').exists()  # half done: nobody plays until it is finished


def overview():
    pids = {str(g[0].pid): n for n, g in games.items() if g[0].poll() is None}
    use, watched = {}, set()
    if pids:
        for line in subprocess.run(['ps', '-o', 'pid=,rss=,%cpu=', '-p', ','.join(pids)], capture_output=True, text=True).stdout.splitlines():
            pid, memory, cpu = line.split()
            use[pids[pid]] = int(memory) // 1024, round(float(cpu))
        out = subprocess.run(['lsof', '-nP', '-a', '-iTCP', '-sTCP:ESTABLISHED', '-Fp', '-p', ','.join(pids)], capture_output=True, text=True).stdout
        watched = {pids[l[1:]] for l in out.splitlines() if l[:1] == 'p' and l[1:] in pids}
    rows = []
    for name, folder in p.players().items():
        saves = [f.stat().st_mtime for f in (folder / 'data/exvius/state').glob('*')]
        rows.append({'name': name, 'owner': folder == HERE, 'last': max(saves, default=0), 'memory': use.get(name, (0, 0))[0], 'cpu': use.get(name, (0, 0))[1],
                     'state': 'closed' if name not in use else 'playing' if name in watched else 'paused'})
    here = update.installed() or {'revision': '?', 'app': {'version': '?'}}
    return {'players': rows, 'most': p.MOST, 'version': here['app']['version'], 'revision': here['revision'], 'job': job, 'ready': update.waiting(), 'cut': not job['running'] and (update.UPDATES / 'applying').exists()}


def manage(asked):
    """What the owner does on the admin page."""
    do = asked['do']
    if do in ('stop', 'pin', 'delete'):
        name = asked['name']
        if name not in p.players():
            raise ValueError('There is no such player any more.')
        folder = p.players()[name]
        if do == 'pin':
            p.set_pin(folder, str(asked['pin']))
            with pins:
                wrong.pop(name, None)
        if do == 'delete' and folder == HERE:
            raise ValueError('The owner cannot be deleted.')
        if do == 'delete':
            with p.locked():
                (folder / 'data/.ready').unlink(missing_ok=True)  # from now on nobody can start it
                stop(name)
                kept = update.HOME / 'backups' / time.strftime(f'deleted {name} %Y-%m-%d %H.%M.%S')
                kept.parent.mkdir(exist_ok=True)
                folder.rename(kept)
        else:
            close(name) if do == 'stop' else stop(name)  # with a new PIN too: the old key must stop working
        print(time.strftime('%H:%M'), name, {'stop': 'stopped', 'pin': 'has a new PIN', 'delete': 'deleted'}[do], 'by the owner', flush=True)
    elif do == 'add':
        p.add(str(asked['name']), str(asked['pin']))
    elif do == 'check':
        found = update.check()
        return {**overview(), 'found': {'version': found['manifest']['app']['version'], 'revision': found['manifest']['revision'], 'app': bool(found['app']), 'packs': len(found['packs']), 'size': found['size']}}
    elif do == 'prepare':
        work(update.prepare)
    elif do == 'install':
        work(install)
    elif do != 'show':
        raise ValueError('Unknown request.')
    return overview()


def ask_editor(method, path, body, player):
    """Passes a request on to friends.py, which runs only while it is used: it needs a few hundred MB."""
    global editor
    for again in (True, False):
        with lock:
            if installing:
                return 503, b'{"error": "The game is being updated. Try again in a minute."}', {}
            if not editor or editor[0].poll() is not None:
                port, secret = free_port(), secrets.token_hex(16)
                with open(HERE / 'last-editor.log', 'wb') as log:
                    editor = subprocess.Popen([sys.executable, HERE.parent / 'dashboard/friends.py'], env={**os.environ, 'EDITOR_PORT': str(port), 'EDITOR_SECRET': secret, 'PORT': str(PORT)}, stdin=subprocess.DEVNULL, stdout=log, stderr=log, start_new_session=True), port, secret
            process, port, secret = editor
            for _ in range(150):
                if port_open(port) or process.poll() is not None:
                    break
                time.sleep(.2)
        try:
            c = http.client.HTTPConnection('127.0.0.1', port, timeout=60)
            c.request(method, path, body, {'X-Secret': secret, 'X-Player': player.encode().hex()})
            r = c.getresponse()
            return r.status, r.read(), {k: v for k, v in r.getheaders() if k in ('Content-Type', 'Cache-Control', 'Content-Encoding')}
        except OSError:  # it closed at this very moment
            if not again:
                return 503, b'{"error": "The friend editor did not start. See last-editor.log on the Mac."}', {}


def hang_up(s):
    try:
        s.shutdown(socket.SHUT_RDWR)
    except OSError:
        pass


def route(path, cookie):
    """Which game a request is for: (player in the address or None, the player's key, path in the game).

    >>> route('/user/Anna%20B/live?abc', '')
    ('Anna B', 'abc', '/live?abc')
    >>> route('/user/Anna/page?abc&7', 'game=old')
    ('Anna', 'abc', '/page?abc&7')
    >>> route('/user/Anna/news/1.html?x=1', 'a=b; game=abc')
    ('Anna', 'abc', '/news/1.html?x=1')
    >>> route('/~/host/pic.png', 'game=abc')
    (None, 'abc', '/~/host/pic.png')
    >>> route('/x', 'mygame=abc')
    (None, '', '/x')
    """
    name, m = None, re.match(r'/user/([^/?]+)(/.*)', path)
    if m:
        name, path = urllib.parse.unquote(m[1]), m[2]
    asked = name and re.match(r'/(?:live|page)\?([^&]*)', path)
    kept = re.search(r'(?:^|; ?)game=([^;]*)', cookie)
    return name, asked[1] if asked else kept[1] if kept else '', path


def launchd_socket():
    """The port that macOS keeps for us while we are not running, see "autostart" in run.sh."""
    fds, n = ctypes.POINTER(ctypes.c_int)(), ctypes.c_size_t()
    if ctypes.CDLL(None).launch_activate_socket(b'web', ctypes.byref(fds), ctypes.byref(n)) or not n.value:
        raise OSError('not started by macOS')
    s = socket.socket(fileno=fds[0])
    s.setblocking(True)
    return s


def unused():
    """Nobody plays and nobody asked for anything lately. After a wrong PIN it takes an hour: quitting forgets the wrong tries."""
    return not job['running'] and time.time() - seen > (3600 if wrong else 120) and all(g[0].poll() is not None for g in list(games.values()))


def quit_when_unused(host):
    while not unused():
        time.sleep(5)
    print(time.strftime('%H:%M'), 'nobody is here: closing until the next visit', flush=True)
    host.shutdown()


class Host(BaseHTTPRequestHandler):
    timeout = 10

    def handle(self):
        global seen
        seen = time.time()
        super().handle()
        seen = time.time()

    def reply(self, code, body, head=None):
        self.send_response(code)
        for k, v in {'Content-Type': 'application/json', 'Cache-Control': 'no-store', 'Content-Length': len(body), **(head or {})}.items():
            self.send_header(k, str(v))
        self.end_headers()
        self.wfile.write(body)

    def pass_on(self, body=None):
        path, player = self.path[8:], p.by_key(self.headers.get('X-Key', ''))
        if not player and path != '/' and not path.startswith(('/art/', '/builder/')):  # the page itself, the game's pictures and its item lists hold nothing private
            return self.reply(403, b'{"error": "Sign in first."}')
        if player and path == '/castle' and re.search(rb'"close": ?true', body or b''):  # a save can only be changed while its game is closed
            close(player)
        self.reply(*ask_editor(self.command, path, body, player or ''))

    def pass_to_game(self):
        """Joins the browser to its game, which only listens on this Mac. The game's own pages name their pictures from the
        top (/css/...), so those requests are told apart by the cookie that came with the page."""
        name, key, path = route(self.path, self.headers.get('Cookie', ''))
        player = p.by_key(key)
        game, port, _ = games.get(player, (None, 0, ''))
        if not player or name not in (None, player) or not game or game.poll() is not None:
            return self.reply(403 if name else 404, b'{}')
        self.close_connection = True
        try:
            there = socket.create_connection(('127.0.0.1', port), 5)
        except OSError:
            return self.reply(503, b'{}')
        here = self.connection
        for s in (here, there):
            s.settimeout(None)
            s.setsockopt(socket.IPPROTO_TCP, socket.TCP_NODELAY, 1)
        here.setsockopt(socket.SOL_SOCKET, socket.SO_SNDTIMEO, struct.pack('ll', 5, 0))  # a phone that vanished must not keep the game running

        def back():  # touches and typing
            try:
                while True:
                    data = self.rfile.read1(65536)
                    if not data:
                        break
                    there.sendall(data)
            except (OSError, ValueError):
                pass
            hang_up(there)

        ws = self.headers.get('Sec-WebSocket-Key', '')
        try:
            there.sendall((f'GET {path} HTTP/1.1\r\nCookie: game={key}\r\n' + (f'Sec-WebSocket-Key: {ws}\r\n' if ws else '') + '\r\n').encode('latin-1', 'replace'))
            if ws:
                threading.Thread(target=back, daemon=True).start()
            while True:
                data = there.recv(262144)
                if not data:
                    break
                here.sendall(data)
        except OSError:
            pass
        hang_up(here)  # also ends back()
        there.close()

    def do_GET(self):
        if self.path in ('/', '/admin') or re.fullmatch('/user/[^/?]+/?', self.path):  # the admin page holds nothing private: it asks for everything with the owner's key
            return self.reply(200, (HERE.parent / 'dashboard/admin.html' if self.path == '/admin' else HERE / 'stream.html').read_bytes(), {'Content-Type': 'text/html; charset=utf-8'})
        if self.path.startswith('/friends/'):
            return self.pass_on()
        self.pass_to_game()

    def do_POST(self):
        size, editing = self.headers.get('Content-Length', ''), self.path.startswith('/friends/')
        if not size.isdigit() or int(size) > (5000000 if editing else 1000):
            return self.reply(404, b'{}')
        sent = self.rfile.read(int(size))
        if self.headers.get('Origin', '//' + self.headers.get('Host', '')).split('//')[-1] != self.headers.get('Host', ''):  # other web sites have no business here; https ends at a proxy in front
            return self.reply(403, b'{}')
        if editing:
            return self.pass_on(sent)
        try:
            if self.path == '/start':
                name = p.by_key(sent.decode('ascii', 'replace'))
                if not name:
                    return self.reply(403, b'{"error": "Sign in first."}')
                if name in stopped:
                    stopped.discard(name)
                    return self.reply(409, json.dumps({'error': 'The game was closed. Tap here to play again.'}).encode())
                port, error = start(name)
                return self.reply(503 if error else 200, json.dumps({'error': error} if error else {'name': name, 'owner': name == p.owner()}).encode())
            if self.path == '/status':
                if not p.by_key(sent.decode('ascii', 'replace')):
                    return self.reply(403, b'{"error": "Sign in first."}')
                return self.reply(200, json.dumps([{'name': r['name'], 'state': r['state']} for r in overview()['players']]).encode())
            if self.path == '/admin':
                if p.by_key(self.headers.get('X-Key', '')) != p.owner():
                    return self.reply(403, b'{"error": "Only the owner can do this."}')
                return self.reply(200, json.dumps(manage(json.loads(sent))).encode())
            if self.path in ('/login', '/new'):
                asked = json.loads(sent)
                name = (sign_in if self.path == '/login' else p.add)(str(asked['name']), str(asked['pin']))
                if self.path == '/new':
                    print(time.strftime('%H:%M'), name, 'is a new player', flush=True)
                return self.reply(200, json.dumps({'name': name, 'key': p.key(p.players()[name]), 'owner': name == p.owner()}).encode())
            self.reply(404, b'{}')
        except (ValueError, KeyError, TypeError) as e:
            self.reply(400, json.dumps({'error': str(e)}).encode())
        except (OSError, subprocess.CalledProcessError) as e:
            self.reply(500, json.dumps({'error': f'That did not work on the Mac: {e}'}).encode())

    def log_message(self, *a):
        pass


def choose_pin(folder, name=None):
    while True:
        pin = getpass.getpass('PIN, 4 to 8 digits (not shown while you type): ')
        if pin != getpass.getpass('The same PIN again: '):
            print('Those were not the same.'); continue
        try:
            return p.set_pin(folder, pin, name)
        except ValueError as e:
            print(e)


def first_time():
    if not sys.stdin.isatty():
        return print('Your save in data/ has no PIN yet, so nobody can play it here. Run this once in Terminal: run.sh autostart')
    print('Choose a username and PIN for your existing save. Other players make their own in the browser.')
    while True:
        try:
            name = p.new_name(input('Username: ')) if 'name' not in p.read(HERE / 'data/player.json', {}) else p.owner()
            break
        except ValueError as e:
            print(e)
    choose_pin(HERE, name)


def main(args):
    if len(args) == 2 and args[0] == 'pin':
        name = p.named(args[1])
        if not name:
            sys.exit('No such player. There are: ' + ', '.join(p.players()))
        choose_pin(p.players()[name])
        return print(f'{name} has a new PIN and must sign in again.')
    if args == ['setup']:  # before autostart, which has nobody to ask
        if p.pin_fits(HERE, '') is None:
            first_time()
        sys.exit(p.pin_fits(HERE, '') is None)
    on_visit = args == ['on-visit']  # started by macOS
    if args and not on_visit:
        sys.exit(__doc__)
    if (update.UPDATES / 'applying').exists():
        print('Finishing the update that was cut off...')
        with p.locked():
            update.apply(lambda text, *a: print(' ', text))
    if p.pin_fits(HERE, '') is None:
        first_time()
    with p.locked():
        for folder in p.players().values():
            p.publish(folder)
    try:
        ThreadingHTTPServer.request_queue_size = 128  # older Pythons keep 5 waiting; a list in the editor asks for 60 pictures at once
        host = ThreadingHTTPServer(('', PORT), Host, bind_and_activate=not on_visit)
        if on_visit:
            host.socket.close()
            host.socket = launchd_socket()
            host.socket.listen(128)
    except OSError:
        sys.exit(f'Port {PORT} is taken. Is this already running in another window, or is autostart on? Then just open the page.')
    if on_visit:
        print(time.strftime('%H:%M'), 'someone opened the page', flush=True)
        threading.Thread(target=quit_when_unused, args=(host,), daemon=True).start()
    else:
        show_addresses()
    signal.signal(signal.SIGTERM, lambda *a: sys.exit())
    try:
        host.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        for process in [g[0] for g in games.values()] + ([editor[0]] if editor else []):
            if process.poll() is None:
                process.terminate()


def show_addresses():
    where = p.addresses()
    print('\nOpen this on any phone or computer on the same Wi-Fi, and sign in:', *where, sep='\n  ')
    sys.stdout.flush(); subprocess.run([HERE / 'loader', 'qr', where[0]])
    print(f'Manage players and updates: {where[0]}/admin')
    print('Players:', ', '.join(p.players()), '\nTo stop everything: Control-C.\n', flush=True)


if __name__ == '__main__':
    try:
        main(sys.argv[1:])
    except (KeyboardInterrupt, EOFError):
        print()
