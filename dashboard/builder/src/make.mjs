// Makes ../engine.js, ../worker.js and ../data.zip from a checkout of https://github.com/dCurre/ffbe-equip-reborn
//   git clone https://github.com/dCurre/ffbe-equip-reborn && cd ffbe-equip-reborn && git checkout b3d9bdd0
//   git apply <here>/faster-search.patch && npm ci && node tools/generateUnitFiles.js && node <here>/make.mjs
import { createRequire } from 'node:module';
import { execFileSync } from 'node:child_process';
import fs from 'node:fs';
import os from 'node:os';
import path from 'node:path';

const site = process.cwd(), here = import.meta.dirname, out = path.dirname(here);
const { build } = createRequire(site + '/')('esbuild');
const read = (name) => JSON.parse(fs.readFileSync(`${site}/public/ALL/${name}.json`, 'utf8'));
const licence = `/*! Made from FFBE Equip Reborn (https://github.com/dCurre/ffbe-equip-reborn), changed for Exvius Offline.\n${fs.readFileSync(site + '/LICENSE', 'utf8').trim()} */`;
const common = { bundle: true, minify: true, format: 'esm', target: 'es2022', banner: { js: licence }, legalComments: 'none', logLevel: 'warning' };
const from = { name: 'site', setup(b) {
  b.onResolve({ filter: /^site\// }, (a) => ({ path: `${site}/src/${a.path.slice(5)}.ts` }));
  // of Angular only signal() is used, as a box for a value
  b.onResolve({ filter: /^@angular\// }, () => ({ path: 'angular', namespace: 'shim' }));
  b.onLoad({ filter: /.*/, namespace: 'shim' }, () => ({ contents: 'export const signal = (v) => Object.assign(() => v, { set: (n) => { v = n }, update: (f) => { v = f(v) } })' }));
  b.onLoad({ filter: /shared\/services\/inventory\.ts$/ }, () => ({ contents: 'export const isOwned = () => false' })); // it needs the site's sign-in
  b.onLoad({ filter: /optimizer-runner\.ts$/ }, (a) => ({ loader: 'ts', contents: fs.readFileSync(a.path, 'utf8').replace("'../../../../core/builder/optimizer.worker'", "'worker.js'") }));
} };
await build({ ...common, entryPoints: [here + '/engine.ts'], outfile: out + '/engine.js', plugins: [from] });
await build({ ...common, minify: false, banner: {}, entryPoints: [site + '/src/app/features/unit-search/unit-search-model.ts'], outfile: site + '/.search.mjs', plugins: [from] });
const model = await import(site + '/.search.mjs'); fs.rmSync(site + '/.search.mjs');
await build({ ...common, entryPoints: [site + '/src/core/builder/optimizer.worker.ts'], outfile: out + '/worker.js' });

const files = {}, passives = read('unitsWithPassives'), imported = read('importIds'), released = read('releasedUnits');
const ids = { units: {}, items: {}, japan: [] };
for (const { id, copy, siteId } of imported.units) {
  const u = passives[siteId], rank = copy.replace('★', '').replace('NVA', 'NV'); // NVA: an older unit that got its Neo Vision later
  if (!u) continue;
  const suffix = rank === 'NV+' || (rank === u.max_rarity && !(rank === 'NV' && u.nvPlus)) ? '' : u[rank + '_form'] || rank === 'NV' ? '-' + rank : null;
  if (suffix !== null) ids.units[id] = siteId + suffix;
}
for (const { id, siteId } of imported.items) if (id !== siteId) ids.items[siteId] = id;
const items = read('data'), cards = Object.values(read('visionCards'));
ids.japan = [...new Set([...items, ...cards].filter((i) => i.server === 'JP').map((i) => ids.items[i.id] ?? String(i.id)))];
const keep = new Set(Object.values(ids.units).map((s) => s.replace(/-(NV|\d)$/, '')));
for (const id of [...keep]) if (passives[id].braveShift) keep.add(passives[id].braveShift);
const names = {}, texts = {};
const say = (s) => [s.name, ...s.effects.flatMap((e) => [e.desc, ...['cooldownSkill', 'counterSkill', 'autoCastedSkill'].map((k) => e.effect?.[k] && say(e.effect[k]))])].filter(Boolean).join('|').toLowerCase();
for (const id of keep) {
  const u = passives[id], skills = JSON.parse(fs.readFileSync(`${site}/public/ALL/unit/${id}.json`, 'utf8'));
  files[`units/${id}`] = { data: u, skills };
  names[id] = Object.fromEntries(['name', 'jpname', 'roles', 'sex', 'nvPlus', 'variantOf', 'server', 'braveShifted'].filter((k) => u[k]).map((k) => [k, u[k]]));
  if (released[id]) texts[id] = [u.name.toLowerCase(), ...[...skills.magics, ...skills.actives, ...skills.passives].map(say), skills.lb.name.toLowerCase(), ...skills.lb.maxEffects.map((e) => e.desc?.toLowerCase())].filter(Boolean).join('|');
}
Object.assign(files, { ids, names, texts, items, cards, espers: read('defaultBuilderEspers'), enchants: read('itemEnchants'), leaders: read('leaderSkills'), search: read('unitSearch').filter((u) => texts[u.id]), multicast: {} });
// which units cast the skills of a chain family 2 to 5 times; early: without having to unlock that first
const skilled = Object.fromEntries(files.search.map((u) => [u.id, files[`units/${u.id}`].skills]));
for (const family of new Set(files.search.flatMap((u) => [u.actives, u.lb].flatMap((s) => ['ST', 'AOE'].flatMap((a) => s[a].chain ?? []))))) for (const count of [2, 3, 4, 5]) for (const early of [false, true]) {
  const state = model.defaultState(); Object.assign(state.skillFilter, { chainFamily: family, multicastCount: count, excludeUnlockedMulticast: early });
  files.multicast[`${family}:${count}${early ? ':early' : ''}`] = model.filterUnits(state, { searchUnits: files.search, units: skilled, released }).map((r) => r.searchData.id);
}
// the pictures of the filters that the game itself has no file for; friends.html takes the others from the game
const pictures = { physical: 'killers/physical-', magical: 'killers/magical-', break: 'ailments/break_', access: 'access/', stat: 'stats/', sort: 'sort/sort-', tank: 'tankAbilities/' }, icons = {};
for (const [name, start] of Object.entries(pictures)) for (const f of fs.readdirSync(`${site}/public/img/icons/${path.dirname(start + 'x')}`)) if ((path.dirname(start + 'x') + '/' + f).startsWith(start)) icons[`${name}-${(path.dirname(start + 'x') + '/' + f).slice(start.length)}`] = `${path.dirname(start + 'x')}/${f}`;
for (const f of fs.readdirSync(`${site}/public/img/icons/mitigationAbilities`)) icons['tank-' + f] = 'mitigationAbilities/' + f;
for (const [role, f] of Object.entries({ physicalAttacker: 'patk', magicalAttacker: 'matk', physicalTank: 'pdef', magicalTank: 'mdef', healer: 'recovery', support: 'support', debuffer: 'obstruct' })) icons[`role-${role}.png`] = `series/unit_type_${f}.png`;
for (const t of ['materia', 'visionCard']) icons[`equipment-${t}.png`] = `equipments/${t}.png`;
icons['element-noElement.png'] = 'elements/noElement.png';
const folder = fs.mkdtempSync(os.tmpdir() + '/exvius-builder-');
fs.mkdirSync(folder + '/units');
for (const [name, value] of Object.entries(files)) { const f = `${folder}/${name}.json`; fs.writeFileSync(f, JSON.stringify(value)); fs.utimesSync(f, 1e9, 1e9); }
fs.mkdirSync(folder + '/icons');
for (const [name, f] of Object.entries(icons)) { fs.copyFileSync(`${site}/public/img/icons/${f}`, `${folder}/icons/${name}`); fs.utimesSync(`${folder}/icons/${name}`, 1e9, 1e9); }
fs.rmSync(out + '/data.zip', { force: true });
execFileSync('zip', ['-q', '-9', '-X', '-r', out + '/data.zip', '.'], { cwd: folder });
fs.rmSync(folder, { recursive: true });
console.log(Object.keys(ids.units).length, 'units,', items.length, 'items,', ids.japan.length, 'of them only in Japan');
