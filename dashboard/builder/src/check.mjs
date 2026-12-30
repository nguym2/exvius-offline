// node check.mjs: the engine reads a shared text, finds items and units, and offers the goals of a unit.
import assert from 'node:assert';
import { execFileSync } from 'node:child_process';
const zip = import.meta.dirname + '/../data.zip', E = await import('../engine.js');
await E.load(async (name) => JSON.parse(execFileSync('unzip', ['-p', zip, name + '.json'], { maxBuffer: 1e9 })));
const text = `Deity of War Taivas BS NV★  \nRight hand: Split Edge ATK+90  \nLeft hand: Dark Claymore++ ATK+295  \nHead: Ruler's Celestite Crown of Will+ ATK+140, DEF+60, MAG+140, SPR+60  \nBody: No Such Coat ATK+1  \nMateria 1: インファイトスタイル ATK+50%  \nMateria 2: Final Stand   \nMateria 4: Madeen Synergy ATK+60%, MAG+60%  \nVision Card: General Indomitable HP+100%, ATK+170, ATK+80%, DEF+170, DEF+80%  \nEsper: Asura HP+295, MP+355  \nTotal: HP:23375`;
const [b] = E.fromText(text + '\r\n\r\n' + text.replace(' BS', ''));
assert.deepEqual([b.unit, b.shift, b.equipment[1], b.equipment[2], b.abilities, b.card, b.esper, b.missing], ['100042407', true, 303010900, 1100000729, [504245469, 1500000275, 0, 504244616], '401011401', 'Asura', ['No Such Coat ATK+1']]);
assert(b.equipment[0] > 0 && E.fromText(text + '\n' + text.replace(' BS', ''))[1].shift === false);
assert.throws(() => E.fromText('hello'), /no build/);
const known = { has: () => true }, ask = (on = {}, set = {}, text = '', jp = false) => ({ text, jp, on, set });
const swords = E.findItems(ask({ types: ['greatSword'], stat: ['atk'] }), known), all = E.findItems(ask({ types: ['greatSword'], stat: ['atk'] }, {}, '', true), known);
assert(swords.length > 100 && all.length > swords.length && swords.every((i) => all.includes(i)) && all.length === new Set(all).size);
assert.equal(E.findItems(ask({ types: ['greatSword'], stat: ['atk'], versions: ['JP'] }), known).length, all.length - swords.length);
assert(E.about('303010900')[0].does[0] === 'ATK+295' && E.findItems(ask({}, {}, 'dark claymore++'), known).includes('303010900'));
const anyItem = E.findItems(ask(), known).length;
for (const p of E.itemPanels) for (const r of p.rows) for (const [v] of r.values) { const n = E.findItems(ask({ [r.key]: [v] }), known).length; assert(n > 0 && n < anyItem || v === 'Offline', `items: ${r.key} ${v} finds ${n}`); }
const strong = ask({ breaks: ['atk'] }, { breaks: { least: 85 } }), breaks = await E.findUnits(strong), anyone = await E.findUnits(ask());
assert(breaks.length > 5 && breaks.length < anyone.length / 3 && breaks.every((u) => u.has[0].amount >= 85) && (await E.findUnits(ask({}, {}, 'Taivas'))).some((u) => u.id === '100042407' && u.shift));
assert((await E.skillsOf(breaks[0].site, strong))[0].match);
const none = [];
for (const p of E.unitPanels) for (const r of p.rows) for (const [v] of r.values) { const n = (await E.findUnits(ask({ [r.key]: [v] }, {}, '', true))).length; assert(n < anyone.length * 2); if (!n) none.push(`${r.key} ${v}`); }
const chain = async (casts, early) => (await E.findUnits(ask({ chain: ['CWA'] }, { chain: { casts, early } }))).length;
assert(await chain(1) > await chain(3) && await chain(3) >= await chain(3, true) && await chain(3, true) > 0);
const taivas = await E.unit('100042407', true);
assert(E.goals(taivas).some((g) => g.label.startsWith('Lyskilde Raseri')) && E.casts(taivas, 'MULTICAST_1288030').times === 4 && E.usualGoal(taivas) === 'physicalDamage');
const base2 = (await E.findUnits(ask({ base: ['2'] }))).map((u) => u.id);
assert(base2.includes('100000106') && base2.includes('100000206') && !base2.some((id) => /^80/.test(id))); // not the story's copies
const castle = { abilities: { 1: { any: true, adds: { 'atk%': 40 } }, 2: { any: true, adds: { 'mag%': 40 } }, 3: { any: true, adds: { 'atk%': 20 } }, 4: { any: false, adds: { 'atk%': 30, dualWielding: { atk: 50 } } } }, only: { 303010900: ['4'] } };
const plain = E.prepare(taivas, { goal: 'physicalDamage' }), rich = E.prepare(taivas, { goal: 'physicalDamage', castle });
assert.deepEqual([rich.enhance({ id: '303010900' }), rich.enhance({ id: '1' }), plain.enhance({ id: '1' })], [[4, 1, 3], [1, 3], []]); // the best for ATK, its own ability first
assert.deepEqual(E.fromText(text.replace('ATK+90', 'ATK+90 (IW :ATK +40%, ATK +15%, Seal of Life and Power Lv. 4)'))[0].castle, [['410240', '410215', '450870'], []]);
assert((await E.unit('100000102')) && (await E.unit('100000106')) && (await E.unit('5')) === null);
console.log('ok:', all.length, 'great swords,', anyone.length, 'units,', breaks.length, 'with a strong ATK break');
if (none.length) console.log('no unit has:', none.join(', '));
