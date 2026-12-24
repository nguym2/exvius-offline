"""Download, verify and unpack the Exvius Offline game data. Safe to re-run: it resumes.

Usage: python3 get_data.py mac/installed.json     (the version that mac/ is made for; about 26 GB)
Writes packs/ (the downloads), game/ (the merged files) and client/libgame.so in the current folder.
Afterwards packs/ can be deleted.
"""
import hashlib
import json
import subprocess
import sys
import zipfile
from concurrent.futures import ThreadPoolExecutor, as_completed
from pathlib import Path

manifest = json.loads(Path(sys.argv[1]).read_text())
packs, app = manifest['packs'], manifest['app']
PACKS, GAME = Path('packs'), Path('game')


def zip_path(pack):
    return PACKS / pack['url'].rsplit('/', 1)[1]


def fetch(pack):
    final = zip_path(pack)
    if final.exists():  # only renamed into place after its checksum passed
        return final.name
    part = final.with_name(final.name + '.part')
    if not part.exists() or part.stat().st_size < pack['size']:
        subprocess.run(['curl', '-sSfL', '-C', '-', '--retry', '5', '-o', str(part), pack['url']], check=True)
    digest = hashlib.sha256()
    with part.open('rb') as f:
        for block in iter(lambda: f.read(1 << 20), b''):
            digest.update(block)
    if digest.hexdigest() != pack['sha256']:
        part.unlink()
        raise ValueError(final.name + ': checksum mismatch, removed; re-run to retry')
    part.rename(final)
    return final.name


def unpack(pack, names):
    with zipfile.ZipFile(zip_path(pack)) as z:
        for name in names:
            z.extract(name, GAME)


PACKS.mkdir(exist_ok=True)
failed = 0
with ThreadPoolExecutor(5) as pool:
    for n, job in enumerate(as_completed([pool.submit(fetch, p) for p in [*packs, app]]), 1):
        try:
            print(f'[{n}/{len(packs) + 1}]', job.result(), flush=True)
        except Exception as error:
            failed += 1
            print(f'[{n}/{len(packs) + 1}] FAILED', error, flush=True)
if failed:
    sys.exit(f'{failed} pack(s) failed; re-run to resume')

Path('client').mkdir(exist_ok=True)
with zipfile.ZipFile(zip_path(app)) as z:
    Path('client/libgame.so').write_bytes(z.read('lib/arm64-v8a/libgame.so'))

# Later packs replace earlier ones, so unpack only the newest copy of each file.
newest = {}
for index, pack in enumerate(packs):
    with zipfile.ZipFile(zip_path(pack)) as z:
        newest.update({i.filename: (index, i.file_size) for i in z.infolist() if not i.is_dir()})
assert len(newest) == manifest['files'], (len(newest), manifest['files'])
assert len({n.lower() for n in newest}) == len(newest), 'names differ only by case; needs a case-sensitive disk'

by_pack = {}
for name, (index, _) in newest.items():
    by_pack.setdefault(index, []).append(name)
with ThreadPoolExecutor(4) as pool:
    list(pool.map(lambda item: unpack(packs[item[0]], item[1]), by_pack.items()))

bad = [n for n, (_, size) in newest.items() if (GAME / n).stat().st_size != size]
assert not bad, bad[:5]
print('DONE', len(newest), 'files,', sum(s for _, s in newest.values()), 'bytes in', GAME)
