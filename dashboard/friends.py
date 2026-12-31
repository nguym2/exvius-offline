#!/usr/bin/env python3
"""Friend editor and top-up. Alone it opens a page in your browser for the owner of this Mac; play.py passes signed-in players' requests on to it.
Friends go to a player's data/my-friends.json or to everyone-friends.json; players.publish makes the game's list from them.
Lapis, items and gear go to a player's data/gifts, which the game empties into the in-game mail. Only castle() changes a save."""
import contextlib, fcntl, glob, gzip, http.server, json, os, pickle, plistlib, re, shutil, subprocess, sys, threading, time, urllib.parse, webbrowser, zipfile
from collections import Counter

HERE = os.path.dirname(os.path.abspath(__file__))
MAC = os.path.join(HERE, '../mac')
sys.path.append(MAC)
import art
import players as p

STATIC = os.path.join(HERE, '../game/static')
SLOTS = [('1',), ('1', '2'), ('3',), ('4',), ('5',), ('5',)]  # gear kinds allowed: weapon, weapon or shield, head, body, accessory, accessory


def rows(name):
    with open(os.path.join(STATIC, name + '.ndjson'), encoding='utf-8') as f:
        return [json.loads(line) for line in f if line.strip()]


def text(name):
    return {r['key'].rsplit('_', 1)[1]: r['v'][0] for r in rows('text_decoded/F_TEXT_' + name)}


def mst(name):
    return rows('mst_decoded/F_%s_MST' % name)


def items(condition):
    """The gear, abilities and cards of which one must be worn for a skill to work."""
    return [c.split(':')[1].split('@')[0] for c in condition.split(',')] if condition.startswith('6@') else []


def skills():
    """What the client's own equip rules and totals need from passive skills: {skill: {effect: [parameters, ...]}}."""
    return {r['Ga5V42LZ']: {**{k: [p for e, p in zip(r['2kq0BpnD'].split('@'), r['Ha9G5sCS'].split('@')) if e == k] for k in ('5', '10003', '13', '14', '69', '70', '2', '3', '11', '55', '75', '76', '105', '1', '6', '19', '74', '89', '99', '10004')},
                            'needs': items(r['t5Q4wZ7v']), 'for': r['6p90IFnC'], 'stacks': r['z1q8AIXD'] == '1'}
            for r in mst('ABILITY') if r['KosY4a18'] == '1'}  # 2 is a skill used in battle, where the same numbers mean something else


def dual(ids, passive):
    """The weapon types that may be held in pairs, one list for each skill: both weapons must be covered by the same one."""
    return [[str(n) for n in range(1, 17)] if p in ('', 'none') else p.split(',') for i in ids.split(',') if i in passive for p in passive[i]['14']]


def extras(r, passive):
    """What a piece of gear or an ability changes about what else can be equipped, and short names players search for."""
    has = [passive[i] for i in r['t42Xb3jV'].split(',') if i in passive]
    single = [p.split(',') for s in has for k in ('13', '70', '10003') for p in s[k]]
    return {'dual': dual(r['t42Xb3jV'], passive), 'adds': [t for s in has for p in s['5'] for t in p.split(',')],
            'tags': ['Two-handed'] * (r.get('znGsI4f8') == '1' and r.get('fUnkv59o') == '1') + ['Dual Wield'] * any(s['14'] for s in has) + ['TDW'] * any(s['69'] for s in has)
            + ['TDH'] * any(len(p) == 3 and p[2] == '2' for p in single) + ['Doublehand'] * any(len(p) != 3 or p[2] != '2' for p in single)}


def learning():
    """The skills units learn: {series: [(rarity, Neo Vision only, level, skill), ...]}. Those that need EX awakening count, as saved friends have it; those of a sublimated unit do not. Abilities are fully awakened, as friends have them."""
    out, best = {}, p.awakenings()
    for r in mst('UNIT_SERIES_LV_ACQUIRE'):
        if r['59kRbpKz'] != '1':
            out.setdefault(r['woghJa61'], []).extend((int(r['2EusAP6T']), r['5Mgpv8hJ'] != '0', int(r['7wV3QZ80']), best.get(r['woghJa61'], {}).get(i, i), int(r['f8vk4JrD'])) for i in r['1Zsh27mS'].split(',') if i)
    return out


def knows(r, learned):
    """[level, skill, EX awakening] of everything this unit learns by itself, and what it takes."""
    return [[level, i, ex] for rarity, nv, level, i, ex in learned.get(r['woghJa61'], []) if rarity <= int(r['9fW0TePj']) and (not nv or r['5Mgpv8hJ'] != '0')]


def strength(u, unit, card, skills, all_gear, ex):
    """HP MP ATK DEF MAG SPR before battle."""
    hands, gear = [all_gear[str(i)] for i in u['equipment'][:2] if i], [all_gear[str(i)] for i in u['equipment'] if i]
    single = hands[0] if len(hands) == 1 and hands[0]['weapon'] else None  # held in both hands
    armed, types = sum(g['weapon'] for g in hands), [g['type'] for g in gear]
    grip = single and any(s['13'] or s['70'] for s in skills)
    fits = lambda g, mode: mode == 0 or g['heavy'] or mode == 2 and bool(grip)
    share = unit['grown'][min(u['level'], len(unit['grown'])) - 1]
    base = [low + (high - low) * share // 100 + (card['stats'][i] if card else 0) + (unit['ex'][1][i] if ex else 0) for i, (low, high) in enumerate(unit['stats'])]
    percent, geared, flat, bare = [0] * 6, [0] * 6, [0] * 6, 0

    def add(total, values, order, times=1):  # each effect lists the stats in an order of its own
        for i, n in enumerate(order):
            total[i] += values[n] * times
    for s in skills:
        for p in s['1']:
            add(percent, numbers(p, 6), (4, 5, 0, 1, 2, 3))
        for p in s['89']:
            add(flat, numbers(p, 6), (4, 5, 0, 1, 2, 3))
        for p in s['6']:  # with one type of gear
            if any(g['type'] == p.split(',')[0] and fits(g, numbers(p, 8)[7]) for g in gear):
                add(percent, numbers(p, 8), (5, 6, 1, 2, 3, 4))
        for p in s['74']:  # for each of the named pieces
            named = {i for i in u['equipment'] if str(i) in p.split(',')[0].split('&') and fits(all_gear[str(i)], numbers(p, 8)[7])}
            add(percent, numbers(p, 8), (5, 6, 1, 2, 3, 4), len(named))
        for p in s['10004']:  # with a weapon of an element
            if sum(g['attack'][n - 1] for g in hands for n in numbers(p.split(',')[0], sep='&') if n) > 0:
                add(percent, numbers(p, 7), (1, 2, 3, 5, 4, 6))
        for p in s['19']:
            bare += 0 if hands else numbers(p)[0]
        for effect, stat in (('13', 2), ('70', 4)):  # one weapon in both hands: 0 is one-handed, 1 two-handed, 2 any
            for p in s[effect]:
                if single and numbers(p, 3)[2] in (2, int(single['heavy'])):
                    geared[stat] += numbers(p)[0]
        for p in s['10003']:
            if single and (not single['heavy'] or numbers(p, 7)[6] == 1):
                add(geared, numbers(p, 7), (0, 1, 2, 4, 3, 5))
        for effect, wanted in (('69', 2), ('99', 1)):  # two weapons, or one weapon with or without a shield
            for p in s[effect]:
                stat, value, kinds = (p.split(',') + ['', ''])[:3]
                kinds = [k for k in kinds.split('&') if k not in ('', '0')]
                if armed == wanted:
                    held_kinds = [g['type'] for g in hands]
                    times = sum(k in types for k in kinds) if kinds and effect == '99' else not kinds or all(k in held_kinds for k in kinds)
                    geared[int(stat) + 1] += int(value) * times
    limit = 600 if unit['row']['5Mgpv8hJ'] == '2' else 400
    worn = [sum(g['stats'][i] for g in gear) for i in range(6)]
    return [max(1, base[i] + base[i] * (min(limit, percent[i]) + (bare if i == 2 else 0)) // 100 + worn[i] + int(worn[i] * min(400, geared[i]) / 100) + min(10000, flat[i])) for i in range(6)]


def innate(units, passive, learned):
    """Units that can dual wield by themselves: {unit: [[level, types, items of which one must be equipped], ...]}."""
    pairs, out = {}, {}
    for r in units:
        pairs.setdefault(r['JPW8Vs40'], []).append(r)
    for r in units:
        for x in pairs[r['JPW8Vs40']] if r['5Mgpv8hJ'] != '0' and r['JPW8Vs40'] != '0' else [r]:  # a Neo Vision unit also has the skills of its Brave Shift form
            for level, i, _ in knows(x, learned):
                for types in dual(i, passive):
                    skill = [level, types, passive[i]['needs']]
                    if skill not in out.setdefault(r['3HriTp6B'], []):
                        out[r['3HriTp6B']].append(skill)
    return out


def follows(u, rule):
    """Whether a unit is one that a named rule means: a series, a game, a gender, a rank, a role or a category."""
    fields = {'1001': 'woghJa61', '1003': 'taQ69cIx', '1005': 'UbSL8C7i', '1009': '9fW0TePj', '1015': '27GkYdEu', '1021': 'GPUkhv72'}
    return any(value in u[fields[kind]].split(',') for kind, _, value in (x.split(':') for x in rule.split('@')))


def owners(r, units, rules):
    """The units a restricted piece of gear is for, or None if there is no restriction."""
    if not r['t5Q4wZ7v']:
        return None
    kind, ids = r['t5Q4wZ7v'].split('@')[:2]
    ids = ids.split(':')
    return [u['3HriTp6B'] for u in units if (follows(u, rules[ids[0]]) if kind == '7' else u[{'1': 'UbSL8C7i', '3': 'woghJa61'}[kind]] in ids)]


ELEMENTS = ('Fire', 'Ice', 'Lightning', 'Water', 'Wind', 'Earth', 'Light', 'Dark')
STAT = ('HP', 'MP', 'ATK', 'DEF', 'MAG', 'SPR')
UNIT_STATS = ('em5hx4FX', 'L0MX7edB', 'o7Ynu1XP', '6tyb58Kc', 'Y9H6TWnv', 'sa8Ewx3H')  # HP MP ATK DEF MAG SPR, like the next line
GEAR_STATS = ('fh31sk7B', 'PC97pWQj', '9NBV1XCS', 'Pn5w9dfh', '84FJM3PD', 'T8xMDAZ4')
AILMENTS = ('Poison', 'Blind', 'Sleep', 'Silence', 'Paralysis', 'Confusion', 'Disease', 'Petrify', 'Death', 'Charm', 'Stop')


def powers(units, passive, rules, learned):
    """Where resistances and killers come from: {'units' | 'gear' | 'abilities' | 'cards': {id: {...}}}."""
    def own(r):
        death = r.get('zPu2iUK8', '0').split(':') if 'J1YX9kmM' in r else ['0']  # only gear protects from it: '1' is fully, '1:50' is 50%
        return {'elements': numbers(r['hn42BL3Q'], 8), 'ailments': numbers(r['D9Nb7jgd'], 8) + [int((death + ['100'])[1]) if death[0] == '1' else 0]}
    when = {}  # card skills that only work for some units; the client uses the first line it finds
    for r in mst('VISION_CARD_ABILITY_ACT_COND'):
        for i in r['a4hXTIm0'].split(','):
            when.setdefault((r['5giCMUd2'], i), [rules[x] for x in r['9qQg2zjH'].split(',') if x in rules])
    cards = {r['5giCMUd2']: {**own(r), 'stats': [int(r[k].split(',')[1] or 0) for k in UNIT_STATS], 'skills': []} for r in mst('VISION_CARD')}
    top = {r['5giCMUd2']: int(r['aU3o2D4t']) for r in mst('VISION_CARD')}
    for r in mst('VISION_CARD_LV_ACQUIRE'):
        if int(r['7wV3QZ80']) <= top.get(r['5giCMUd2'], 0):  # some list bonuses for levels they do not have
            cards[r['5giCMUd2']]['skills'] += [(i, when.get((r['5giCMUd2'], i), [])) for i in r['1Zsh27mS'].split(',') if i in passive]
    grown = {}  # how far a unit's stats have grown at each level, in percent
    for r in mst('UNIT_GROW'):
        grown.setdefault((r['aU3o2D4t'], r['uk6Wh8mw']), {})[int(r['7wV3QZ80'])] = int(r['UjKF93ok'])
    grown = {kind: [part[level] for level in sorted(part)] for kind, part in grown.items()}
    ex = {}  # the highest EX awakening level, and what all levels together add to the stats
    for r in mst('NV_EX_CLASS_UP'):
        level, gain = ex.get(r['JPW8Vs40'], (0, [0] * 6))
        ex[r['JPW8Vs40']] = max(level, int(r['f8vk4JrD'])), [a + b for a, b in zip(gain, numbers(r['3X2V5mxS'], 6))]
    return {'skills': passive, 'rules': rules, 'cards': cards,
            'units': {r['3HriTp6B']: {**own(r), 'row': r, 'ex': ex.get(r['JPW8Vs40']) if r['5Mgpv8hJ'] != '0' else None, 'grown': grown[r['aU3o2D4t'], r['uk6Wh8mw']], 'stats': [[int(n) for n in r[k].split(',')[:2]] for k in UNIT_STATS], 'skills': [x for x in knows(r, learned) if x[1] in passive]} for r in units},
            'gear': {r['J1YX9kmM']: {**own(r), 'type': r['8DZGF4Nn'], 'stats': [int(r[k] or 0) for k in GEAR_STATS], 'weapon': r['znGsI4f8'] == '1', 'heavy': r['znGsI4f8'] == '1' and r['fUnkv59o'] == '1',
                                       'attack': numbers(r['Jn6BbR2P'], 8), 'skills': [i for i in r['t42Xb3jV'].split(',') if i in passive]} for r in mst('EQUIP_ITEM')},
            'abilities': {r['H5jBL0Vf']: {'skills': [i for i in r['t42Xb3jV'].split(',') if i in passive]} for r in mst('MATERIA')}}


def numbers(s, n=0, sep=','):
    out = [int(x) if x.lstrip('-').isdigit() else 0 for x in s.split(sep)]
    return (out + [0] * n)[:n] if n else out


def held(u):
    return {str(i) for i in u['equipment'] + u['abilities'] + [u['vision_card']]}


def totals(u, power, awake=True):
    """Stats, and resistances and killers in percent, added up the way the client does (BattleUnit::getTotalAtk, getTotalElementResist and the like).
    The esper is left out: the game's companion screen shows that a friend's esper adds nothing."""
    row, unit = power['units'][str(u['master_id'])]['row'], power['units'][str(u['master_id'])]
    gear = [power['gear'][str(i)] for i in u['equipment'] if i]
    card, ex = power['cards'].get(u['vision_card']), unit['ex'] if awake else None

    def allowed(i):  # some abilities of gear only work for certain units
        kind, _, ids = power['skills'][i]['for'].rpartition('@')
        return not ids or (any(follows(row, power['rules'][x]) for x in ids.split(',') if x in power['rules']) if kind == '2' else row['woghJa61'] in ids.split(','))
    ids = list(dict.fromkeys(i for level, i, need in unit['skills'] if u['level'] >= level and need <= (ex[0] if ex else 0)))  # some are listed twice; the client takes each one once
    ids += [i for x in gear + [power['abilities'][str(i)] for i in u['abilities'] if i] for i in x['skills'] if allowed(i)]
    ids += [i for i, needed in card['skills'] if all(follows(row, rule) for rule in needed)] if card else []
    ids += [a for g, c in zip(u['equipment'], u.get('castle') or []) if g and c and c['item'] == g for a in c['abilities'] if a in power['skills']]
    have, active = held(u), []
    for i in ids:
        needs = power['skills'][i]['needs']
        if (not needs or have & set(needs)) and (power['skills'][i]['stacks'] or i not in active):
            active.append(i)
    worn = [x for x in (unit, *gear, card) if x]
    elements, ailments = [sum(n) for n in zip(*(x['elements'] for x in worn))], [sum(n) for n in zip(*(x['ailments'] for x in worn))] + [0, 0]
    killers, beyond, types = [[0] * 12, [0] * 12], [0] * 12, [g['type'] for g in gear]

    def slay(races, *values):  # one value for each race; the last one also counts for any races left over
        for n, race in enumerate(numbers(races, sep='&')):
            for total, value in values:
                value = numbers(value, sep='&')
                if 1 <= race <= 12:
                    total[race - 1] += value[min(n, len(value) - 1)]
    for skill in (power['skills'][i] for i in active):
        for p in skill['3']:
            elements = [a + b for a, b in zip(elements, numbers(p, 8))]
        for p in skill['2']:
            ailments[:8] = [a + b for a, b in zip(ailments, numbers(p, 8))]
        for p in skill['55']:
            ailments[9] += numbers(p, 6)[5]; ailments[10] += numbers(p, 6)[4]
        for p in skill['11']:
            races, physical, magical = (p.split(',') + ['', ''])[:3]
            slay(races, (killers[0], physical), (killers[1], magical))
        for p in skill['75']:  # only while a certain type of gear is worn, and so is the next one
            kinds, races, physical, magical = (p.split(',') + ['', ''])[:4]
            if set(kinds.split('&')) & set(types):
                slay(races, (killers[0], physical), (killers[1], magical))
        for p in skill['76']:
            kinds, _, rest = p.partition(',')
            elements = [a + b * sum(k in types for k in kinds.split('&')) for a, b in zip(elements, numbers(rest, 8))]
        for p in skill['105']:  # may go over the usual limit of 300%
            slay(p.split(',')[0], (beyond, p.split(',')[1]))
    return {'stats': strength(u, unit, card, [power['skills'][i] for i in active], power['gear'], ex), 'elements': elements, 'ailments': [max(-100, min(100, n)) for n in ailments],
            'physical': [max(0, min(300, n)) + b for n, b in zip(killers[0], beyond)], 'magical': [max(0, min(300, n)) + b for n, b in zip(killers[1], beyond)]}


def releases(units, group):
    """(order, japan): a number for each unit that grows with its Global release, and the units that only Japan got. Both come
    from the wiki's lists, as the game data has neither. A unit missing there goes next to its neighbours in the game's own
    unit library, which is numbered in order."""
    with open(os.path.join(HERE, 'unit_list.json'), encoding='utf-8') as f:
        wiki = json.load(f)
    # NV, NV+ and Brave Shift came as one unit, and so did 3 to 7 stars. Imported units have ids of their own; some kept
    # their id, but not their limit burst's.
    same = {r['3HriTp6B']: group(r) or 'old ' + r['woghJa61'] for r in units}
    place, listed = {}, wiki['global, in order of release']
    for n, i in enumerate(listed, 1):
        place.setdefault(same[i], n)
    japan = {same[i] for i in wiki['only released in Japan']} | {same[r['3HriTp6B']] for r in units if r['3HriTp6B'][:2] in ('81', '82', '89') or r['PR2HIc71'][:2] == '84'}
    number = {}  # each unit once, at its first number: Rain's 7 stars were added years later
    for r in sorted(units, key=lambda r: int(r['Z0EN6jSh'])):
        number.setdefault(same[r['3HriTp6B']], int(r['Z0EN6jSh']))
    end = next(number[same[i]] for i in reversed(listed) if number[same[i]] < 8000)
    order = {unit: n * 10000 for unit, n in place.items()}  # units between two listed ones go by number
    for low, high in ((0, end + 1), (8000, 90000)):  # units from Japan, then those made for Global; story copies follow and get no place
        line = [unit for unit, n in number.items() if low <= n < high]
        for step in (line, line[::-1]):
            last = len(listed)
            for unit in step:
                last = place.get(unit, last)
                if unit not in place:
                    order[unit] = min(last * 10000 + number[unit], order.get(unit, 10 ** 9))
    order.update({unit: (len(listed) + 1) * 10000 + n for unit, n in number.items() if end < n < 8000 and unit in japan and unit not in place})  # Japan went on after Global closed
    return {i: order.get(unit, 0) for i, unit in same.items()}, {i for i, unit in same.items() if unit in japan and unit not in place}


JAPAN_PEARLS = '20:36000', '20:8820', '20:88299'  # each for a few units, to raise them from NV to NV+; Global had the plain Azure Pearl alone


def catalogue():
    """What the page needs, and what totals() needs."""
    passive, unit_rows, rules, learned = skills(), mst('UNIT'), {r['Nd1B6ioG']: r['Pzn5h0Ga'] for r in mst('RULE')}, learning()
    alone = innate(unit_rows, passive, learned)
    units, gear, abilities, cards = text('UNITS_NAME'), text('ITEM_EQUIP_NAME'), text('MATERIA_NAME'), text('VISION_CARD_NAME')
    gear_text, ability_text = text('ITEM_EQUIP_SHORT'), text('MATERIA_EXPLAIN_SHORT')
    beast_names, by_id = text('BEAST_NAME'), {r['3HriTp6B']: r for r in unit_rows}
    group = lambda r: by_id.get(r['JPW8Vs40'], r)['woghJa61'] if r['5Mgpv8hJ'] != '0' else ''  # the same for NV, NV+ and both their Brave Shift forms
    lb = Counter(r['PR2HIc71'] for r in mst('LIMITBURST_LV'))
    icons = {r['0HUPxDf1']: r['qtkvrS60'] for r in mst('ICON')}
    icon = lambda r: icons.get(r['0HUPxDf1'], '')
    both = lambda r, keys: [[int(n) for n in r[k].split(',')[:2]] for k in keys]  # a unit's stats at level 1 and at its top level
    order, japan = releases(unit_rows, group)
    raised = {group(by_id[r['3HriTp6B']]) for r in mst('UNIT_CLASS_UP') if any(x.startswith(JAPAN_PEARLS) for x in r['KCk8u0am'].split(','))}  # got NV+ in Japan only
    return {
        'units': {r['3HriTp6B']: {'name': units[r['3HriTp6B']], 'rarity': int(r['9fW0TePj']), 'level': int(r['aU3o2D4t']), 'shift': r['I3SKJ4q0'] == '1', 'nv': int(r['5Mgpv8hJ']), 'group': group(r), 'first': by_id.get(r['JPW8Vs40'], r)['woghJa61'], 'jp': r['3HriTp6B'] in japan or r['5Mgpv8hJ'] == '2' and group(r) in raised, 'order': order[r['3HriTp6B']],
                                  'lb': min(int(r['ENwn42DV'] or 0), lb[r['PR2HIc71']]), 'types': r['yY7U9TsP'].split(','), 'stats': both(r, UNIT_STATS),
                                  'dual': alone.get(r['3HriTp6B'], [])} for r in unit_rows},
        'gear': {r['J1YX9kmM']: {'name': gear[r['J1YX9kmM']], 'kind': r['znGsI4f8'], 'type': r['8DZGF4Nn'], 'text': gear_text.get(r['J1YX9kmM'], ''), 'icon': icon(r),
                                 'stats': [int(r[k] or 0) for k in GEAR_STATS], 'two': r['znGsI4f8'] == '1' and r['fUnkv59o'] == '1', 'only': owners(r, unit_rows, rules),
                                 **extras(r, passive)} for r in mst('EQUIP_ITEM')},
        'abilities': {r['H5jBL0Vf']: {'name': abilities[r['H5jBL0Vf']], 'text': ability_text.get(r['H5jBL0Vf'], ''), 'icon': icon(r), **extras(r, passive)} for r in mst('MATERIA')},
        'cards': {r['5giCMUd2']: {'name': cards[r['5giCMUd2']], 'icon': 'vc_vignette_icon_s_%s.png' % r['efb6J8AZ'], 'jp': r['5giCMUd2'][:2] in ('87', '88'),  # ids of cards added from the Japanese version
                                 
                                  'stats': [int(r[k].split(',')[1] or 0) for k in UNIT_STATS]} for r in mst('VISION_CARD')},
        'espers': {r['Iwfx42Wo']: {'name': beast_names[r['Iwfx42Wo']], 'icon': r['79YMZxpD']} for r in mst('BEAST')},
        'tickets': tickets(icon), 'materials': materials(icon, japan), 'castle': castle_abilities(),
        'races': list(text('TRIBE').values()), 'elements': ELEMENTS, 'ailments': AILMENTS,
    }, powers(unit_rows, passive, rules, learned)


def in_numbers(effects, params):
    """What a passive skill adds, in words and as Auto build counts it (the fields of an item there). No words if some of it has no numbers."""
    says, adds, killers = [], {}, ('beast', 'bird', 'aquatic', 'demon', 'human', 'machine', 'dragon', 'spirit', 'bug', 'stone', 'plant', 'undead')

    def grouped(names, values):  # {20: 'HP/ATK', ...}
        out = {}
        for name, n in zip(names, values):
            if n:
                out.setdefault(n, []).append(name)
        return {n: '/'.join(out[n]) for n in sorted(out, reverse=True)}

    def armed(stat, n, field, how):
        says.append((how, STAT[stat], n)); adds.setdefault(field, {})[STAT[stat].lower()] = n
    for e, x in zip(effects.split('@'), params.split('@')):
        n = numbers(x, 8)
        if e == '1':
            values = [n[i] for i in (4, 5, 0, 1, 2, 3)]
            says += ['%s +%d%%' % (names, v) for v, names in grouped(STAT, values).items()]; adds.update({s.lower() + '%': v for s, v in zip(STAT, values) if v})
        elif e == '3':
            says += ['%s resistance +%d%%' % ('All element' if names.count('/') == 7 else names, v) for v, names in grouped(ELEMENTS, n).items()]
            adds['resist'] = [{'name': name.lower(), 'percent': v} for name, v in zip(ELEMENTS, n) if v]
        elif e == '11':
            races, physical, magical = [numbers(part, sep='&') for part in x.split(',')]
            for i, race in enumerate(races):
                a, b = physical[min(i, len(physical) - 1)], magical[min(i, len(magical) - 1)]
                says.append('%s%s killer +%d%%' % ('' if a and b else 'physical ' if a else 'magical ', killers[race - 1], a or b)); adds.setdefault('killers', []).append({'name': killers[race - 1], 'physical': a, 'magical': b})
        elif e in ('13', '70'):
            armed(2 if e == '13' else 4, n[0], 'singleWieldingOneHanded' if n[2] == 0 else 'singleWielding', 'TDH' if n[2] else 'doublehand')
        elif e in ('69', '99'):
            armed(n[0] + 1, n[1], 'dualWielding' if e == '69' else 'oneWeaponMastery', 'TDW' if e == '69' else 'one weapon')
        elif e == '31':
            says.append('LB fill rate +%d%%' % n[0]); adds['lbFillRate'] = n[0]
        elif e == '32':
            says.append('MP +%d%% each turn' % n[0]); adds['mpRefresh'] = n[0]
        elif e == '33':
            says.append('LB gauge +%d each turn' % (n[0] // 100)); adds['lbPerTurn'] = {'min': n[0] // 100, 'max': n[0] // 100}
        elif e == '68':
            says.append('LB damage +%d%%' % n[0]); adds['lbDamage'] = n[0]
        elif e == '77':
            says.append('MP cost -%d%%' % n[0])
        elif e in ('22', '54'):
            says.append('%s evasion +%d%%' % (('physical', n[0]) if e == '22' else ('magical', n[1])))
        elif e in ('35', '66') and says:
            says.append('HP each turn')
        else:
            return '', adds
    words = {}
    for s in says:  # ATK/MAG +25% (TDW)
        words.setdefault((s[0], s[2]) if isinstance(s, tuple) else s, []).append(s[1])
    words = ', '.join(k if isinstance(k, str) else '%s +%d%% (%s)' % ('/'.join(stats), k[1], k[0]) for k, stats in words.items())
    return words[:1].upper() + words[1:], adds


def castle_abilities():
    """What Steel Castle Melfikya and the events like it can add to a weapon: to any, to those of certain types ('types'), and to one certain weapon.
    Only the rules of the events say which types; the permanent castle has the same abilities."""
    names, does, found, only, types, out = text('ABILITY_NAME'), text('ABILITY_EXPLAIN_SHORT'), {}, {}, {}, {}
    with open(os.path.join(MAC, 'assets/rules/equipment_growth.json'), encoding='utf-8') as f:
        for event in json.load(f)['editions']:
            for floor in event['offers']['floors']:
                for x in floor['generic'] + floor['rare']:
                    found[x['id']] = {**x, 'any': True}
                    if 'category' in x:
                        types.setdefault(x['id'], set()).add(str(x['category']))
            for weapon, some in event['unique_by_item'].items():
                for x in some:
                    found.setdefault(x['id'], x); only.setdefault(weapon, set()).add(x['id'])
    for r in mst('ABILITY'):
        if r['Ga5V42LZ'] in found:
            i = r['Ga5V42LZ']; x = found[i]; words, adds = in_numbers(r['2kq0BpnD'], r['Ha9G5sCS']) if r['KosY4a18'] == '1' else ('', {})
            out[i] = {'name': words or names.get(i, x['name']), 'text': '' if words else does.get(i, '').replace('<br>', ', '), 'rare': x['rarity'], 'any': 'any' in x and i not in types, 'types': sorted(types.get(i, ()), key=int), 'adds': adds}
    return {'abilities': out, 'only': {w: sorted(some) for w, some in only.items()}}


def tickets(icon):
    """Everything a summon banner in this game can cost besides lapis, with the banners that take it, how many it takes ('price')
    and how many units come out ('draws'), both as [least, most], and how many of those are NV for certain."""
    kinds = {'20': (text('ITEM_NAME'), {r['tL6G9egd']: icon(r) for r in rows('mst_decoded/F_ITEM_MST')}),
             '23': (text('IMPORTANT_ITEM_NAME'), {r['2dfixko3']: icon(r) for r in rows('mst_decoded/F_IMPORTANT_ITEM_MST')})}
    groups, out = {}, {}
    for r in rows('mst_decoded/F_TICKET_MST'):
        groups.setdefault(r['zF6QIY2r'], []).append((r['89EvGKHx'], r['tL6G9egd']))

    def costs(x, draws=1, nv=0):
        if isinstance(x, dict):
            draws, sure, pool = x.get('draws', draws), x.get('guarantee') or {}, x.get('pool')
            if 'draws' in x:  # a banner, or a step of one
                nv = sure.get('count', 1) if sure.get('rarity') == 7 else 0
                units = pool.get('tiers') if isinstance(pool, dict) else pool
                if units and all(u.get('rarity') == 7 for u in units):
                    nv = draws
            if x.get('kind') in ('item', 'important') and 'item_id' in x:
                yield ('20' if x['kind'] == 'item' else '23'), str(x['item_id']), bool(x.get('is_coin')), x.get('amount', 1), draws, nv
            for kind, item in groups.get(str(x.get('ticket_group_id')), []):
                yield kind, item, False, 1, draws, nv
        for v in x.values() if isinstance(x, dict) else x:
            if isinstance(v, (dict, list)):  # the lists of units are long, and hold only numbers
                yield from costs(v, draws, nv)
    for part in ('authored', 'catalogue', 'community', 'named', 'raid', 'standard'):
        with open(os.path.join(MAC, 'assets/rules/gacha_%s.json' % part), encoding='utf-8') as f:
            for banner in json.load(f)['banners']:
                for kind, item, coin, price, draws, nv in costs(banner):
                    names, pictures = kinds[kind]
                    if item not in pictures:
                        continue
                    t = out.setdefault(kind + ':' + item, {'name': names.get(item, item), 'icon': pictures[item], 'coin': False, 'banners': [], 'price': [price] * 2, 'draws': [draws] * 2, 'nv': nv})
                    for k, n in (('price', price), ('draws', draws)):
                        t[k] = [min(t[k][0], n), max(t[k][1], n)]
                    t['nv'] = min(t['nv'], nv)
                    t['coin'] = t['coin'] or coin or part == 'raid'
                    if banner['name'] not in t['banners']:
                        t['banners'].append(banner['name'])
    return out


# Units that others are enhanced with, the strongest of each kind: pots, doors, burst pot, cactuar, over-level and its reset, trust moogles.
# The game gives a moogle from the mail its share for any unit (see moogles() in mac/java.h); the unit's own and prism moogles would come without one.
FODDER = {**{'90000%d301' % n: '' for n in range(6)}, **{'903001%d02' % n: '' for n in range(1, 7)}, '905000104': '', '900020401': '',
          '902000405': '', '902000505': '', '904000104': ' (50%)', '904000105': ' (100%)', '906000104': ' (50%)', '906000105': ' (100%)'}


# Star Quartz, Red Star Quartz, Omniprism, the Dark Matter that recipes and events use, Xenostone Shard, Master's Card. All kinds of Obnixus Drop are added by name.
RARE = ('106200100', '106211240', '900000001', '235018200', '1209001426', '240000100')


def materials(icon, japan):
    """What the game takes to raise espers, awaken abilities, raise the EX awakening and awaken units, each from its own list of costs, a few rare items, what is used in battle, keys, and what recipes take."""
    names, items, out = text('ITEM_NAME'), {r['tL6G9egd']: r for r in rows('mst_decoded/F_ITEM_MST')}, {}
    costs = lambda table, field: (x.split(':')[1] for r in mst(table) for x in r[field].split(',') if x.startswith('20:'))
    for use, ids in (('esper', ['107005000', *(r['tL6G9egd'] for r in mst('ITEM_EXT_BEAST'))]),  # Galvanite is not in the list: it unlocks, the others give experience
                     ('ability', costs('SUBLIMATION_RECIPE', 'HS7V6Ww1')),
                     ('ex', costs('NV_EX_CLASS_UP', 'KCk8u0am')), ('unit', costs('UNIT_CLASS_UP', 'KCk8u0am'))):
        for i in sorted(set(ids) & set(items), key=int):
            out.setdefault('20:' + i, {'name': names.get(i, i).strip(), 'icon': icon(items[i]), 'for': []})['for'].append(use)
    takers = {}
    for table, unit in (('UNIT_CLASS_UP', '3HriTp6B'), ('NV_EX_CLASS_UP', 'JPW8Vs40')):
        for r in mst(table):
            for x in r['KCk8u0am'].split(','):
                takers.setdefault(x.rpartition(':')[0], set()).add(r[unit])
    for key, x in out.items():
        # only units of the Japanese version take it, or it is one of JAPAN_PEARLS
        x['jp'] = not {'esper', 'ability'} & set(x['for']) and takers[key] <= japan or key.startswith(JAPAN_PEARLS)
        if len(takers.get(key, ())) <= 12:
            x['units'] = sorted(takers.get(key, ()))
    for i in (*RARE, *(i for i in items if names.get(i, '').startswith('Obnixus Drop'))):
        out['20:' + i] = {'name': names[i], 'icon': icon(items[i]), 'for': ['rare']}
    short = text('ITEM_EXPLAIN_SHORT')
    for i, r in items.items():
        kind, name = r['2odVXyT8'], names.get(i, '').strip()  # 1 heals, 2 cures, 3 strengthens, 4 does damage
        if '20:' + i not in out and (kind in ('1', '2', '3', '4') or re.search(r'Key( [IV]+)?$', name) and 'Summon' not in name):
            out['20:' + i] = {'name': name, 'icon': icon(r), 'for': ['battle' if kind in ('1', '2', '3', '4') else 'key'], 'kind': kind, 'text': short.get(i, '')}
    made, makes = {'20': names, '21': text('ITEM_EQUIP_NAME'), '22': text('MATERIA_NAME')}, {}
    for r in mst('RECIPE'):
        for x in r['HS7V6Ww1'].split(','):
            if x.startswith('20:'):
                makes.setdefault(x.split(':')[1], set()).add(made[r['gak9Gb3N']].get(r['6uIYE15X'], '').strip())
    for i in sorted(set(makes) & set(items), key=int):
        out.setdefault('20:' + i, {'name': names.get(i, i).strip(), 'icon': icon(items[i]), 'for': ['craft'], 'makes': sorted(makes[i] - {''})})
    voucher = next(r for r in mst('IMPORTANT_ITEM') if r['2dfixko3'] == '904')
    out['23:904'] = {'name': text('IMPORTANT_ITEM_NAME')['904'], 'icon': icon(voucher), 'for': ['rare']}
    names = text('UNITS_NAME')
    for i in FODDER:  # these are units
        out['10:' + i] = {'name': names[i] + FODDER[i], 'icon': 'unit_ills_%s.png' % i, 'for': ['enhance'],
                          'most': 999 if i == '900020401' else 200}  # there is room for 4000 units; level 1 to 120 takes 700 cactuars
    return out


def read_save(folder):
    """The save, or None. The running game keeps its own copy and would overwrite any change."""
    try:
        with open(folder / 'data/exvius/state/campaign.json', encoding='utf-8') as f:
            return json.load(f)
    except (OSError, ValueError):
        return None


def parties(save):
    """What the units wear in each party, the one now in use first, then outside of parties. Only within one party does every unit need its own copy."""
    decks = sorted(save['party']['decks'], key=lambda d: d['id'] != save['party'].get('active_deck'))
    return [d['loadouts'] for d in decks if d.get('loadouts')] + [{str(u['instance_id']): u for u in save['roster']}]


def worn(save, slots):
    """How many of each item ('equipment' or 'materia') the party that needs the most wears."""
    most = Counter()
    for party in parties(save):
        gear = [x.get(form) or {} for x in party.values() for form in (slots, 'shift_' + slots)]
        most |= Counter(str(n) for g in gear for n in (g.values() if isinstance(g, dict) else g) if str(n) not in ('0', ''))
    return most


def copies(save):
    """The gear in a save. grown: weapons with Steel Castle abilities, which have a number of their own. plain: how many there are without."""
    grown = (save.get('exvius_equipment_growth') or {}).get('items') or {}
    listed = {str(i['item_id']): i['count'] for i in save['inventory']['equipment']}  # the gear units come with is not, until more of it arrives
    return {'grown': {n: {'item': str(x['item_id']), 'abilities': [str(a['id']) for a in x['abilities']]} for n, x in grown.items()},
            'plain': {**{i: n for i, n in worn(save, 'equipment').items() if i not in grown}, **listed}}


def castle_fits(cat, weapon, abilities, had=()):
    """Raises ValueError if the weapon cannot have these. What it `had` already may stay: the game itself is less strict."""
    known = cat['castle']
    if weapon not in cat['gear'] or cat['gear'][weapon]['kind'] != '1':
        raise ValueError('only weapons can have these abilities')
    if not isinstance(abilities, list) or not 0 < len(abilities) <= 3 or any(a not in known['abilities'] for a in abilities):
        raise ValueError('choose 1 to 3 abilities')
    for a in abilities:
        if not known['abilities'][a]['any'] and cat['gear'][weapon]['type'] not in known['abilities'][a]['types'] and a not in known['only'].get(weapon, ()) and a not in had:
            raise ValueError('%s is for %s' % (known['abilities'][a]['name'], 'other types of weapons' if known['abilities'][a]['types'] else 'another weapon'))


def castle(folder, cat, weapon, copy, abilities):
    """Gives one copy of a weapon other Steel Castle abilities: the enhanced one with the number `copy`, or a plain one."""
    with open(folder / 'data/.lock', 'a') as lock:
        try:
            fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)  # the game holds it while it runs, and cannot start until this is done
        except BlockingIOError:
            return False
        save = read_save(folder)
        if not save:
            raise ValueError('there is no save yet')
        growth = save.get('exvius_equipment_growth') or {}
        grown = growth.setdefault('items', {}); save['exvius_equipment_growth'] = growth
        castle_fits(cat, weapon, abilities, [str(a['id']) for a in grown.get(copy, {}).get('abilities', [])])
        if copy:
            if copy not in grown or str(grown[copy]['item_id']) != weapon:
                raise ValueError('that copy is gone')
            if str((growth.get('run') or {}).get('custom_item_id', '')) == copy:
                raise ValueError('that copy is in the Steel Castle now. Finish there first')
        else:
            new = next(str(n) for n in range(1520000000, 1 << 31) if str(n) not in grown)  # numbered as the game does
            have = save['inventory']['equipment']
            row, left = next((i for i in have if str(i['item_id']) == weapon), None), copies(save)['plain'].get(weapon, 0) - 1
            if left < 0:
                raise ValueError('that copy is gone')
            for party in parties(save):  # one that needs every plain copy wears the new one instead
                slots = [(x[f], k) for x in party.values() for f in ('equipment', 'shift_equipment') for k, g in (x.get(f) or {}).items() if str(g) == weapon]
                if len(slots) > left:
                    slots[0][0][slots[0][1]] = new
            if row:
                row['count'] -= 1
                if not row['count']:
                    have.remove(row)
            copy = new
            grown[copy] = {'item_id': weapon}
        grown[copy]['abilities'] = [{'kind': 24, 'id': a} for a in abilities]
        file = folder / 'data/exvius/state/campaign.json'
        shutil.copy2(file, folder / 'data/campaign-before-castle.json')
        p.write(file, json.dumps(save, ensure_ascii=False, indent=1))
    return True


def owned(folder):
    """How many of everything the save holds."""
    save = read_save(folder)
    if not save:
        return {}
    grown = copies(save)['grown']
    have = {'%s:%s' % (i['item_type'], i['item_id']): i['count'] for i in save['inventory']['items']}
    have.update({'21:%s' % i['item_id']: i['count'] for i in save['inventory']['equipment']})
    have.update({'10:' + i: n for i, n in Counter(str(u['master_id']) for u in save['roster']).items()})
    have.update({'27:' + i: n for i, n in Counter(str(c['vc_id']) for c in save.get('vision_cards') or []).items()})
    for kind, slots in (('21', 'equipment'), ('22', 'materia')):  # the gear that units come with is only listed once more of it arrives
        have.update({kind + ':' + i: n for i, n in worn(save, slots).items() if kind + ':' + i not in have and i not in grown})
    for x in grown.values():
        have['21:' + x['item']] = have.get('21:' + x['item'], 0) + 1
    have['50:0'], have['30:0'] = save['currencies']['lapis_free'] + save['currencies']['lapis_paid'], save['currencies']['gil']
    return have


def give(wanted, cat, folder):
    """Leaves a present for the game to collect. `wanted` is {"kind:item": how many}; 50:0 is lapis, 30:0 gil."""
    if not isinstance(wanted, dict) or not 0 < len(wanted) <= 200:
        raise ValueError('choose between 1 and 200 different things at a time')
    lines, known = [], {**{'10:' + i: {**u, 'most': 10} for i, u in cat['units'].items() if not u['shift']}, **cat['materials'], **cat['tickets'], **{'27:' + i: {**c, 'most': 200} for i, c in cat['cards'].items()},
                    **{kind + ':' + i: {**x, 'most': 99} for kind, some in (('21', 'gear'), ('22', 'abilities')) for i, x in cat[some].items()}, '50:0': {'name': 'Lapis'}, '30:0': {'name': 'Gil'}}
    for key, n in wanted.items():
        if key not in known:
            raise ValueError('unknown item ' + str(key))
        most = {'50:0': 999999, '30:0': 99999999}.get(key) or known[key].get('most', 99999)  # the game takes more of an item than its own lists say; units and cards need a place each
        if type(n) is not int or not 0 < n <= most:
            raise ValueError('%s: choose from 1 to %d' % (known[key]['name'], most))
        lines.append('%s %d\n' % (key.replace(':', ' '), n))
    gifts = folder / 'data/gifts'; gifts.mkdir(exist_ok=True)
    for n in range(0, len(lines), 50):  # one mail holds up to 64 kinds (java.h)
        name = str(gifts / ('%d-%d' % (time.time_ns(), n)))
        with open(name, 'w') as f:
            f.writelines(lines[n:n + 50])
        os.rename(name, name + '.gift')  # the game only looks at finished files


def mailed(folder):
    """How many of everything is in the mail and not claimed yet, with the presents the game has not picked up."""
    out = Counter()
    for f in (folder / 'data/gifts').glob('*.gift'):
        with contextlib.suppress(FileNotFoundError):  # the game took it just now
            for kind, item, n in map(str.split, f.read_text().splitlines()):
                out['%s:%s' % (kind, item)] += int(n)
    for mail in (read_save(folder) or {}).get('mailbox') or []:
        if not mail.get('receive_type'):
            for i in mail['items']:
                out['%s:%s' % ({60: 27}.get(i['item_type'], i['item_type']), i['item_id'])] += i['count']  # cards in the game's own mails
    return dict(out)


def waiting(folder):
    return len(list((folder / 'data/gifts').glob('*.gift')))


def usable(u, cat):
    """Raises ValueError if the game would not let this unit wear its gear. The rules are the client's own (UnitEquipUtil)."""
    unit = cat['units'][str(u['master_id'])]
    gear = [cat['gear'][str(g)] if g else None for g in u['equipment']]
    worn = [g for g in gear if g] + [cat['abilities'][str(a)] for a in u['abilities'] if a]
    types = set(unit['types']).union(*(x['adds'] for x in worn))
    for g, kinds in zip(gear, SLOTS):
        if g and (g['kind'] not in kinds or g['type'] not in types):
            raise ValueError('%s cannot use %s there' % (unit['name'], g['name']))
        if g and g['only'] is not None and str(u['master_id']) not in g['only']:
            raise ValueError('%s is made for other units, %s cannot use it' % (g['name'], unit['name']))
    right, left = gear[:2]
    if not right or not left:
        return
    for a, b in ((right, left), (left, right)):
        if a['two']:
            raise ValueError('%s needs both hands, so %s cannot be held with it' % (a['name'], b['name']))
    if left['kind'] == '1':
        ids = held(u)
        learned = [types for level, types, needs in unit['dual'] if u['level'] >= level and (not needs or ids & set(needs))]
        if not any({right['type'], left['type']} <= set(pair) for pair in learned + [p for x in worn for p in x['dual']]):
            later = [level for level, pair, needs in unit['dual'] if not needs and {right['type'], left['type']} <= set(pair)]
            raise ValueError('%s cannot hold %s and %s together%s. Add something with Dual Wield, such as Genji Glove' % (
                unit['name'], right['name'], left['name'], ' before level %d' % min(later) if later else ''))


def check(friends, cat, before=()):
    """Raises ValueError with a readable reason. Returns the file's contents. Units already in the list `before` may
    stay as they are: one of the supplied friends wears a staff the game would not give that unit."""
    def number(value, low, high, what):
        if type(value) is not int or not low <= value <= high:
            raise ValueError('%s must be a whole number from %d to %d' % (what, low, high))
        return value
    if not isinstance(friends, list) or len(friends) > 200:
        raise ValueError('a list holds up to 200 friends')
    out, seen = [], set()
    for f in friends:
        name = str(f['display_name']).strip()
        if not name or len(name) > 40:
            raise ValueError('every friend needs a name of 1 to 40 characters')
        fid = number(f['friend_id'], 1, 999999999, name + ': ID')
        if fid in seen:
            raise ValueError('%s: ID %d is used twice' % (name, fid))
        seen.add(fid)
        u = f['unit']; unit = cat['units'].get(str(u['master_id']))
        if not unit:
            raise ValueError(name + ': pick a unit from the list')
        f = both(f); u = f['unit']; second = u.get('shift', {'equipment': [0] * 6, 'abilities': [0] * 4})
        if any(len(x['equipment']) != 6 or len(x['abilities']) != 4 for x in (u, second)):
            raise ValueError(name + ': needs 6 gear slots and 4 ability slots')
        gear, abilities = u['equipment'] + second['equipment'], u['abilities'] + second['abilities']
        for ids, known in ((gear, cat['gear']), (abilities, cat['abilities'])):
            for i in ids:
                if type(i) is not int or i and str(i) not in known:
                    raise ValueError('%s: unknown item %s' % (name, i))
        if u['esper'] and str(u['esper']) not in cat['espers']:
            raise ValueError(name + ': unknown esper')
        if u['vision_card'] and u['vision_card'] not in cat['cards']:
            raise ValueError(name + ': unknown vision card')
        out.append(dict(f, display_name=name, rank=number(f['rank'], 1, 200, name + ': rank'), unit=dict(
            enhanced(u, cat), **({'shift': enhanced(u['shift'], cat)} if 'shift' in u else {}), master_id=int(u['master_id']), level=number(u['level'], 1, unit['level'], name + ': level'),
            lb_level=number(u['lb_level'], min(1, unit['lb']), max(1, unit['lb']), name + ': limit burst level'))))
        try:
            if out[-1]['unit'] not in [b['unit'] for b in before]:
                usable(out[-1]['unit'], cat)
                if shifted(u):
                    usable(shifted(u), cat)
        except ValueError as e:
            raise ValueError('%s: %s' % (name, e))
    return {'friends': out}


def enhanced(x, cat):
    """The gear of one form, with the Steel Castle abilities ('castle') of the two weapons it holds now. What a weapon had that is gone is dropped."""
    x, kept = dict(x), [None, None]
    for n, c in enumerate((x.pop('castle', None) or [])[:2]):
        if c and c['abilities'] and c['item'] and c['item'] == x['equipment'][n]:
            castle_fits(cat, str(c['item']), c['abilities']); kept[n] = {'item': c['item'], 'abilities': c['abilities']}
    return dict(x, castle=kept) if any(kept) else x


def shifted(u):
    """The same friend in Brave Shift form, or None if there is none. Level, vision card and esper are shared, like in the game."""
    x = CAT['units'].get(str(u['master_id']), {})
    form = x.get('nv') and FORMS.get((x['group'], x['nv'], True))
    return {**u, 'castle': [], **u['shift'], 'master_id': int(form)} if form else None


def both(f):
    """A friend with gear for both forms. A Brave Shift form that was never mentioned wears what it can of the normal form's
    gear; one that was left empty on purpose stays empty."""
    u, never = {k: v for k, v in f['unit'].items() if k != 'shift'}, not f['unit'].get('shift')
    x, shift = CAT['units'].get(str(u['master_id']), {}), f['unit'].get('shift') or {'equipment': [0] * 6, 'abilities': [0] * 4}
    if x.get('shift'):  # lists saved before both forms had gear name the Brave Shift form
        shift, u['master_id'] = {k: u[k] for k in ('equipment', 'abilities')}, int(FORMS[x['group'], x['nv'], False])
        u = dict(u, **suits(dict(u, **shift)))
    u['shift'], known = dict(shift), CAT['castle']['abilities']
    for x in (u, u['shift']):  # lists saved before the types of weapons counted
        if x.get('castle'):
            x['castle'] = [c and dict(c, abilities=[a for a in c['abilities'] if not (types := known.get(a, {}).get('types')) or CAT['gear'].get(str(c['item']), {}).get('type') in types]) for c in x['castle']]
    if not shifted(u):
        del u['shift']
    elif never and not any(shift['equipment'] + shift['abilities']):
        u['shift'] = suits(dict(shifted(u), equipment=u['equipment'], abilities=u['abilities']))
    return dict(f, unit=u)


def suits(u):
    """The gear and abilities without the pieces this unit cannot use."""
    u = dict(u, equipment=[i if i and fine(dict(u, equipment=[0] * n + [i] + [0] * (5 - n))) else 0 for n, i in enumerate(u['equipment'])])
    if not fine(u):
        u['equipment'][1] = 0  # the two weapons do not go together
    return {k: list(u[k]) for k in ('equipment', 'abilities', 'castle') if u.get(k)}


def fine(u):
    try:
        usable(u, CAT)
    except (ValueError, KeyError):
        return False
    return True


def pack(f):
    return p.pack(f, POWER['units'][str(f['unit']['master_id'])]['ex'])


def unpack(f):
    first = lambda ids: [int(str(i).split(';')[0].split('|')[0]) for i in ids]
    return dict(f, unit=dict(f['unit'], equipment=first(f['unit']['equipment']), abilities=first(f['unit']['abilities'])))


def place(who):  # -> (file, first friend id)
    return (p.everyone_file(), p.EVERYONE) if who == EVERYONE else (p.own_file(p.players()[who]), p.MINE)


def load(who):
    return [both(unpack(f)) for f in p.read(place(who)[0], {'friends': []})['friends']]


def save(who, friends, known=()):
    """Friends that were added to the list since the page read it (`known` are the ids it read) stay in it.
    shortcut: if two people change the same friend of the same list at once, the last one to save wins."""
    with p.locked():
        file, first = place(who); before = load(who)
        friends = friends + [f for f in before if f['friend_id'] not in known]
        used = set()
        for n, f in enumerate(friends):
            i = f['friend_id']
            if type(i) is not int or not first <= i < first + 1000000 or i in used:
                i = next(i for i in range(first, first + 1000000) if i not in used and all(i != x['friend_id'] for x in friends))
            used.add(i); friends[n] = dict(f, friend_id=i)
        friends = check(friends, CAT, before)['friends']
        p.write(file, json.dumps({'friends': [pack(f) for f in friends]}, ensure_ascii=False, indent=1))
        for name, folder in p.players().items():
            if who in (EVERYONE, name):
                p.publish(folder)
    return friends


def may(me, who):  # change a whole list, or see what a save holds; anyone may add a friend or send lapis to anyone
    return who in (me, EVERYONE) or me == p.owner()


def target(who, everyone=True):
    if who in p.players() or everyone and who == EVERYONE:
        return who
    raise ValueError('no such player')


def code(text):  # the QR code as lines of half blocks, two rows of dots per line
    if not isinstance(text, str) or not 0 < len(text) < 1500 or not text.startswith('http'):
        raise ValueError('cannot make a QR code of that')
    out = subprocess.run([os.path.join(MAC, 'loader'), 'qr', text], capture_output=True, text=True, encoding='utf-8').stdout
    return [l for l in (re.sub('\033\\[[0-9;]*m', '', l)[2:] for l in out.splitlines()) if l]


class Handler(http.server.BaseHTTPRequestHandler):
    def reply(self, code, body, kind='application/json'):
        self.send_response(code)
        self.send_header('Content-Type', kind if kind == 'image/png' else kind + '; charset=utf-8')
        if len(body) > 100000 and kind != 'image/png':
            body = gzip.compress(body, 5); self.send_header('Content-Encoding', 'gzip')
        self.send_header('Content-Length', str(len(body)))
        self.send_header('Cache-Control', 'private, max-age=2592000' if kind == 'image/png' or self.path.startswith('/builder/') else 'no-store')
        self.end_headers()
        self.wfile.write(body)

    def who(self):  # the player this is for, or None; other web sites must not be able to read or change anything
        global used
        used = time.time()
        if SECRET:
            if self.headers.get('X-Secret') == SECRET:
                return bytes.fromhex(self.headers.get('X-Player', '')).decode()
        else:
            host = '127.0.0.1:%d' % self.server.server_port
            if self.headers.get('Host') == host and self.headers.get('Origin') in (None, 'http://' + host):
                return p.owner()
        self.reply(403, b'{}')

    def do_GET(self):
        me = self.who()
        if me is None:
            return
        if self.path == '/':
            self.reply(200, PAGE, 'text/html')
        elif self.path == '/data':
            names = list(p.players())
            self.reply(200, json.dumps(dict(CAT, random=RANDOM, built=BUILT, frames=FRAMES, me=me, players=names, lists=[me, EVERYONE] + [n for n in names if n != me and may(me, n)], home=p.addresses()[0])).encode())
        elif self.path.startswith('/art/') and self.path.endswith('.png') and urllib.parse.unquote(self.path[5:]) in ART:
            self.reply(200, art.read(ART[urllib.parse.unquote(self.path[5:])]), 'image/png')
        elif self.path.startswith('/builder/%s/' % BUILT):  # the version is in the address: a browser may keep these
            name = self.path.split('/', 3)[3]
            if name in ('engine.js', 'worker.js'):
                with open(os.path.join(HERE, 'builder', name), 'rb') as code:
                    self.reply(200, code.read(), 'text/javascript')
            elif name.startswith('icons/') and name in DATA.namelist():
                self.reply(200, DATA.read(name), 'image/png')
            elif name + '.json' in DATA.namelist():
                self.reply(200, DATA.read(name + '.json'))
            else:
                self.reply(404, b'{}')
        else:
            self.reply(404, b'{}')

    def do_POST(self):
        me = self.who()
        if me is None:
            return
        try:
            sent, answer = json.loads(self.rfile.read(min(int(self.headers.get('Content-Length', 0)), 5000000))), {}
            if self.path in ('/list', '/save'):
                if not may(me, target(sent['who'])):
                    raise ValueError('only %s can change that list' % p.owner())
                answer = {'friends': save(sent['who'], list(sent['friends']), set(sent['known'])) if self.path == '/save' else load(sent['who'])}
            elif self.path == '/add':
                save(target(sent['who']), [dict(sent['friend'], friend_id=0)])
            elif self.path == '/visitors':
                folder = p.players()[me]
                with p.locked():
                    if 'on' in sent:
                        p.show_visitors(folder, sent['on'] is True)
                    answer = {'on': p.visitors(folder)['on']}
            elif self.path == '/unit':
                answer = {'totals': totals(sent, POWER), 'problem': '', 'fits': suits(sent)}
                try:
                    usable(sent, CAT)
                except ValueError as e:
                    answer['problem'] = str(e)
            elif self.path == '/owned':
                folder = p.players()[target(sent['who'], False)]
                mail = mailed(folder) if may(me, sent['who']) else {}
                answer = {'have': {**(own := owned(folder)), **{k: own.get(k, 0) + n for k, n in mail.items()}} if may(me, sent['who']) else None, 'waiting': waiting(folder)}
                if sent['who'] == me:
                    now = read_save(folder); answer.update(copies(now) if now else {'grown': {}, 'plain': {}}, mail=mail)
            elif self.path == '/castle':  # play.py closes the game first if the page asks for that
                answer = {'open': not castle(p.players()[me], CAT, sent['weapon'], sent['copy'], sent['abilities'])}
            elif self.path == '/give':
                give(sent['items'], CAT, p.players()[target(sent['who'], False)])
            elif self.path == '/code':
                answer = {'lines': code(sent['text'])}
            else:
                raise ValueError('unknown request')
            self.reply(200, json.dumps(answer).encode())
        except (ValueError, KeyError, TypeError, AttributeError, OSError) as e:
            self.reply(400, json.dumps({'error': str(e)}).encode())

    def log_message(self, *args):
        pass


def frames():
    """Where each button and border sits on the game's picture sheets: {sheet: {name: [x, y, width, height]}}."""
    out = {}
    for sheet in ('common/common', 'common/common_ext2', 'unit/unit_charastand', 'unit/equipment_icon', 'sort/sort'):
        sheet = 'image/ui/' + sheet
        found = plistlib.loads(art.read(ART[sheet + '.plist']))['frames']
        out[sheet + '.png'] = {k[:-4]: [int(n) for n in (v.get('frame') or v['textureRect']).translate({123: None, 125: None}).split(',')] for k, v in found.items()}
    return out


def ready():
    """catalogue() and art.index(), kept in __pycache__ until a file they are made from changes: making them takes seconds."""
    kept, sources = os.path.join(HERE, '__pycache__', 'catalogue'), [os.path.join(HERE, n) for n in ('friends.py', 'art.py', 'unit_list.json')]
    for some in (STATIC + '/*_decoded/*.ndjson', MAC + '/assets/rules/gacha_*.json', MAC + '/assets/rules/equipment_growth.json', MAC + '/assets/cpk/**/*.cpk', art.SD + '/*/*.cpk'):
        sources += glob.glob(some, recursive=True)
    now = [(f, os.stat(f).st_mtime_ns, os.stat(f).st_size) for f in sorted(sources)]
    try:
        with open(kept, 'rb') as f:
            if pickle.load(f) == now:
                return pickle.load(f)
    except Exception:  # not there yet, or damaged
        pass
    made = catalogue(), art.index()
    try:
        os.makedirs(os.path.dirname(kept), exist_ok=True)
        with open('%s.%d' % (kept, os.getpid()), 'wb') as f:
            pickle.dump(now, f); pickle.dump(made, f)
        os.replace(f.name, kept)
    except OSError as e:  # it only starts slower
        print('The catalogue could not be kept:', e, file=sys.stderr)
    return made


(CAT, POWER), ART = ready()
# Auto build, Encyclopedia and Unit search: made by builder/src/make.mjs
DATA = zipfile.ZipFile(os.path.join(HERE, 'builder', 'data.zip'))
BUILT = max('%d' % os.stat(os.path.join(HERE, 'builder', n)).st_mtime for n in ('engine.js', 'worker.js', 'data.zip'))
for i in json.loads(DATA.read('ids.json'))['japan']:  # what only the Japanese version has
    for kind in ('gear', 'abilities', 'cards'):
        if i in CAT[kind]:
            CAT[kind][i]['jp'] = True
FORMS = {(u['group'], u['nv'], u['shift']): i for i, u in CAT['units'].items() if u['nv']}
FRAMES = frames()
with open(os.path.join(HERE, 'friends.html'), 'rb') as page:  # read once, so that an updated page never meets an older running program
    PAGE = page.read()
EVERYONE, SECRET, used = '*', os.environ.get('EDITOR_SECRET'), time.time()


def presets():
    return [both(f) for f in p.presets()]


with open(os.path.join(HERE, 'random_friends.json'), encoding='utf-8') as units:
    RANDOM = json.load(units)
READY = {u['master_id']: u.pop('ex') for u in RANDOM['units']}  # what EX awakening adds, for players.py
if __name__ == '__main__':
    if sys.argv[1:] == ['--check']:  # self-check: the supplied list passes, broken ones do not
        good = presets()
        assert check(good, CAT, good)['friends'] == good
        assert check([f for f in good if f['display_name'] != 'Aleka Yuki'], CAT)  # real players' units, so they show that the rules are right
        ready = [{'display_name': 'x', 'friend_id': n, 'rank': 200, 'unit': u} for n, u in enumerate(RANDOM['units'], 1)]
        for n in range(0, len(ready), 200):  # every random friend may wear what it has, in both forms, and nothing is taken off
            assert check(ready[n:n + 200], CAT)['friends'] == ready[n:n + 200]
        assert all(json.dumps(READY[u['master_id']]) == json.dumps(POWER['units'][str(u['master_id'])]['ex']) for u in RANDOM['units'])
        for u in RANDOM['units']:
            holds = lambda x: sum(CAT['gear'].get(str(g), {}).get('kind') == '1' for g in x['equipment'][:2])
            assert not CAT['units'][str(u['master_id'])]['jp'] and all(sum(map(bool, x.get('castle') or [])) == holds(x) for x in (u, *([u['shift']] if 'shift' in u else [])))  # Steel Castle abilities on every weapon
        for u in RANDOM['units']:  # players.py takes units with the same number up to its last two digits for the same one
            unit = CAT['units'][str(u['master_id'])]
            assert all((x['name'] == unit['name'] or x['group'] == unit['group']) if int(k) // 100 == u['master_id'] // 100 else x['group'] != unit['group'] for k, x in CAT['units'].items())
        assert len({CAT['units'][str(u['master_id'])]['group'] for u in RANDOM['units']}) == len(ready) > 200 and max(map(len, RANDOM['names'])) <= 40
        for path, bad in ((('display_name',), ' '), (('friend_id',), good[1]['friend_id']), (('unit', 'master_id'), 5), (('unit', 'level'), 999), (('unit', 'level'), True),
                          (('unit', 'equipment'), [1100000268] + [0] * 5), (('unit', 'abilities'), [1, 0, 0, 0]), (('unit', 'vision_card'), 'x'), (('unit', 'esper'), 99)):
            copy = json.loads(json.dumps(good)); at = copy[0]
            for k in path[:-1]:
                at = at[k]
            at[path[-1]] = bad
            try:
                check(copy, CAT, good)
            except ValueError:
                continue
            raise AssertionError('accepted a bad %s: %r' % ('.'.join(path), bad))
        def fits(name, right, left, *more, level=None, rank=None):  # Eithne is 120 (Neo Vision) or 130 (Neo Vision EX)
            unit, u = next((k, x) for k, x in CAT['units'].items() if x['name'] == name and x['level'] == (rank or 120))
            find = lambda n: int(next((k for k, g in CAT['gear'].items() if g['name'] == n), 0))
            skill = lambda n: int(next((k for k, a in CAT['abilities'].items() if a['name'] == n), 0))
            acc = [find(n) for n in more if find(n)]
            try:
                usable({'master_id': int(unit), 'level': level or u['level'], 'equipment': [find(right), find(left), 0, 0] + (acc + [0, 0])[:2], 'abilities': [skill(n) for n in more if not find(n)], 'vision_card': ''}, CAT)
                return True
            except ValueError:
                return False
        assert [fits('Eithne', 'Enhancer', 'Aerial Dagger', rank=130), fits('Eithne', 'Enhancer', 'Aerial Dagger', 'Genji Glove', rank=130),
                fits('Eithne', 'Enhancer', 'Aerial Dagger', 'Dual Wield', rank=130), fits('Eithne', 'Bowie Knife', 'Aerial Dagger')] == [False, True, True, True]
        assert not fits('Eithne', 'Obscura Blade', 'Aerial Dagger', 'Genji Glove', rank=130) and fits('Eithne', 'Obscura Blade', '', rank=130) and not fits('Lightning', 'Obscura Blade', '')
        assert fits('Lightning', 'Aerial Dagger', 'Enhancer') and not fits('Lightning', 'Aerial Dagger', 'Enhancer', level=99)
        forms = Counter((u['group'], u['nv'], u['shift']) for u in CAT['units'].values() if u['nv'])
        assert max(forms.values()) == 1 and all((g, 1, False) in forms for g, _, _ in forms)  # every group has a plain NV unit and no form twice
        fei = CAT['units']['331001727']['group']
        assert {(u['name'], u['nv']) for u in CAT['units'].values() if u['group'] == fei} == {(n, v) for n in ('Slayer of God Fei', 'Weltall-2') for v in (1, 2)}
        def sums(unit, gear=(), abilities=(), card='', level=130, awake=False):
            return totals({'master_id': unit, 'level': level, 'equipment': list(gear), 'abilities': list(abilities), 'vision_card': card}, POWER, awake)
        find = lambda kind, name: next(int(k) for k, x in CAT[kind].items() if x['name'] == name)
        richt = sums(401014927); del richt['stats']
        assert richt == {'elements': [0, 0, 0, 0, 50, 0, 50, 0], 'ailments': [0, 100, 0, 100, 0, 100, 100, 100, 0, 0, 0], 'physical': [0] * 12, 'magical': [0] * 12}
        # Warrior's Red Scarf: 50% against demons, humans and fairies, and it wakes 100% against all that he learns at level 101. His other 100% needs EX awakening
        assert [sums(401014927, gear, awake=True)['physical'][2:5] for gear in ((), [1100000743])] == [[100] * 3, [200, 250, 250]]
        built = [304012300, 0, 1100000510, 405016400, 1100000736, 1100000837], [504241340, 504236244, 504226639, 504230132]
        assert sums(401014907, *built, level=120, awake=True)['stats'] == [9955, 806, 4817, 1281, 789, 1148]  # EX+3 in the game's companion list
        assert [sums(401014927, [1100000743], level=n)['physical'][2:5] for n in (100, 101)] == [[0, 50, 50], [100, 150, 150]]
        # What the game's companion list shows, abilities awakened: level 120 of 130, bare hands, an elemental weapon
        stats = {f['display_name']: totals(f['unit'], POWER)['stats'] for f in good}
        assert stats['Lan'] == [34100, 2030, 1782, 5569, 2239, 9455] and stats['PapaMeatBalls'] == [55000, 880, 3062, 6718, 1693, 2360]
        assert stats['Grim.'] == [10400, 624, 10555, 958, 925, 902] and stats['ravetrade'] == [14580, 750, 9456, 1629, 3047, 1468]
        assert [sums(*x)['stats'] for x in ((204002807, (), (), '', 120), (215000227, [304001100], (), '', 120))] == [[6717, 295, 852, 246, 158, 211], [19787, 333, 1347, 649, 171, 441]]
        assert sums(401014927, [find('gear', 'Genji Shield')])['ailments'][8] == 100 and sums(401014927, [find('gear', 'Genji Armor (FFBE)')])['ailments'][8] == 50
        richt = next(f['unit'] for f in good if f['unit']['master_id'] == 401014907)
        hp, mp, _, *rest = totals(richt, POWER)['stats']
        assert [hp, mp, *rest] == [23865, 1612, 1369, 2155, 893]  # EX+3 and a vision card with only one level; the game's ATK was read before his abilities were awakened
        sephiroth = sums(207002407, [304012300, 0, 1100000510, 405016400, 1100000736, 1100000837], [504241340, 504236244, 504226639, 504230132], '207000801', 120)
        assert sephiroth == {'stats': [8000, 480, 9250, 869, 856, 822], 'elements': [0, 0, 0, 50, 50, 50, 0, 50], 'ailments': [0, 0, 50, 0, 0, 50, 0, 0, 0, 0, 100],  # read off the game's own screens, ATK with the 2000 that awakening gives Grim.'s
                             'physical': [0, 0, 0, 250, 300, 50, 0, 250, 0, 50, 0, 250], 'magical': [0, 0, 0, 200, 300, 0, 0, 200, 0, 50, 0, 250]}
        assert sums(401014927, [1100000743], [find('abilities', 'Beast Killer+')] * 4)['physical'][:2] == [300, 100]
        late = [CAT['units'][i]['order'] for i in ('401016707', '892000024', '810003507', '810005107')]  # Global's last unit, then Fang, Rain and Rain & Lasswell in Japan
        assert late == sorted(set(late)) and late[-1] == max(u['order'] for u in CAT['units'].values())
        order = [CAT['units'][i]['order'] for i in ('700000002', '100000102', '213000105', '331000105', '100014905', '100000117', '331001707', '100045107', '401016707')]
        assert order == sorted(set(order)) and order[0] == 0 and all(u['order'] for u in CAT['units'].values() if u['nv'])
        jp = {u['name'] for u in CAT['units'].values() if u['jp'] and u['nv'] < 2}
        assert [CAT['units'][i]['jp'] for i in ('100035907', '100035927', '100045027')] == [False, True, False]  # Taivas got NV+ in Japan only, Hero Resurrected Taivas everywhere
        assert {'Power Beyond God Fei', 'Richt (JP)', 'Duran JP', 'Reberta', 'Hunter Rain', 'Black Flame Hyoh', 'Scar'} <= jp and not {'Slayer of God Fei', 'Weltall-2', 'Richt', 'Duran', 'Eithne', 'Lightning', 'Ninja Master Hawkeye'} & jp
        missing = {x['icon'] for k in ('gear', 'abilities', 'cards', 'espers', 'tickets', 'materials') for x in CAT[k].values()} | {'unit_ills_%s.png' % u for u in CAT['units']}
        missing -= set(ART)
        assert not missing, 'no picture for %s' % sorted(missing)[:5]
        assert all(art.read(ART['unit_ills_%s.png' % u])[:4] == b'\x89PNG' for u in list(CAT['units'])[::40])
        import pathlib, tempfile
        shipped = p.presets()
        with tempfile.TemporaryDirectory() as folder:
            p.HERE = here = pathlib.Path(folder); p.presets = lambda: shipped; anna = here / 'players/Anna'
            for f in (here, anna):
                (f / 'data').mkdir(parents=True); (f / 'data/.ready').touch()
            everything = lambda f: [x['friend_id'] for x in json.loads((f / 'data/friends.json').read_text())['friends']]
            game = lambda f: [i for i in everything(f) if i < p.VISITORS]
            old = pack(dict(good[0], friend_id=p.MINE)); (here / 'data/friends.json').write_text(json.dumps({'friends': [old] + shipped[:3]}))  # saved by an older version
            assert load('Me') == [unpack(old)] == [dict(good[0], friend_id=p.MINE)] and load('Anna') == load(EVERYONE) == []
            mine = save('Me', [dict(good[1], friend_id=0)] + load('Me'), {p.MINE})
            assert [f['friend_id'] for f in mine] == [p.MINE + 1, p.MINE] and game(here) == [p.MINE + 1, p.MINE]  # without the presets
            save(EVERYONE, [dict(good[2], friend_id=0)])
            assert game(here) == [p.MINE + 1, p.MINE, p.EVERYONE] and game(anna) == [p.EVERYONE]
            save('Me', [dict(good[3], friend_id=0)])  # what another page adds in the meantime ...
            assert len(save('Me', mine[:1], {f['friend_id'] for f in mine})) == 2 and len(load('Me')) == 2  # ... survives saving here, and what was removed here is gone
            assert save('Me', [], {f['friend_id'] for f in load('Me')}) == [] and game(here) == [p.EVERYONE]
            seen, mine = set(), {f['unit']['master_id'] // 100 for f in load(EVERYONE)}
            for turn in range(60):  # random friends: ten on each tab, no unit or name twice, none of the last turn, none that is a friend already, and never an id again
                now, last = [unpack(f) for f in p.new_visitors(anna)['friends']], seen and units
                ids, units = {f['friend_id'] for f in now}, {f['unit']['master_id'] // 100 for f in now}
                assert Counter(i % 10 for i in ids) == dict.fromkeys(range(1, 6), 10) and len(units) == len({f['display_name'] for f in now}) == 50 and not units & (mine | (last or set())) and not ids & seen
                assert check(now, CAT); seen |= ids
            p.publish(anna); assert set(everything(anna)) == ids | {p.EVERYONE}
            p.show_visitors(anna, False); assert everything(anna) == [p.EVERYONE] and p.new_visitors(anna)['friends'] == p.visitors(anna)['friends']
            p.show_visitors(anna, True); assert set(everything(anna)) == ids | {p.EVERYONE}
            was = p.visitors(anna)['friends'][7]; p.new_visitors(anna)  # a friend request, asked after the quest, and twice
            for _ in range(2):
                p.befriend(anna, str(was['friend_id'])); p.publish(anna)
            assert load('Anna') == [unpack(dict(was, friend_id=p.MINE))] and game(anna) == [p.MINE, p.EVERYONE] and len(p.visitors(anna)['friends']) == 50
            two = json.loads(json.dumps(next(f for f in good if f['unit']['master_id'] == 401014907))); u = two['unit']  # Richt
            assert u['shift'] == {'equipment': u['equipment'], 'abilities': u['abilities']} and shifted(u)['master_id'] == 401014917  # starts with the same gear
            bare = {'equipment': [0] * 6, 'abilities': [0] * 4}
            assert both(unpack(pack({'unit': dict(u, shift=bare)})))['unit']['shift'] == bare  # left empty on purpose
            u['shift'] = {'equipment': [0, 0, 0, 0, 1100000743, 0], 'abilities': [0, 0, 0, 504230132]}; two['friend_id'] = p.MINE
            assert save('Me', [two]) == load('Me') == [two]
            saved = json.loads((here / 'data/friends.json').read_text())['friends'][0]['unit']
            assert (saved['equipment'][5].split('~')[0], saved['abilities'][3]) == ('%d|1-0@2-0@3-0@4-0@5-1100000743@6-0;3,1605,93,201,83,39,69' % u['equipment'][5], '%d|1-0@2-0@3-0@4-504230132' % u['abilities'][3])
            assert {x.split(':')[0] for x in saved['equipment'][5].split('~')[1].split(',')} == {'1'}  # abilities awakened, in the game's list only
            assert '~' not in (here / 'data/my-friends.json').read_text()
            crocodine = next(f['unit'] for f in good if f['display_name'] == 'PapaMeatBalls')  # was made in Brave Shift form
            u['equipment'] = [303010900, 0, 0, 0, 0, 0]; u['castle'] = [{'item': 303010900, 'abilities': ['100080', '100020', '410040', '450870']}, {'item': 303010900, 'abilities': ['100080']}]  # HP +40% is for maces
            u['shift'] = {'equipment': [303010900, 0, 0, 0, 0, 0], 'abilities': [0] * 4, 'castle': [{'item': 303010900, 'abilities': ['450870']}]}
            with_castle = check([two], CAT)['friends'][0]; bare_weapon = {k: v for k, v in with_castle['unit'].items() if k != 'castle'}
            assert with_castle['unit']['castle'] == [{'item': 303010900, 'abilities': ['100080', '100020', '450870']}, None] and unpack(pack(with_castle))['unit']['castle'] == with_castle['unit']['castle']  # the left hand is empty
            assert totals(with_castle['unit'], POWER)['stats'][0] > totals(bare_weapon, POWER)['stats'][0] and shifted(with_castle['unit'])['castle'][0]['abilities'] == ['450870']
            sent = p.castled([pack(with_castle)])[0]['unit']['equipment']
            assert sent[0] == p.CASTLE and '|1-%d@2-0' % (p.CASTLE + 1) in sent[5] and sent[5].endswith('^%d:303010900:24@100080:24@100020:24@450870,%d:303010900:24@450870' % (p.CASTLE, p.CASTLE + 1)), sent
            assert p.castled([pack(two)])[0] and [CAT['castle']['abilities'][i]['name'] for i in ('450870', '914715', '916043', '417030')] == ['HP/ATK +20%', 'ATK/MAG +15%, ATK/MAG +25% (TDW)', 'LB gauge +2 each turn', 'Auto-Regen Lv. 4']
            u.pop('castle'); u['shift'].pop('castle')
            assert crocodine['master_id'] == 344000407 and any(crocodine['shift']['equipment'])
            assert may('Me', 'Anna') and not may('Anna', 'Me') and may('Anna', EVERYONE)
            give({'50:0': 5000, '23:180': 10}, CAT, anna)
            assert (waiting(anna), waiting(here)) == (1, 0) and next((anna / 'data/gifts').iterdir()).read_text() == '50 0 5000\n23 180 10\n'
            use = lambda kind: {k: 100 for k, x in CAT['materials'].items() if kind in x['for']}
            assert {'Magicite Shard', 'Magicite', 'Red Megacite', 'Violet Supercite', 'Esper Ore', 'Black Esper Ore', 'Galvanite'} <= {CAT['materials'][k]['name'] for k in use('esper')} and len(use('esper')) == 36
            assert {'Yellow Forticite', 'Healing Purecryst', 'Brave Insignia (FFBE S3)', "Master's Crown"} <= {CAT['materials'][k]['name'] for k in use('ability')}
            assert {'Transcension Pearl', 'Dark Fina Fragment'} <= {CAT['materials'][k]['name'] for k in use('ex')} and "Aileen's Prism" in {CAT['materials'][k]['name'] for k in use('unit')}
            assert {'King Tough Pot', 'Soul Door', 'King Burst Pot', 'King Metal Minituar', 'Emperor Gigantuar', 'Super Trust Moogle (100%)'} <= {CAT['materials'][k]['name'] for k in use('enhance')} and len(use('enhance')) == 20
            gives = {t['name']: (t['price'][0], t['draws'][1], t['nv']) for t in CAT['tickets'].values()}
            assert [gives[n] for n in ('NV Guaranteed 10+1 Summon Ticket (3★/4★/5★/NV)', '8th Anniversary NV Guaranteed 11 Summon Ticket', '1/40 NV Summon Ticket', 'Light NV Guaranteed Summon Ticket (2024/1)', 'Guaranteed Ticket (5★/NV)')] == [(1, 11, 1), (1, 11, 11), (40, 1, 1), (1, 1, 1), (1, 1, 0)]
            assert [(CAT['materials']['20:' + i]['jp'], len(CAT['materials']['20:' + i].get('units', ()))) for i in ('360001000', '882000405', '1209002041')] == [(True, 5), (True, 1), (False, 0)] and not CAT['materials']['20:293000200']['jp']
            assert {'Fine Alcryst', 'Screamroot'} <= {CAT['materials'][k]['name'] for k in use('craft')} and len(use('craft')) > 900 and all(CAT['materials'][k]['makes'] for k in use('craft'))
            assert {'Magic Key', 'Skeleton Key', 'Monthly Fortune Hunt Key IV'} <= {CAT['materials'][k]['name'] for k in use('key')} and {'Potion', 'Phoenix Down', 'Remedy', 'Tent', 'Bomb Arm'} <= {CAT['materials'][k]['name'] for k in use('battle')}
            assert len(use('rare')) == 20 and {'Star Quartz', 'Omniprism', 'Expansion Voucher', 'Obnixus Drop (Volt)'} <= {CAT['materials'][k]['name'] for k in use('rare')}
            give({**use('ability'), '30:0': 5000000}, CAT, here)  # more than one mail holds
            sent = [f.read_text().splitlines() for f in (here / 'data/gifts').iterdir()]
            assert len(sent) == 2 and max(map(len, sent)) <= 64 and len(set(sum(sent, []))) == len(use('ability')) + 1
            give({'27:401003701': 1, '27:900020101': 200}, CAT, anna)  # Dazzling Demoness and the card for experience
            give({'23:904': 12591, '20:106200100': 99999}, CAT, anna)  # vouchers for every list at once
            give({'21:302000100': 1, '22:504230132': 1, '10:100000102': 1}, CAT, anna)  # gear, an ability and a unit
            assert mailed(anna) == {'50:0': 5000, '23:180': 10, '27:401003701': 1, '27:900020101': 200, '23:904': 12591, '20:106200100': 99999, '21:302000100': 1, '22:504230132': 1, '10:100000102': 1}
            for bad in ({}, {'21:302000100': 100}, {'22:1': 1}, {'23:904': 100000}, {'50:0': 0}, {'50:0': 10**9}, {'50:0': '5'}, {'20:1': 1}, {'10:900000301': 201}, {'10:900020401': 1000}, {'27:401003701': 201}, {'27:1': 1}, {'10:100000102': 11}, {'10:401014917': 1}, []):
                try:
                    give(bad, CAT, anna)
                except ValueError:
                    continue
                raise AssertionError('accepted a bad top-up: %r' % (bad,))
            state = anna / 'data/exvius/state'; state.mkdir(parents=True)
            sword, gear = '302000100', {'1': '302000100', '2': '0'}
            (state / 'campaign.json').write_text(json.dumps({'roster': [{'instance_id': '7', 'master_id': '100000102', 'equipment': gear, 'materia': ['504230132', '0']}], 'currencies': {'lapis_free': 1, 'lapis_paid': 0, 'gil': 2},
                'party': {'active_deck': 0, 'decks': [{'id': 0, 'loadouts': {'7': {'equipment': gear, 'materia': []}}}]}, 'inventory': {'items': [], 'equipment': [{'item_id': 302000100, 'count': 3}]}}))
            had = mailed(anna); mails = [{'receive_type': t, 'items': [{'item_type': 21, 'item_id': int(sword), 'count': 2}, {'item_type': 60, 'item_id': 5, 'count': 1}]} for t in (0, 2)]  # 2: claimed
            (state / 'campaign.json').write_text(json.dumps({**read_save(anna), 'mailbox': mails})); assert mailed(anna) == {**had, '21:' + sword: 3, '27:5': 1}
            put = lambda copy, abilities, weapon=sword: castle(anna, CAT, weapon, copy, abilities)
            assert owned(anna)['21:' + sword] == 3 and owned(anna)['22:504230132'] == 1 and copies(read_save(anna)) == {'grown': {}, 'plain': {sword: 3}}
            assert put('', ['100080', '100080', '450870']) and put('', ['410215']) and put('1520000000', ['100080'])  # one ability may be there twice
            assert {n: x['abilities'] for n, x in copies(read_save(anna))['grown'].items()} == {'1520000000': ['100080'], '1520000001': ['410215']} and owned(anna)['21:' + sword] == 3
            special = next(a for a in CAT['castle']['only']['1100000596'])
            for bad in (('5', ['410240']), ('1520000000', []), ('1520000000', ['410240'] * 4), ('1520000000', ['1']), ('1520000000', [special]), ('1520000000', ['410240']), ('', ['450900']), ('1520000000', ['410240'], '404000200')):
                try:
                    put(*bad)
                except ValueError:
                    continue
                raise AssertionError('accepted bad Steel Castle abilities: %r' % (bad,))
            old = read_save(anna); old['exvius_equipment_growth']['items']['1520000000']['abilities'] = [{'kind': 24, 'id': '410240'}]; (state / 'campaign.json').write_text(json.dumps(old))
            assert put('1520000000', ['410240', '100080']) and put('1520000000', ['100080'])  # one it won in the game may stay
            types = {CAT['castle']['abilities'][i]['name']: CAT['castle']['abilities'][i]['types'] for i in ('450900', '410240', '450870', '916045', '914990')}
            assert types == {'HP/DEF +20%': [], 'ATK +40%': ['8', '14'], 'HP/ATK +20%': ['2', '3', '4', '10', '16'], 'ATK/MAG +20%': ['13']} and CAT['castle']['abilities']['450900']['types'] == ['9'], types
            before = (state / 'campaign.json').read_text()
            with open(anna / 'data/.lock', 'a') as playing:
                fcntl.flock(playing, fcntl.LOCK_EX); assert not put('1520000000', ['100080']) and (state / 'campaign.json').read_text() == before
            assert put('', ['100080'])  # the last plain one, which a unit wears: it then wears the enhanced one, in every party
            now = read_save(anna)
            assert copies(now)['plain'] == {} and len(copies(now)['grown']) == owned(anna)['21:' + sword] == 3 and now['inventory']['equipment'] == []
            assert now['roster'][0]['equipment']['1'] == now['party']['decks'][0]['loadouts']['7']['equipment']['1'] == '1520000002'
            now['roster'] = [{'instance_id': i, 'master_id': '100000102', 'equipment': dict(gear), 'materia': []} for i in '789']; now['party']['decks'] = []; now['exvius_equipment_growth'] = {}
            (state / 'campaign.json').write_text(json.dumps(now))  # gear that units came with is not in the list
            assert put('', ['100080']) and copies(read_save(anna))['plain'] == {sword: 2} and owned(anna)['21:' + sword] == 3
            bare = dict(gear, **{'1': '0'}); wear = lambda i: {j: {'equipment': dict(gear if i == j else bare), 'materia': []} for j in '789'}
            now['roster'] = [dict(u, equipment=dict(bare)) for u in now['roster']]; now['party']['decks'] = [{'id': 0, 'loadouts': wear('7')}, {'id': 1, 'loadouts': wear('8')}, {'id': 2, 'loadouts': None}]
            for n, want in ((2, sword), (1, '1520000000')):  # units in different parties share a copy: they keep a plain one while there is one
                now['inventory']['equipment'] = [{'item_id': int(sword), 'count': n}]; (state / 'campaign.json').write_text(json.dumps(now))
                assert owned(anna)['21:' + sword] == n and put('', ['100080']) and [d['loadouts'][i]['equipment']['1'] for d, i in zip(read_save(anna)['party']['decks'], '78')] == [want] * 2
            assert p.pin_fits(anna, '1234') is None
            p.set_pin(anna, '1234'); was = p.key(anna)
            assert p.pin_fits(anna, '1234') and not p.pin_fits(anna, '1235') and p.by_key(was) == 'Anna' and p.by_key('') is None and p.named(' anna') == 'Anna'
            p.set_pin(anna, '123456')
            assert p.by_key(was) is None
            for name in ('ANNA', '../x', '', 'x' * 21, 'me'):
                try:
                    p.new_name(name)
                except ValueError:
                    continue
                raise AssertionError('accepted a bad username: ' + name)
        hidden = set(Handler.do_POST.__code__.co_varnames) & set(globals())
        assert 'save' not in hidden and 'load' not in hidden and 'give' not in hidden, hidden  # a variable of that name would hide the function
        print('ok'); sys.exit()
    if SECRET:  # started by play.py, and closed again when nobody uses it
        def leave():
            parent = os.getppid()
            while time.time() - used < 600 and os.getppid() == parent:
                time.sleep(2)
            os._exit(0)
        threading.Thread(target=leave, daemon=True).start()
    else:
        for folder in p.players().values():
            p.publish(folder)
    http.server.ThreadingHTTPServer.request_queue_size = 128  # older Pythons keep 5 waiting; a list asks for 60 pictures at once, and those refused try again seconds later
    server = http.server.ThreadingHTTPServer(('127.0.0.1', int(os.environ.get('EDITOR_PORT', 0))), Handler)
    url = 'http://127.0.0.1:%d/' % server.server_port
    print('Friend editor: %s\nPress Control-C here to close it.' % url, flush=True)
    if 'EDITOR_PORT' not in os.environ:
        webbrowser.open(url)
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        print()
