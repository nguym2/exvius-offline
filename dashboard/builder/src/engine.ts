// The builder, encyclopedia and unit search of FFBE Equip Reborn without its pages. make.mjs bundles it to ../engine.js for friends.html.
import type { BuildItem, Formula } from 'site/core/builder/build-types';
import { DataStorage } from 'site/core/builder/data-storage';
import { EnemyStats } from 'site/core/builder/enemy-stats';
import { applyEnhancements } from 'site/core/builder/item-combination';
import { getEsperItem } from 'site/core/builder/item-conditions';
import { leaderBoost } from 'site/core/builder/leader-skill';
import { MATERIA_SLOTS, VISION_CARD_SLOT } from 'site/core/builder/slots';
import { addInvolvedStats } from 'site/core/builder/involved-stats';
import { UnitBuild } from 'site/core/builder/unit-build';
import { chainFamilySkillName } from 'site/core/constants/game-ids';
import { ailmentList, baseStats, elementList, killerList, racialMitigationList } from 'site/core/constants/base-lists';
import { itemEnhancementLabels } from 'site/core/constants/item-enhancement-labels';
import { itemEnhancementBySkillId, skillIdByItemEnhancement } from 'site/core/constants/item-enhancement-skills';
import { typeList, weaponList } from 'site/core/constants/item-types';
import { series } from 'site/core/constants/series';
import { UNIT_POTS } from 'site/core/constants/stat-values';
import { is7StarOrNV, maxLevelByRarity } from 'site/core/constants/unit-restrictions';
import { goalOptions, defaultMonsterAttackFormula, multicastChoices, multicastEffect, resolveGoal } from 'site/app/features/builder/shared/goal';
import { OptimizerRunner } from 'site/app/features/builder/shared/optimizer-runner';
import { matchedValues, whereFound } from 'site/app/features/unit-search/matched-values';
import { defaultState, filterUnits, learnedSkills, skillsToDisplay, sortResults, type CriteriaKey, type SkillUnit } from 'site/app/features/unit-search/unit-search-model';
import { buildSearchString, filterItems, sortItems, type Item } from 'site/app/game/helpers/item';
import { itemEffects, type EffectPart } from 'site/app/game/helpers/item-effects';
import { cardsAsItems } from 'site/app/game/helpers/vision-cards';
import { STRINGS } from 'site/app/strings/en';

type Any = any;
// the same starting point as the site's page (unit-loader.ts): top level, over level, EX awakening and pots
const topLevel = (u: Any): number => (u.nvPlus ? 130 : Number(u.max_rarity) <= 6 ? (maxLevelByRarity as Any)[u.max_rarity] : 120);
const MAX_POTS = 1.5;
type Get = (name: string) => Promise<Any>;
let get: Get, ids: Any, names: Any, items: Any[], espers: Any[], leaders: Any, loading: Promise<void> | undefined;
const units = new Map<string, Any>(), gameUnit: Record<string, string> = {};

/** `get` reads one of the files of data.zip. */
export function load(read: Get): Promise<void> {
  get = read;
  return (loading ??= (async () => {
    const [data, cards, e, l, i, n] = await Promise.all(['items', 'cards', 'espers', 'leaders', 'ids', 'names'].map(get));
    [espers, leaders, ids, names] = [e, l, i, n];
    items = [...data, ...cardsAsItems(cards)];
    const copies = (story: boolean) => Object.entries<string>(ids.units).filter(([game]) => /^8[02]0/.test(game) === story); // second versions of a unit: the story's Rain, Japan's Duran
    const list = [...copies(true), ...copies(false)];
    for (const [game, site] of [...list].reverse()) gameUnit[site.replace(/-(NV|\d)$/, '')] = game;
    for (const [game, site] of list) if (!/-(NV|\d)$/.test(site)) gameUnit[site] = game; // the highest rank of a unit
  })().catch((error) => { loading = undefined; throw error; }));
}

/** Whether the site has this unit of the game; of some, the game also holds a rank that never came out. */
export const hasUnit = (id: string): boolean => id in ids.units;
/** The same for all ranks of a unit. */
export const family = (id: string): string | undefined => ids.units[id]?.replace(/-(NV|\d)$/, '');

const plainId = (item: Any): string => (item.type === 'visionCard' ? String(item.id).split('-')[0] : String(item.id));
/** The id our game has for an item of the site. */
const gameId = (item: Any): string => ids.items[plainId(item)] ?? plainId(item);

// --- One unit ---

export interface Loaded { data: Any; skills: SkillUnit; }

/** A unit of the game at its top, as the Builder page opens it. `shift`: its Brave Shift form. Null: the site does not know it. */
export async function unit(id: string | number, shift = false): Promise<Loaded | null> {
  const site = ids.units[id];
  if (!site) return null;
  const [, main, rank] = /^(.*?)(?:-(NV|\d))?$/.exec(site)!;
  let file = await unitFile(main);
  if (shift) { if (!file.data.braveShift) return null; file = await unitFile(file.data.braveShift); }
  let data = structuredClone(file.data), skills = file.skills as SkillUnit;
  if (/^\d$/.test(rank ?? '')) data = { ...structuredClone(file.data[`${rank}_form`]), max_rarity: rank };
  if (rank === 'NV') data.nvPlus = false;
  data.enhancementLevels = [];
  (data.enhancements ?? []).forEach((e: Any, i: number) => { data.enhancementLevels[i] = e.levels.length - 1; });
  for (let i = data.enhancements?.length ?? 0; i--;) data.skills = data.skills.concat(data.enhancements[i].levels.at(-1));
  if (!data.equip.includes('visionCard') && data['6_form']) data.equip.push('visionCard');
  if (rank !== undefined && rank !== 'NV' || Number(data.max_rarity) <= 6)
    skills = { ...skills, lb: data.lb ?? skills.lb, ...learnedSkills(skills, Number(data.max_rarity), topLevel(data)) };
  return { data, skills };
}
async function unitFile(id: string): Promise<Any> {
  if (!units.has(id)) units.set(id, await get('units/' + id));
  return units.get(id);
}

/** What Auto build can aim for, in the order of the site's list. */
export const goals = (u: Loaded) => goalOptions(u.skills, topLevel(u.data)).map(({ value, label, disabled, kind, note }) => ({ value, label, disabled, kind, note }));
export const usualGoal = (u: Loaded): string => {
  const roles = (u.data.roles ?? []) as string[], first = roles.find((r) => r in USUAL);
  return first ? USUAL[first] : 'physicaleHp';
};
const USUAL: Record<string, string> = { physicalAttacker: 'physicalDamage', magicalAttacker: 'magicalDamage', healer: 'heal', physicalTank: 'physicaleHp', magicalTank: 'magicaleHp' };
/** For a skill that casts others: how many, and which. */
export function casts(u: Loaded, goal: string): { times: number; choices: { value: string; label: string }[] } | null {
  if (!goal.startsWith('MULTICAST_')) return null;
  const id = goal.slice(10), skill = [...u.skills.actives, ...u.skills.passives].find((s) => String(s.id) === id)!;
  return { times: multicastEffect(skill)!.time, choices: multicastChoices(u.skills, id).map((s) => ({ value: 'SKILL_' + s.id, label: s.name })) };
}

// --- Auto build ---

export interface Options {
  goal: string;
  casts?: string[];
  /** also use what only the Japanese version has */
  jp?: boolean;
  /** the ids of what our game has; without it, everything the site has (to compare with it) */
  known?: Set<string>;
  cores?: number;
  /** what the other form of the unit has, which both share: a vision card (game id) and an esper (name) */
  card?: string;
  esper?: string;
  /** the abilities that Steel Castle Melfikya can add to a weapon: every weapon then has the best three for the goal, each once, as on the site */
  castle?: Castle;
}
export interface Castle { abilities: Record<string, { any: boolean; /** of weapons that can have it, numbered as in weaponList from 1 */ types?: string[]; adds: Any }>; only: Record<string, string[]>; }
export interface Built { /** of the two hands */ castle: string[][]; equipment: number[]; abilities: number[]; card: string; esper: string; value: number; names: string[]; builds: number; }

const isJapan = (x: Any): boolean => x.server === 'JP';
let running: OptimizerRunner | null = null;
export const cores = OptimizerRunner.defaultWorkerCount;

export function prepare(u: Loaded, options: Options) {
  const { data } = u;
  const build = new UnitBuild();
  build.monsterAttackFormula = defaultMonsterAttackFormula;
  build.setUnit(data);
  const closed = { name: 'Unavailable', type: 'unavailable', placeHolder: true } as Any;
  if (data.materiaSlots !== undefined) for (const slot of MATERIA_SLOTS.slice(data.materiaSlots)) build.fixItem(closed, slot);
  if (!data.equip.includes('visionCard')) build.fixItem(closed, VISION_CARD_SLOT);
  build.level = topLevel(data);
  build.overLevel = is7StarOrNV(data) ? 10 : 0;
  if (data.max_rarity === 'NV' && !data.sevenStarForm) build.setExAwakeningLevel(data.exAwakening?.length ?? 3);
  const base: Any = { lbFillRate: { total: 0, buff: 0 }, mitigation: { physical: 0, magical: 0, global: 0 }, drawAttacks: 0, lbDamage: 0, currentStack: 0, killerBuffs: [], elementBuffs: {} };
  for (const stat of baseStats) {
    const own = build.getStat(stat), pots = Math.floor((UNIT_POTS as Any)[stat] * MAX_POTS);
    base[stat] = { base: own, pots, total: own + pots, buff: 0 };
  }
  build.baseValues = base;
  build.innateElements = [...(build.innateElements ?? [])];
  build.leaderBoost = leaderBoost(leaders[data.leaderSkill], data.categories, false); // the unit leads its own team, as on the site
  const goal = resolveGoal(options.goal, u.skills, options.casts ?? Array(9).fill(casts(u, options.goal)?.choices[0]?.value));
  if (!goal?.formula) throw new Error('this goal cannot be computed');
  build.goal = goal.goal;
  build.formula = goal.formula as Formula;
  build.involvedStats = [];
  addInvolvedStats(build.formula, build);
  // how much an ability helps the goal: the percentages of the stats it depends on
  const helps = ({ adds }: Any) => (build.involvedStats as string[]).reduce((n, s) => n + (s === 'lbDamage' ? adds.lbDamage ?? 0 : (adds[s + '%'] ?? 0) + ['singleWielding', 'singleWieldingOneHanded', 'dualWielding', 'oneWeaponMastery'].reduce((m, k) => m + (adds[k]?.[s] ?? 0), 0)), 0);
  const castle = options.castle, enchantments: Any = Object.fromEntries(Object.entries(castle?.abilities ?? {}).map(([id, a]) => [id, { enchant: a.adds }]));
  const rank = (list: string[]) => list.map((id) => [id, helps(castle!.abilities[id])] as const).filter(([, n]) => n > 0).sort((a, b) => b[1] - a[1]).map(([id]) => +id);
  const byType: Record<string, number[]> = {};
  const general = (type: string) => byType[type] ??= rank(Object.entries(castle?.abilities ?? {}).filter(([, a]) => a.any || a.types?.includes(String((weaponList as string[]).indexOf(type) + 1))).map(([id]) => id)).slice(0, 3);
  const enhance = (item: Any): number[] => { const own = castle?.only[gameId(item)]; return own ? rank([...own, ...general(item.type).map(String)]).slice(0, 3) : general(item.type); };
  const { known } = options;
  const usable = items.filter((i) => (options.jp || !isJapan(i) || (i.type === 'visionCard' && gameId(i) === options.card)) && (!known || (!i.exAbility && known.has(gameId(i)))) && (!options.card || i.type !== 'visionCard' || gameId(i) === options.card));
  const storage = new DataStorage({ currentBuild: () => build, ownedUnits: () => null, itemEnchantments: () => enchantments, allBuilds: () => null });
  if (castle) {
    const add = storage.prepareItem;
    storage.prepareItem = function (this: Any, item: Any, ...rest: Any[]) { return (add as Any).call(this, (weaponList as string[]).includes(item.type) && enhance(item).length ? applyEnhancements(item, enhance(item), enchantments) : item, ...rest); } as Any;
  }
  storage.setData(structuredClone(usable) as BuildItem[]);
  storage.calculateAlreadyUsedItems([build], 0);
  storage.itemsToInclude = [];
  const some: Any = {};
  for (const e of espers) if (options.esper ? e.name === options.esper : options.jp || !e.jpOnly) some[e.id] = getEsperItem(!options.jp && e.global ? { id: e.id, name: e.name, ...e.global } : e);
  const zero = (list: string[]) => Object.fromEntries(list.map((x) => [x, 0])), stats = ['atk', 'def', 'mag', 'spr'], all = { atk: true, def: true, mag: true, spr: true };
  const enemyStats = new EnemyStats([], 100, 100, 100, 100, zero(elementList), zero(stats) as Any, zero(stats) as Any, all, zero(elementList), defaultMonsterAttackFormula, { physical: 0, magical: 0 });
  return { build, storage, espers: some, enemyStats, enchantments, enhance };
}

/** The best gear for a goal. `progress` gets a percentage. Resolves with null when it was stopped before it found anything. */
export function autoBuild(u: Loaded, options: Options, progress: (percent: number) => void = () => {}): Promise<Built | null> {
  const { build, storage, espers, enemyStats, enchantments, enhance } = prepare(u, options);
  return new Promise((resolve, reject) => {
    const runner = (running = new OptimizerRunner(storage));
    let settled = false;
    const end = (error?: Error) => {
      if (settled) return;
      settled = true; clearInterval(timer); running = null;
      const value = (build.buildValue as Any)?.avg as number, found = build.build;
      const builds = runner.builds();
      (runner as Any).terminate();
      if (error) return reject(error);
      if (!found?.some((i) => i && !i.placeHolder) || value === undefined) return resolve(null);
      const id = (slot: number) => { const i = found[slot] as Any; return i && !i.placeHolder && i.id ? gameId(i) : ''; };
      resolve({ castle: [0, 1].map((s) => ((weaponList as string[]).includes((found[s] as Any)?.type) ? enhance(found[s]).map(String) : [])), equipment: [0, 1, 2, 3, 4, 5].map((s) => +id(s)), abilities: [6, 7, 8, 9].map((s) => +id(s)), card: id(10), esper: (found[11] as Any)?.name ?? '', value, builds,
        names: found.slice(0, 13).map((i) => (i as Any)?.name ?? '') });
    };
    const timer = setInterval(() => { progress(runner.progress()); if (!runner.running()) end(); }, 100);
    try {
      runner.init(options.cores || cores(), enchantments);
      for (const w of (runner as Any).workers as Worker[]) w.onerror = (e) => end(new Error(e.message || 'the search could not start'));
      runner.run(build, { forceDoubleHand: false, forceDualWield: false, tryEquipSources: false, forceTmrAbility: false, espers, enemyStats, monsterAttackFormula: defaultMonsterAttackFormula, goalVariation: 'avg', reduceOvercapStat: null },
        { onBetter() {}, onDone() {}, onNoCombination: () => end(new Error('this unit cannot wear anything that fits')), onConditionNotMet() {}, onWeaponsSwitched() {} }, ['409009000']);
    } catch (e) { end(e as Error); }
  });
}
export const stop = (): void => running?.stop();

// --- Text made with "Share this build > Text" ---

/** The ids of our game for what the site calls the enhancements of a weapon. */
function enhancements(text: string, item: string): string[] {
  const labels = itemEnhancementLabels as Any, out: string[] = [], own = labels.special_1[item];
  if (own && text.includes(own)) { out.push((skillIdByItemEnhancement.special_1 as Any)[item]); text = text.replace(own, ''); }
  const all: Record<string, string> = { 'ATK +40%': '410240', 'HP +40%': '410040', 'MP +40%': '410140' }; // the site has other ids for these
  for (const r of Object.values(labels.rares) as Any[]) all[r.name] ??= String(r.id);
  for (const [id, key] of Object.entries(itemEnhancementBySkillId)) if (key !== 'special_1') all[labels[key]] = id;
  return [...out, ...text.split(', ').map((x) => all[x.trim()])].filter(Boolean);
}
/** Every build in the text: ids of our game, and the names of what it does not have. */
export function fromText(text: string): { unit: string; shift: boolean; equipment: number[]; abilities: number[]; castle: string[][]; card: string; esper: string; missing: string[] }[] {
  const s = STRINGS.slots, label = [s.rightHand, s.leftHand, s.head, s.body, s.accessory + ' 1', s.accessory + ' 2', s.materia + ' 1', s.materia + ' 2', s.materia + ' 3', s.materia + ' 4', s.visionCard, s.esper];
  const out: ReturnType<typeof fromText> = [];
  let now: (typeof out)[0] | undefined;
  for (const line of text.split(/\r?\n/)) {
    const head = /^\s*(.+?) (NV|\d)★\s*$/.exec(line);
    if (head) {
      const id = Object.keys(names).find((i) => names[i].name === head[1]);
      const from = id && names[id].braveShifted, game = id && gameUnit[from || id];
      if (!game) throw new Error(`${head[1]} is not in this game`);
      out.push((now = { unit: game, shift: !!from, equipment: [0, 0, 0, 0, 0, 0], abilities: [0, 0, 0, 0], castle: [[], []], card: '', esper: '', missing: [] }));
      continue;
    }
    const slot = label.findIndex((l) => line.trimStart().startsWith(l + ':'));
    if (slot < 0 || !now) continue;
    const rest = line.trimStart().slice(label[slot].length + 1).trim();
    // the stats follow the name, so the longest name that fits is the one
    const fits = (n: string) => rest === n || rest.startsWith(n + ' ');
    if (slot === 11) { now.esper = espers.map((e) => e.name).filter(fits).sort((a, b) => b.length - a.length)[0] ?? ''; continue; }
    const kind = (i: Any) => (slot > 9 ? i.type === 'visionCard' : slot > 5 ? i.type === 'materia' : i.type !== 'materia' && i.type !== 'visionCard');
    const all = items.filter((i) => kind(i) && fits(i.name)), longest = Math.max(0, ...all.map((i) => i.name.length)), same = all.filter((i) => i.name.length === longest);
    if (!same.length) { now.missing.push(rest); continue; }
    // several items can share a name: the stats written behind it tell them apart
    const written = rest.slice(longest), hits = (i: Any) => baseStats.filter((b) => i[b] && written.includes(`${b.toUpperCase()}+${i[b]}`)).length - baseStats.filter((b) => i[b] && !written.includes(b.toUpperCase() + '+')).length;
    const id = gameId(same.reduce((a, b) => (hits(b) > hits(a) ? b : a)));
    if (slot < 2) now.castle[slot] = enhancements(/\(IW :(.*)\)\s*$/.exec(rest)?.[1] ?? '', String(plainId(same[0])));
    if (slot === 10) now.card = id; else if (slot > 5) now.abilities[slot - 6] = +id; else now.equipment[slot] = +id;
  }
  if (!out.length) throw new Error('no build found in this text');
  return out;
}

// --- What the two searches can filter by, drawn by friends.html ---

type Pair = [value: string, label: string];
export interface Row { key: string; label?: string; /** the folder of the pictures; none: words */ icon?: string; values: Pair[]; }
export interface Panel {
  tab: string; title: string; rows: Row[];
  /** one choice at most */ one?: boolean;
  /** buttons that choose several at once */ quick?: [string, string[]][];
  /** under the choices, once there is one: where to look, for whom, the least amount (its step), one or all of them, how many casts */
  from?: Pair[]; areas?: Pair[]; least?: number; match?: boolean; casts?: boolean;
}
/** What was chosen: `on` by row, the rest by the first row of the panel. */
export interface Query { text: string; jp: boolean; on: Record<string, string[]>; set: Record<string, { from?: string[]; areas?: string[]; least?: number; all?: boolean; casts?: number; early?: boolean }>; }

const label = (s: string): string => {
  const w = s.replace(/^break_(\w+)/, '$1 break').replace(/([A-Z])/g, ' $1').toLowerCase();
  return /^(hp|mp|atk|def|mag|spr)\b/.test(w) ? w.replace(/^\w+/, (x) => x.toUpperCase()) : w[0].toUpperCase() + w.slice(1);
};
const pairs = (list: readonly string[], end = ''): Pair[] => list.map((v) => [v, label(v) + end]);
const versions: Panel = { tab: 'Main', title: 'Game version', rows: [{ key: 'versions', values: [['GL', 'Global'], ['JP', 'Japan'], ['Offline', 'Exvius Offline']] }] };
const armors = typeList.filter((t) => !weaponList.includes(t) && !['accessory', 'materia', 'visionCard'].includes(t));
const A: Pair = ['actives', 'Abilities'], P: Pair = ['passives', 'Passives'], L: Pair = ['lb', 'Limit burst'], C: Pair = ['counter', 'Counters'], areas: Pair[] = [['SELF', 'Self'], ['ST', 'One target'], ['AOE', 'All']];
const stars = (list: string): Pair[] => list.split(' ').map((r) => [r, r.startsWith('NV') ? r : r + '★']);
const breaks = ['atk', 'def', 'mag', 'spr'];

export const unitPanels: Panel[] = [
  { tab: 'Unit', title: 'Rarity', rows: [{ key: 'base', label: 'Base', values: stars('1 2 3 4 5 NV') }, { key: 'max', label: 'Highest', values: stars('2 3 4 5 6 7 NV NV+') }] },
  { tab: 'Unit', title: 'Role', rows: [{ key: 'roles', icon: 'role', values: pairs(['physicalAttacker', 'magicalAttacker', 'support', 'debuffer', 'healer', 'physicalTank', 'magicalTank']) }] },
  { tab: 'Unit', title: 'Chain family', one: true, casts: true, from: [A, L], areas: areas.slice(1), rows: [{ key: 'chain', icon: 'chain', values: [...Object.entries(chainFamilySkillName).sort(([a], [b]) => (a < b ? -1 : 1)).map(([k, n]): Pair => [k, `${k}: ${n}`]), ['chainTag', 'Chains with itself']] }] },
  { tab: 'Unit', title: 'Equipment types', rows: [{ key: 'equip', icon: 'equipment', values: pairs([...weaponList, ...armors]) }] },
  { tab: 'Unit', title: 'Game series', rows: [{ key: 'series', values: Object.entries(series).map(([n, ids]) => [String(ids), n]) }] },
  { ...versions, tab: 'Unit' },
  { tab: 'Buffs', title: 'Stat buffs', from: [A, L, C], areas, least: 5, rows: [{ key: 'buffs', icon: 'stat', values: pairs(breaks) }] },
  { tab: 'Buffs', title: 'Morale', from: [P, A, L], least: 50, rows: [{ key: 'morale', values: [['moraleFill', 'Raises morale']] }] },
  { tab: 'Buffs', title: 'Physical element damage', from: [A, L, C], areas, least: 5, rows: [{ key: 'physicalElementDamageBoosts', icon: 'element', values: pairs(elementList) }] },
  { tab: 'Buffs', title: 'Magical element damage', from: [A, L, C], areas, least: 5, rows: [{ key: 'magicalElementDamageBoosts', icon: 'element', values: pairs(elementList) }] },
  { tab: 'Buffs', title: 'Adds an element to attacks', from: [A, L], areas, rows: [{ key: 'imbues', icon: 'element', values: pairs(elementList) }] },
  { tab: 'Buffs', title: 'Killers', from: [P, A, L], areas, least: 5, rows: [{ key: 'physicalKillers', label: 'Physical', icon: 'physical', values: pairs(killerList) }, { key: 'magicalKillers', label: 'Magical', icon: 'magical', values: pairs(killerList) }] },
  { tab: 'Debuffs', title: 'Breaks', from: [A, L, C], areas, least: 1, rows: [{ key: 'breaks', icon: 'break', values: pairs(breaks, ' break') }] },
  { tab: 'Debuffs', title: 'Imperils', from: [A, L, C], areas, least: 5, rows: [{ key: 'imperils', icon: 'element', values: pairs(elementList) }] },
  { tab: 'Debuffs', title: 'Weapon imperils', from: [A, L, C], areas, least: 5, rows: [{ key: 'weaponImperils', icon: 'equipment', values: pairs(weaponList) }] },
  { tab: 'Defense', title: 'Tank abilities', from: [P, A, L], rows: [{ key: 'tankAbilities', icon: 'tank', values: [['drawAttacks', 'Draws attacks'], ['stCover', 'Covers one ally'], ['physicalAoeCover', 'Covers all from physical attacks'], ['magicalAoeCover', 'Covers all from magical attacks']] }] },
  { tab: 'Defense', title: 'Less damage', from: [P, A, L], areas, least: 5, rows: [{ key: 'mitigation', icon: 'tank', values: [['globalMitigation', 'All damage'], ['magicalMitigation', 'Magical damage'], ['physicalMitigation', 'Physical damage'], ['mirage', 'Mirage']] }] },
  { tab: 'Defense', title: 'Element resistance', from: [P, A, L, C], areas, least: 5, rows: [{ key: 'elements', icon: 'element', values: pairs(elementList) }] },
  { tab: 'Defense', title: 'Ailment and break resistance', from: [P, A, L, C], areas, rows: [{ key: 'ailments', icon: 'ailment', values: pairs([...ailmentList, ...breaks.map((b) => 'break_' + b)]) }] },
  { tab: 'Defense', title: 'Less damage from a race', from: [A, L], areas, least: 5, rows: [{ key: 'racialMitigations', values: pairs(racialMitigationList) }] },
];

export const itemPanels: Panel[] = [
  { tab: 'Item', title: 'Types', quick: [['All weapons', weaponList], ['All armor', armors]], rows: [{ key: 'types', icon: 'equipment', values: typeList.map((t): Pair => [t, t === 'materia' ? 'Ability' : label(t)]) }] },
  { tab: 'Item', title: 'Leave out items from', rows: [{ key: 'access', icon: 'access', values: [['shop', 'Town shops'], ['chest/quest', 'Story chests and quests'], ['key', 'Vaults'], ['colosseum', 'The colosseum'], ['TMR-1*/TMR-2*', 'Trust rewards of 1★ and 2★ units'], ['TMR-3*/TMR-4*', 'Trust rewards of 3★ and 4★ units'], ['TMR-5*', 'Trust rewards of 5★ and NV units'], ['STMR', 'Super trust rewards'], ['event', 'Events'], ['recipe', 'Recipes'], ['trophy', 'Trophies'], ['chocobo', 'Chocobos'], ['trial', 'Trials'], ['premium', 'Paid bundles'], ['darkVision', 'Dark Visions']] }] },
  { ...versions, tab: 'Item' },
  { tab: 'Stats', title: 'Has, with the highest first', one: true, rows: [{ key: 'stat', icon: 'sort', values: [...pairs(baseStats), ['evade', 'Evade'], ['inflict', 'Inflicts an ailment or killer'], ['resist', 'Resists']] }] },
  { tab: 'Stats', title: 'Also has', rows: [{ key: 'more', values: [...pairs(baseStats), ['oneHanded', 'One-handed'], ['twoHanded', 'Two-handed'], ['lbDamage', 'Limit burst damage'], ['evoMag', 'Evoke MAG'], ['evokeDamageBoost', 'Evoke damage'], ['accuracy', 'Accuracy'], ['morale', 'Morale']] }] },
  { tab: 'Effects', title: 'Elements', match: true, least: 10, from: [['imbue', 'Weapon element'], ['resist', 'Resistance']], rows: [{ key: 'elements', icon: 'element', values: [...pairs(elementList), ['noElement', 'No element']] }] },
  { tab: 'Effects', title: 'Ailments', match: true, least: 10, from: [['inflict', 'Inflicts'], ['resist', 'Resists']], rows: [{ key: 'ailments', icon: 'ailment', values: pairs(ailmentList) }] },
  { tab: 'Effects', title: 'Killers', match: true, least: 10, rows: [{ key: 'physicalKillers', label: 'Physical', icon: 'physical', values: pairs(killerList) }, { key: 'magicalKillers', label: 'Magical', icon: 'magical', values: pairs(killerList) }] },
];

// --- Encyclopedia ---

let shelf: Any[] | undefined;
/** The ids of the items of our game that match, each once, the best first. */
export function findItems(q: Query, known: Set<string>): string[] {
  shelf ??= items.filter((i) => i.type !== 'visionCard' || i.level === i.levels.length);
  if (q.text) for (const i of shelf) i.searchString ??= buildSearchString(i, names); // written once, on the first search
  const { on, set } = q, jp = q.jp || on.versions?.includes('JP');
  const query = { text: q.text, types: on.types, versions: on.versions, accessToRemove: on.access, stat: on.stat?.[0], additionalStats: on.more, physicalKillers: on.physicalKillers, magicalKillers: on.magicalKillers, killersMin: set.physicalKillers?.least, killersAnd: set.physicalKillers?.all,
    elements: on.elements, elementsFrom: set.elements?.from, elementsMin: set.elements?.least, elementsAnd: set.elements?.all, ailments: on.ailments, ailmentsFrom: set.ailments?.from, ailmentsMin: set.ailments?.least, ailmentsAnd: set.ailments?.all };
  const seen = new Set<string>();
  for (const item of sortItems(filterItems(shelf, query, { percentageStat: false, staticStats: true })) as Any[]) {
    const id = gameId(item);
    if (seen.has(id) || !known.has(id) || (!jp && isJapan(item))) continue;
    seen.add(id);
  }
  return [...seen];
}
const words = (s: string): string => s.replace(/([a-z])([A-Z])/g, '$1 $2').toLowerCase();
const plain = (p: EffectPart): string => p.type === 'text' ? p.text : p.type === 'equipment' ? words(p.name) : p.type === 'upper' ? p.text.toUpperCase() : p.type === 'skill' ? `${p.name}: ${p.description}` : p.text.replace(/\[([^\]|]*)\|[^\]]*\]/g, '$1');
const amounts = (of: Any, sign = '+', end = ''): string => baseStats.filter((s) => of?.[s]).map((s) => `${s.toUpperCase()}${sign}${of[s]}${end}`).join(', ');
const nameOf = (id: string): string => names[id]?.name ?? items.find((i) => plainId(i) === id)?.name ?? words(String(id));
/** An item in words: what it does, who can use it, where it comes from. */
function describe(item: Any): { does: string[]; limits: string[]; from: string[] } {
  const percents = baseStats.filter((s) => item[s + '%']).map((s) => `${s.toUpperCase()}+${item[s + '%']}%`).join(', ');
  const does = [amounts(item), percents, item.staticStats && `Total ${amounts(item.staticStats)}`, ...itemEffects(item).map((e) => {
    if (e.kind === 'elements') return `Element: ${e.elements.join(', ')}`;
    if (e.kind === 'inflict') return `Inflicts ${e.entries.map((r) => `${r.name} ${r.percent}%`).join(', ')}`;
    if (e.kind === 'resist') return `Resists ${e.entries.map((r) => `${r.name} ${r.percent}%`).join(', ')}`;
    if (e.kind === 'killers') return `Killers: ${e.killers.map((k) => `${k.name} ${[k.physical && `${k.physical}% physical`, k.magical && `${k.magical}% magical`].filter(Boolean).join(', ')}`).join('; ')}`;
    if (e.kind === 'conditional') return `${e.stats} with ${words(e.equipment)}`;
    return e.parts.map(plain).join('');
  })];
  for (const c of item.conditional ?? []) if (c.equipedConditions) does.push(`With ${c.equipedConditions.flat().map(nameOf).join(' or ')}: ${[amounts(c), baseStats.filter((s) => c[s + '%']).map((s) => `${s.toUpperCase()}+${c[s + '%']}%`).join(', '), ...itemEffects({ ...c, type: item.type } as Item).map((e) => (e.kind === 'line' ? e.parts.map(plain).join('') : e.kind === 'killers' ? e.killers.map((k) => `${k.name} killer ${k.physical || k.magical}%`).join(', ') : e.kind === 'resist' ? e.entries.map((r) => `${r.name} ${r.percent}%`).join(', ') : ''))].filter(Boolean).join(', ')}`);
  const list = (ids: Any): string => [...new Set([ids].flat().map(nameOf))].join(', ');
  const limits = [item.special?.includes('twoHanded') && 'Two-handed', item.special?.includes('notStackable') && 'Only one at a time', item.equipedConditions && `Works with ${item.equipedConditions.map((c: Any) => [c].flat().map(nameOf).join(' or ')).join(' and ')}`, item.exclusiveUnits && `Only for ${list(item.exclusiveUnits)}`, item.exclusiveSex && `Only for ${item.exclusiveSex} units`, item.exclusiveRoles && `Only for ${item.exclusiveRoles.map(words).join(', ')} units`];
  const from = [item.tmrUnit && `Trust reward of ${nameOf(item.tmrUnit)}`, item.stmrUnit && `Super trust reward of ${nameOf(item.stmrUnit)}`, ...(item.eventNames ?? []), !item.tmrUnit && !item.stmrUnit && item.access?.filter((a: string) => a !== 'unknown').map((a: string) => a.replace(/-/g, ' ').replace(/([a-z])([A-Z])/g, '$1 $2').replace('recipie', 'recipe').replace('recie', 'recipe')).join(', ')];
  return { does: does.filter(Boolean) as string[], limits: limits.filter(Boolean) as string[], from: from.filter(Boolean) as string[] };
}

/** What the site says of an item of our game; more than one part when it does something else with other gear. */
export const about = (id: string) => items.filter((i) => gameId(i) === id).map(describe).map((x) => ({ ...x, does: x.does.map((desc) => inWords({ desc })) }));

// --- Unit search ---

let searchUnits: Any[] | undefined, full: Record<string, Any>, multicast: Record<string, string[]>;
function stateOf({ text, on, set }: Query) {
  const state = defaultState(), some = (list?: string[]) => (list?.length ? list : undefined);
  Object.assign(state, { searchText: text.toLowerCase(), baseRarity: on.base ?? [], maxRarity: on.max ?? [], roles: on.roles ?? [], types: on.equip ?? [], series: on.series ?? [], versions: on.versions ?? [] });
  if (on.chain?.length) Object.assign(state.skillFilter, { chainFamily: on.chain[0], skillTypes: some(set.chain?.from) ?? state.skillFilter.skillTypes, targetAreaTypes: some(set.chain?.areas) ?? state.skillFilter.targetAreaTypes });
  for (const key of Object.keys(state.criteria) as CriteriaKey[]) if (on[key]?.length) {
    const c = state.criteria[key], own = set[key === 'magicalKillers' ? 'physicalKillers' : key] ?? {};
    Object.assign(c, { values: on[key], skillTypes: some(own.from) ?? c.skillTypes, targetAreaTypes: some(own.areas) ?? c.targetAreaTypes, threshold: own.least || null });
  }
  return state;
}
export interface Found { id: string; site: string; shift: boolean; name: string; roles: string[]; /** the amounts of the effects asked for */ has: { key: string; value: string; amount: number; where: string }[]; }
export async function findUnits(q: Query): Promise<Found[]> {
  if (!searchUnits) {
    const [list, texts, casts] = await Promise.all([get('search'), get('texts'), get('multicast')]);
    full = Object.fromEntries(Object.entries<Any>(names).map(([id, n]) => [id, { ...n, id, actives: [], passives: [], magics: [], searchString: texts[id] ?? '' }]));
    multicast = casts; searchUnits = list;
  }
  const state = stateOf(q), jp = q.jp || q.on.versions?.includes('JP'), { casts = 1, early = false } = q.set.chain ?? {};
  // who casts a family several times was found out by make.mjs, since it takes all skills of all units
  const many = q.on.chain?.length && casts > 1 ? new Set(multicast[`${q.on.chain[0]}:${casts}${early ? ':early' : ''}`] ?? []) : null;
  const found = filterUnits(state, { searchUnits: searchUnits!, units: full, released: full });
  return sortResults(found, state).flatMap(({ unit, searchData }: Any) => {
    const id = gameUnit[unit.braveShifted || unit.id];
    if (!id || (!jp && isJapan(unit)) || (many && !many.has(unit.id))) return [];
    return [{ id, site: unit.id, shift: !!unit.braveShifted, name: unit.name, roles: unit.roles ?? [], has: matchedValues(searchData, state).map((m) => ({ key: m.key, value: m.value, amount: m.amount, where: whereFound(m) })) }];
  });
}
const and = (list: string[]) => list.join(', ').replace(/, ([^,]*)$/, ' and $1');
/** What a skill does, in words: the site leaves some numbers of the game in. Their meaning is from the game's own texts of the skills that use them. */
export function inWords({ desc, effect }: Any): string {
  const removes = /^Remove effects ([\d, and]+) from (.*)$/s.exec(desc);
  if (removes) {
    const ids = removes[1].match(/\d+/g)!.map(Number), elements = elementList as string[], those = (from: number, list: string[]) => list.filter((_, i) => ids.includes(from + i));
    const parts = ([[1, ['ATK', 'DEF', 'MAG', 'SPR'], 'boosts to #'], [5, ['ATK', 'DEF', 'MAG', 'SPR'], 'reductions to #'], [9, elements, 'boosts to # resistance'], [17, elements, 'reductions to # resistance'], [27, elements, 'the # element added to physical attacks']] as [number, string[], string][])
      .flatMap(([from, list, words]) => { const some = those(from, list); return some.length ? [some.length === 8 ? words.replace('the # element', 'any element').replace('to #', 'to any') : words.replace('#', and(some))] : []; });
    if (ids.includes(25)) parts.push('cover effects');
    if (ids.includes(35)) parts.push('evasion effects');
    if (ids.some((i) => i === 26 || i > 35)) parts.push('another status effect'); // the game does not say which
    return `Remove ${parts.join(', and ')} from ${removes[2]}`;
  }
  const unknown = /^Unknown (?:active|passive) effect type '(\d+)'/.exec(desc)?.[1], damage = effect?.damage;
  if (unknown === '1024' && damage) return `Evocation damage (${and([damage.magCoef && `${damage.magCoef}x MAG`, damage.sprCoef && `${damage.sprCoef}x SPR`].filter(Boolean))} at 100% morale, more with higher morale${damage.elements?.length ? ', ' + and(damage.elements) : ''}) to ${effect.area === 'AOE' ? 'all enemies' : 'one enemy'}`;
  if (unknown) return { 104: 'After reviving, enable certain abilities', 106: 'Raise the damage limit of chains by 200% when armed with two one-handed weapons' }[unknown] ?? 'Another effect, which the data does not describe';
  return desc.replace('Intercept unknown damage', 'Intercept physical and magic damage')
    .replace(/(LB|ability) modifier of skill effect types? [\d, and]+ by/, (_: string, kind: string) => `damage modifier of certain ${kind === 'LB' ? 'LBs' : 'abilities'} by`)
    .replace(/ \[\(\d+\)(?: \/ \+\d+ \(\d+\))*\]/g, '').replace(/\s*\(\d{5,}(?:, ?\d{5,})*\)/g, ''); // the game's numbers of skills
}
/** The skills of a unit, those that match the search first. */
export async function skillsOf(site: string, q: Query): Promise<{ name: string; kind: string; lines: string[]; match: boolean }[]> {
  const { skills } = await unitFile(site), wanted = new Set(skillsToDisplay(skills, stateOf(q)).map(String));
  const lines = (effects: Any[]) => { const some = effects.filter((e) => e.desc).map(inWords), real = some.filter((t) => t !== 'No effect'); return real.length ? real : some; };
  const row = (kind: string) => (s: Any) => ({ name: s.name, kind, lines: lines(s.effects), match: wanted.has(String(s.id)) });
  return [{ name: skills.lb.name, kind: 'Limit burst', lines: lines(skills.lb.maxEffects), match: wanted.has('lb') }, ...skills.actives.map(row('Ability')), ...skills.magics.map(row('Magic')), ...skills.passives.map(row('Passive'))]
    .sort((a, b) => +b.match - +a.match);
}
