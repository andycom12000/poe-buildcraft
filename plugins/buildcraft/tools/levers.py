"""Check a build against every power lever in skills/buildcraft/07_提升手段.md, so that no lever is found late.

usage: python tools/levers.py [--md FILE] SPEC [SPEC ...]
       python tools/levers.py --refs [FILE ...]

SPEC is what tools/measure.py takes (plan:S, FILE.xml:TITLE, FILE.xml, NAME=EXPR). For each lever of the catalog (its
ids, names and order come from the table in section 一 of 07) one line:
  OPEN    the build has a place for it and does not use it there (the places are listed)
  ?       cannot tell (the affix matcher is missing or could not account for every line); never read as used
  MANUAL  no detector; the catalog row says how to check by hand
  USED    used everywhere it applies
  N/A     no place for it, or blocked (the reason is printed)
A lever is OPEN when any one place is open. Before a report recommends upgrades, every OPEN, ? and MANUAL line gets a
measured number (the variant through measure.py) or a reason (buildcraft skill, gate 手段).

--md FILE writes the result for one SPEC as a generated Markdown table, usually <character>_手段檢查.md in the
character's folder; regenerate it after every sync of the character.
--refs FILE [FILE ...] runs over reference builds (files in the Builds folder or absolute paths): how many builds use each lever, and the item lines and
line tags no lever accounts for. A line there is a hole in the catalog until a row or a detector claims it.

Data: the engine checkout's Data/Bases, Data/Gems.lua and TreeData (paths.ENGINE_SRC); prefix and suffix counts and
tiers come from the pob MCP's affix matcher through tools/affixes.mjs (node). Without it the affix levers print ?.
"""
import argparse
import collections
import datetime
import functools
import glob
import html
import json
import os
import re
import subprocess
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

from paths import BUILDS, ENGINE_SRC, ROOT, SKILL_DIR, TOOLS  # noqa: E402

CATALOG = os.path.join(SKILL_DIR, '07_提升手段.md')
GENERATED = '<!-- 產生的檔案，請勿手動編輯 -->'
WEAPONS = ('Weapon 1', 'Weapon 2')
ARMOUR = ('Helmet', 'Body Armour', 'Gloves', 'Boots')
JEWELLERY = ('Amulet', 'Ring 1', 'Ring 2', 'Ring 3', 'Belt')
GEAR = WEAPONS + ARMOUR + JEWELLERY
FLASKS = tuple('Flask %d' % i for i in range(1, 6))
WICKER = ('Head', 'Body', 'Arm', 'Leg')
GRAFTS = ('Graft 1', 'Graft 2')
CLASSIC = ('Shaper', 'Elder', 'Crusader', 'Hunter', 'Redeemer', 'Warlord')   # eldritch currency cannot touch these
ELDRITCH = ('Searing Exarch', 'Eater of Worlds')
INFLUENCES = CLASSIC + ELDRITCH
FLAGS = ('Corrupted', 'Mirrored', 'Split', 'Fractured Item', 'Synthesised Item', 'Unreleased: true')
TIER_OPEN = 3       # an affix with two or more better tiers this base can roll counts as low (Claude's line, 07)
STATES = ('OPEN', '?', 'MANUAL', 'USED', 'N/A')


# ---------------------------------------------------------------- the catalog (single source of the ids)

def catalog_rows(text):
    """[(id, name, where)] from the table in section 一 of 07: rows whose first cell is a backticked ascii id."""
    out, inside = [], False
    for l in text.split('\n'):
        if l.startswith('## '):
            inside = l[3:].startswith('一、')
            continue
        m = re.match(r'^\|\s*`([a-z0-9_]+)`\s*\|([^|]*)\|([^|]*)\|', l)
        if inside and m:
            out.append((m.group(1), m.group(2).strip(), m.group(3).strip()))
    return out


def catalog(path=CATALOG):
    return catalog_rows(open(path, encoding='utf-8').read())


# ---------------------------------------------------------------- engine data

def _lua_blocks(text, head, close):
    return re.finditer(head + r'(.*?)' + close, text, re.S)


@functools.lru_cache(None)
def bases():
    """{base name: {type, subType, tags, socketLimit, implicit}} from Data/Bases/*.lua (first entry of a name)."""
    out = {}
    for fn in sorted(glob.glob(os.path.join(ENGINE_SRC, 'Data', 'Bases', '*.lua'))):
        text = open(fn, encoding='utf-8').read()
        for m in _lua_blocks(text, r'itemBases\["([^"]+)"\] = \{', r'\n\}'):
            name, body = m.group(1), m.group(2)
            if name in out:
                continue
            g = lambda k: (re.search(r'\n\t%s = "([^"]*)"' % k, body) or [None, None])[1]
            tags = re.search(r'\n\ttags = \{([^}]*)\}', body)
            lim = re.search(r'\n\tsocketLimit = (\d+)', body)
            out[name] = {'type': g('type'), 'subType': g('subType'), 'implicit': g('implicit'),
                         'tags': re.findall(r'(\w+) = true', tags.group(1)) if tags else [],
                         'socketLimit': int(lim.group(1)) if lim else None}
    return out


@functools.lru_cache(None)
def gems():
    """{gemId: {name, max, support, exceptional, awakened}} from Data/Gems.lua."""
    text = open(os.path.join(ENGINE_SRC, 'Data', 'Gems.lua'), encoding='utf-8').read()
    out = {}
    for m in _lua_blocks(text, r'\n\t\["(Metadata/Items/Gems/[^"]+)"\] = \{', r'\n\t\},'):
        body = m.group(2)
        name = re.search(r'\n\t\tname = "([^"]*)"', body)
        mx = re.search(r'naturalMaxLevel = (\d+)', body)
        tags = re.search(r'\n\t\ttags = \{(.*?)\n\t\t\}', body, re.S)
        t = set(re.findall(r'(\w+) = true', tags.group(1))) if tags else set()
        out[m.group(1)] = {'name': name.group(1) if name else m.group(1), 'max': int(mx.group(1)) if mx else 20,
                           'support': 'support' in t, 'exceptional': 'exceptional' in t, 'awakened': 'awakened' in t}
    return out


@functools.lru_cache(None)
def gem_names():
    return {g['name']: g for g in gems().values()}


POOL_FILES = {   # Data/<file>.lua -> pool name printed next to a line the affix matcher could not place
    'ModExplicit': 'explicit', 'ModMaster': 'bench', 'ModVeiled': 'veiled', 'ModDelve': 'delve (fossil)',
    'BeastCraft': 'beastcraft', 'ModMercenary': 'mercenary', 'ModCorrupted': 'corrupted', 'ModEldritch': 'eldritch',
    'ModSynthesis': 'synthesis', 'ModScourge': 'scourge', 'ModFoulborn': 'foulborn', 'Crucible': 'crucible',
    'ModItemExclusive': 'unique or base implicit', 'ModNecropolis': 'necropolis', 'ModJewel': 'jewel',
    'ModJewelAbyss': 'abyss jewel', 'ModJewelCluster': 'cluster jewel', 'ModJewelCharm': 'charm', 'ModFlask': 'flask',
    'ModTincture': 'tincture', 'ModGraft': 'graft',
}
INFLUENCE_KEY = re.compile(r'"\w+_(shaper|elder|crusader|basilisk|eyrie|adjudicator)"')
NUMBER = re.compile(r'[+-]?\(?[+-]?\d+(?:\.\d+)?(?:-[+-]?\d+(?:\.\d+)?)?\)?')


def template(line):
    """A mod line with every number or (low-high) range as #, tags and case dropped."""
    return NUMBER.sub('#', re.sub(r'^(\{[^}]*\})+', '', line)).strip().lower()


@functools.lru_cache(None)
def pool_index():
    """{template: set of (pool, 'Prefix'|'Suffix'|'')} over the mod files of POOL_FILES; an explicit mod spawned only
    on influenced bases counts as pool 'influence'."""
    out = {}
    for fn, pool in POOL_FILES.items():
        path = os.path.join(ENGINE_SRC, 'Data', fn + '.lua')
        if not os.path.isfile(path):
            continue
        for l in open(path, encoding='utf-8'):
            # keyed entries ('\t["Id"] = { ... }') and the bench's list entries ('\t{ type = ... }')
            if not l.startswith(('\t["', '\t{')) or 'statOrder' not in l:
                continue
            kind = re.search(r'\btype = "(Prefix|Suffix)"', l)
            head = l.split('statOrder')[0]
            head = head.split('= {', 1)[-1] if l.startswith('\t["') else head[2:]
            head = re.sub(r'\b(type|affix|group) = "[^"]*",|\bmodTags = \{[^}]*\},', '', head)
            name = 'influence' if pool == 'explicit' and INFLUENCE_KEY.search(l) else pool
            for t in re.findall(r'"((?:[^"\\]|\\.)*)"', head):
                out.setdefault(template(t), set()).add((name, kind.group(1) if kind else ''))
    return out


@functools.lru_cache(None)
def pools():
    """{template: set of pool names}."""
    return {k: {p for p, _ in v} for k, v in pool_index().items()}


def affix_type(line, pool=None):
    """'Prefix' or 'Suffix' when every entry of the line's template (in POOL, or anywhere) agrees, else None."""
    kinds = {k for p, k in pool_index().get(template(line), ()) if k and (pool is None or p == pool)}
    return kinds.pop() if len(kinds) == 1 else None


def pool_of(line):
    return '/'.join(sorted(pools().get(template(line), ()))) or 'no pool'


@functools.lru_cache(None)
def tree_nodes(version):
    """{node id: {socket, charm, asc, start}} from TreeData/<version>/tree.lua (the latest one when missing).
    version comes from someone else's build file: only a plain tree folder name ('3_26', '3_25_ruthless_alternate')
    is used, so an absolute or UNC path in treeVersion never reaches the file system."""
    path = None
    if version and re.fullmatch(r'\d+_\d+(?:_[a-z]+)*', version):
        path = os.path.join(ENGINE_SRC, 'TreeData', version, 'tree.lua')
    if not path or not os.path.isfile(path):
        vers = [d for d in os.listdir(os.path.join(ENGINE_SRC, 'TreeData')) if re.match(r'^\d+_\d+$', d)]
        latest = max(vers, key=lambda d: tuple(int(x) for x in d.split('_')))
        path = os.path.join(ENGINE_SRC, 'TreeData', latest, 'tree.lua')
    with open(path, encoding='utf-8') as f:
        text = f.read()
    out = {}
    # one node per entry at depth 2 of the nodes table. 3.30 writes `\t\t[123] = {`; 3.29 and older
    # `        [123]= {` (8 spaces, no space before =)
    for m in re.finditer(r'\n(\t\t|[ ]{8})\[(\d+)\] ?= \{(.*?)\n\1\},', text, re.S):
        body = m.group(3)
        socket = re.search(r'\["isJewelSocket"\] ?= true', body) is not None
        asc = re.search(r'\["ascendancyName"\] ?= "([^"]*)"', body)
        if socket or asc:
            name = re.search(r'\["name"\] ?= "([^"]*)"', body)
            out[int(m.group(2))] = {'socket': socket,
                                    'charm': bool(name and 'Charm' in name.group(1)),
                                    'asc': asc.group(1) if asc else None,
                                    'start': re.search(r'\["isAscendancyStart"\] ?= true', body) is not None,
                                    'bloodline': re.search(r'\["isBloodline"\] ?= true', body) is not None}
    return out


# ---------------------------------------------------------------- the build

class Item:
    def __init__(self, raw):
        lines = [html.unescape(l.strip()) for l in raw.split('\n')]
        lines = [l for l in lines if l and not l.startswith('<')]
        self.rarity = lines[0].split(':', 1)[1].strip() if lines and lines[0].startswith('Rarity:') else ''
        self.name = lines[1] if len(lines) > 1 else ''
        k = next((i for i, l in enumerate(lines) if re.match(r'^Implicits: \d+$', l)), len(lines))
        head = lines[:k]
        n = int(lines[k].split(': ')[1]) if k < len(lines) else 0
        self.implicits = lines[k + 1:k + 1 + n]
        rest = lines[k + 1 + n:]
        self.flags = {l for l in rest if l in FLAGS} | {l for l in head if l in FLAGS}
        self.explicits = [l for l in rest if l not in FLAGS]
        self.head = head
        hv = lambda key: next((l.split(':', 1)[1].strip() for l in head if l.startswith(key + ':')), None)
        self.ilvl = int(hv('Item Level') or 0) or 86
        q = hv('Quality')
        self.quality = int(q) if q and q.lstrip('-').isdigit() else None
        self.catalyst = hv('Catalyst')
        cq = hv('CatalystQuality')
        self.catalyst_q = int(cq) if cq and cq.isdigit() else 0
        self.sockets = hv('Sockets') or ''
        self.influences = {l[:-5] for l in head if l.endswith(' Item') and l[:-5] in INFLUENCES}
        self.corrupted = 'Corrupted' in self.flags
        self.base = self._base(head)
        b = bases().get(self.base, {})
        self.type, self.subtype, self.tags = b.get('type'), b.get('subType'), b.get('tags', [])
        self.socket_limit, self.base_implicit = b.get('socketLimit'), b.get('implicit')

    def _base(self, head):
        if self.rarity in ('RARE', 'UNIQUE', 'RELIC') and len(head) > 2 and head[2] in bases():
            return head[2]
        name = re.sub(r'^Superior ', '', self.name)
        if name in bases():
            return name
        found = [b for b in bases() if b in name]
        return max(found, key=len) if found else (head[2] if len(head) > 2 else name)

    @property
    def unique(self):
        return self.rarity in ('UNIQUE', 'RELIC')

    def label(self):
        return self.name if self.unique else self.base


class Build:
    def __init__(self, xml):
        self.xml = xml
        bh = re.search(r'<Build\b[^>]*>', xml)
        self.battr = dict(re.findall(r'(\w+)="([^"]*)"', bh.group(0))) if bh else {}
        items = {int(i): Item(body) for i, body in re.findall(r'<Item id="(\d+)"[^>]*>(.*?)</Item>', xml, re.S)}
        iset = re.search(r'<ItemSet\b[^>]*>(.*?)</ItemSet>', xml, re.S)
        slots = re.findall(r'<Slot\b([^>]*)/>', iset.group(1) if iset else xml)
        self.slots = {}
        for a in slots:
            d = dict(re.findall(r'(\w+)="([^"]*)"', a))
            iid = int(d.get('itemId', 0) or 0)
            if iid and iid in items and 'Swap' not in d.get('name', ''):
                self.slots[html.unescape(d['name'])] = items[iid]
        spec = re.search(r'<Spec\b[^>]*>', xml)
        self.sattr = dict(re.findall(r'(\w+)="([^"]*)"', spec.group(0))) if spec else {}
        self.nodes = {int(x) for x in self.sattr.get('nodes', '').split(',') if x.strip().isdigit()}
        self.jewels = [(int(n), items[int(i)]) for i, n in re.findall(r'<Socket itemId="(\d+)" nodeId="(\d+)"/>', xml)
                       if int(i) in items]
        self.overrides = [html.unescape(x) for x in re.findall(r'<Override\b[^>]*\bdn="([^"]*)"', xml)]
        self.inputs = dict(re.findall(r'<Input name="(\w+)" (?:string|number|boolean)="([^"]*)"', xml))
        sset = re.search(r'<SkillSet\b[^>]*>(.*?)</SkillSet>', xml, re.S)
        body = sset.group(1) if sset else (re.search(r'<Skills\b[^>]*>(.*?)</Skills>', xml, re.S) or [None, ''])[1]
        self.groups = []
        for head, inner in re.findall(r'<Skill\b([^>]*)>(.*?)</Skill>', body, re.S):
            g = dict(re.findall(r'(\w+)="([^"]*)"', head))
            g['gems'] = [dict(re.findall(r'(\w+)="([^"]*)"', x)) for x in re.findall(r'<Gem\b([^>]*)/>', inner)]
            for gem in g['gems']:
                gem['nameSpec'] = html.unescape(gem.get('nameSpec', ''))
            self.groups.append(g)
        try:
            self.main = self.groups[int(self.battr.get('mainSocketGroup', '1')) - 1]
        except (IndexError, ValueError):
            self.main = None
        self._affix = None

    def gear(self, names=GEAR):
        return [(s, self.slots[s]) for s in names if s in self.slots]

    def gem_info(self, gem):
        return gems().get(gem.get('gemId')) or gem_names().get(gem['nameSpec']) or {}

    def affix(self):
        """{slot: matcher result} for the rare gear, None when the matcher could not run."""
        if self._affix is None:
            want = [(s, it) for s, it in self.gear() if it.rarity == 'RARE']
            self._affix = classify([{'key': s, 'lines': it.explicits, 'tags': it.tags, 'ilvl': it.ilvl}
                                    for s, it in want]) if want else {}
        return self._affix


def _mcp_root():
    try:
        args = json.load(open(os.path.join(ROOT, '.mcp.json'), encoding='utf-8'))['mcpServers']['pob']['args']
        return os.path.dirname(os.path.dirname(args[0]))
    except (OSError, KeyError, IndexError, ValueError):
        return None


def classify(items):
    """tools/affixes.mjs over items; {key: result}, or None when node, the pob MCP or the data is missing."""
    root = _mcp_root()
    if not root or not os.path.isdir(root):
        return None
    try:
        p = subprocess.run(['node', os.path.join(TOOLS, 'affixes.mjs'), root], input=json.dumps(items),
                           capture_output=True, text=True, encoding='utf-8', timeout=120,
                           env=dict(os.environ, POB_PATH=ENGINE_SRC))
    except (OSError, subprocess.TimeoutExpired):
        return None
    if p.returncode != 0:
        return None
    try:
        return {r['key']: r for r in json.loads(p.stdout)}
    except ValueError:
        return None


# ---------------------------------------------------------------- detectors: each returns [(state, place, note)]

def recount(r):
    """(prefixes, suffixes, note) from one reading of the matcher when it would not commit to open counts: a crafted
    affix takes its type from the bench table, an unmatched line the type its mod pools agree on; (None, None, '')
    when an unmatched line has no single type."""
    p = x = 0
    for a in r['affixes']:
        kind = (affix_type(a['lines'][0], 'bench') if a['crafted'] else None) or a['type']
        p, x = (p + 1, x) if kind == 'Prefix' else (p, x + 1)
    for l in r['unmatched']:
        kind = affix_type(l)
        if kind is None:
            return None, None, ''
        p, x = (p + 1, x) if kind == 'Prefix' else (p, x + 1)
    return p, x, ' (one reading)'


def filled(r):
    """(prefixes, suffixes, note) of one matcher result; p is None when it cannot be told."""
    if r['openPrefixes'] is not None and r['openSuffixes'] is not None:
        return 3 - r['openPrefixes'], 3 - r['openSuffixes'], ''
    return recount(r)


def d_affix_count(b):
    res, out = b.affix(), []
    for s, it in b.gear():
        if it.rarity != 'RARE':
            continue
        r = (res or {}).get(s)
        if r is None:
            out.append(('?', s, 'affix matcher unavailable'))
            continue
        p, x, note = filled(r)
        if p is None or p > 3 or x > 3:
            un = '; '.join('%s [%s]' % (l, pool_of(l)) for l in r['unmatched'])
            out.append(('?', s, '%d prefixes, %d suffixes matched; %s'
                        % (r['prefixes'], r['suffixes'], ('unmatched: ' + un) if un else 'more than one reading')))
        elif p < 3 or x < 3:
            out.append(('OPEN', s, '%d open prefix, %d open suffix%s' % (3 - p, 3 - x, note)))
        else:       # full in one reading only: another reading may leave a slot, so never read as used
            out.append(('?' if note else 'USED', s, '3/3' + note))
    for n, it in b.jewels:
        if it.rarity == 'RARE' and 'Cluster' not in it.base:
            k = len(it.explicits)
            out.append(('OPEN' if k < 4 else 'USED', 'jewel %s' % it.name, '%d of 4 affixes' % k))
    return out


def d_affix_tier(b):
    res, out = b.affix(), []
    for s, it in b.gear():
        if it.rarity != 'RARE':
            continue
        r = (res or {}).get(s)
        if r is None:
            out.append(('?', s, 'affix matcher unavailable'))
            continue
        low = ['%s (tier %d of %d)' % (a['lines'][0], a['rank'], a['tiers']) for a in r['affixes']
               if a['rank'] and a['rank'] >= TIER_OPEN]
        unknown = [a['lines'][0] for a in r['affixes'] if not a['crafted'] and a['rank'] is None]
        if low:
            out.append(('OPEN', s, '; '.join(low)))
        elif unknown:
            out.append(('?', s, 'no tier found for: ' + '; '.join(unknown)))
        else:
            out.append(('USED', s, 'every rolled affix in the top %d tiers' % (TIER_OPEN - 1)))
    return out


def d_bench_craft(b):
    res, out = b.affix(), []
    for s, it in b.gear():
        if it.rarity != 'RARE':
            continue
        if any(l.startswith('{crafted}') for l in it.explicits):
            out.append(('USED', s, ''))
            continue
        r = (res or {}).get(s)
        p, x, note = filled(r) if r else (None, None, '')
        if p is None or p > 3 or x > 3:
            out.append(('?', s, 'no craft; open slots unknown'))
        elif p < 3 or x < 3:
            out.append(('OPEN', s, 'no craft and a slot is open' + note))
        else:
            out.append(('?' if note else 'N/A', s, 'no craft; full: a craft means replacing a rolled affix' + note))
    return out


def d_influence(b):
    out = []
    for s, it in b.gear():
        if it.unique:
            continue
        have = sorted(it.influences & set(CLASSIC))
        if have:
            out.append(('USED', s, ', '.join(have)))
        elif it.influences & set(ELDRITCH):
            out.append(('OPEN', s, 'has eldritch implicits: an influenced base gives them up'))
        else:
            out.append(('OPEN', s, 'no influence'))
    return out


def exclusive_pool(line):
    """The pools of a line that neither the plain explicit pool nor the bench can give, '' when it is ordinary."""
    got = pools().get(template(line), set())
    if line.startswith('{crafted}') or {'explicit', 'bench'} & got or not got:
        return ''       # no pool at all: PoB leaves out lines it does not calculate (item rarity), not a lever
    return '/'.join(sorted(got - {'unique or base implicit'})) or 'unique or base implicit'


def d_exclusive_mods(b):
    """Lines on the rare gear that come from a pool ordinary crafting does not reach (influence, veiled, fossil,
    beastcraft, mercenary, essence-only and so on); always ends MANUAL, since whether such a mod would beat a current
    line is a measurement."""
    out = []
    for s, it in b.gear():
        if it.rarity != 'RARE':
            continue
        got = ['%s [%s]' % (l, p) for l in it.explicits for p in [exclusive_pool(l)] if p]
        if got:
            out.append(('USED', s, '; '.join(got)))
    out.append(('MANUAL', 'rare gear', 'compare essence, fossil, veiled, beastcraft and mercenary mods per slot'))
    return out


def d_eldritch(b):
    out = []
    for s, it in b.gear(ARMOUR):
        have = it.influences & set(ELDRITCH)
        if it.unique:
            out.append(('N/A', s, 'unique'))
        elif it.corrupted:
            out.append(('N/A', s, 'corrupted'))
        elif it.influences & set(CLASSIC):
            out.append(('N/A', s, 'has %s influence' % ', '.join(sorted(it.influences & set(CLASSIC)))))
        elif len(have) == 2:
            # the influence lines alone do not mean the implicits are there (an item made in PoB carries the lines
            # with Implicits: 0)
            eld = len(it.implicits) - (1 if it.base_implicit else 0)
            if eld <= 0:
                out.append(('OPEN', s, 'marked Exarch and Eater but no eldritch implicit'))
            elif eld == 1:
                out.append(('?', s, 'marked Exarch and Eater but one implicit line: check the item'))
            else:
                out.append(('USED', s, 'both'))
        else:
            out.append(('OPEN', s, 'missing %s' % ' and '.join(e for e in ELDRITCH if e not in have)))
    return out


def d_corruption(b):
    out = []
    for s, it in b.gear() + [('jewel %s' % it.name, it) for _, it in b.jewels]:
        if it.corrupted:
            out.append(('USED', s, ''))
        elif 'Mirrored' in it.flags:
            out.append(('N/A', s, 'mirrored'))
        else:
            out.append(('OPEN', s, 'not corrupted'))
    return out


def d_anoint(b):
    it = b.slots.get('Amulet')
    if it is None:
        return [('OPEN', 'Amulet', 'no amulet')]
    if 'Talisman' in it.base:
        return [('N/A', 'Amulet', 'talismans cannot be anointed (3.29)')]
    if any('Allocates ' in l for l in it.implicits):
        return [('USED', 'Amulet', next(l for l in it.implicits if 'Allocates ' in l).replace('{crafted}', ''))]
    return [('OPEN', 'Amulet', 'no anoint')]


def _enchant(b, names):
    out = []
    for s, it in b.gear(names):
        en = [l.replace('{crafted}', '') for l in it.implicits if l.startswith('{crafted}') and 'Allocates ' not in l]
        out.append(('USED', s, en[0]) if en else ('OPEN', s, 'no enchant'))
    return out


LAB_GONE = ('none listed in the 3.30 league (helmet with the main skill enchant, 2026-12-08) and none on the 12 '
            'reference builds: probably not obtainable; recheck next league')


def d_lab_enchant(b):
    return [(st, s, note) if st == 'USED' else ('N/A', s, LAB_GONE)
            for st, s, note in _enchant(b, ('Helmet', 'Boots', 'Gloves'))]


def d_other_enchant(b):
    return _enchant(b, ('Weapon 1', 'Body Armour', 'Belt'))


def d_quality(b):
    out = []
    for s, it in b.gear(WEAPONS + ARMOUR):
        if it.type in ('Quiver',) or it.quality is None and it.type is None:
            continue
        q = it.quality or 0
        if q >= 20:
            out.append(('USED', s, '%d%%' % q))
        elif it.corrupted:
            out.append(('N/A', s, '%d%%, corrupted' % q))
        else:
            out.append(('OPEN', s, '%d%%' % q))
    return out


def d_catalyst(b):
    out = []
    for s, it in b.gear(JEWELLERY):
        if it.catalyst_q >= 20:
            out.append(('USED', s, '%s %d%%' % (it.catalyst, it.catalyst_q)))
        elif it.corrupted:
            out.append(('?', s, 'corrupted; whether a catalyst still applies is unverified'))
        else:
            out.append(('OPEN', s, '%s %d%%' % (it.catalyst, it.catalyst_q) if it.catalyst else 'no catalyst'))
    return out


def _flasks(b):
    return [(s, it) for s, it in b.gear(FLASKS)]


def d_flask_quality(b):
    out = []
    for s, it in _flasks(b):
        q = it.quality or 0
        out.append(('USED', s, '%d%%' % q) if q >= 20 else ('N/A', s, 'corrupted') if it.corrupted
                   else ('OPEN', s, '%d%% (%s)' % (q, it.base)))
    return out


def d_flask_affix(b):
    out = []
    for s, it in _flasks(b):
        if it.unique:
            out.append(('N/A', s, 'unique'))
            continue
        name = re.sub(r'^Superior ', '', it.name)
        pre = name.split(it.base)[0].strip() if it.base in name else ''
        suf = name.split(it.base)[1].strip() if it.base in name else ''
        miss = [w for w, have in (('prefix', pre), ('suffix', suf.startswith('of '))) if not have]
        out.append(('OPEN', s, 'no %s (%s)' % (' or '.join(miss), it.base)) if miss else ('USED', s, ''))
    return out


def d_flask_enchant(b):
    out = []
    for s, it in _flasks(b):
        if it.type == 'Tincture':
            continue
        en = [l.replace('{crafted}', '') for l in it.implicits if l.startswith('{crafted}')]
        out.append(('USED', s, en[0]) if en else ('OPEN', s, 'no enchant (%s)' % it.base))
    return out


def d_tincture(b):
    t = [s for s, it in _flasks(b) if it.type == 'Tincture']
    return [('USED', ', '.join(t), '')] if t else [('OPEN', 'flask slots', 'no tincture')]


def _active_gems(b):
    for g in b.groups:
        if g.get('enabled', 'true') != 'true':
            continue
        for gem in g['gems']:
            if gem.get('enabled', 'true') == 'true' and gem.get('nameSpec'):
                yield g, gem


def d_gem_level(b):
    out = []
    for g, gem in _active_gems(b):
        mx = b.gem_info(gem).get('max', 20)
        lv = int(gem.get('level', 0) or 0)
        out.append(('USED' if lv >= mx else 'OPEN', '%s (%s)' % (gem['nameSpec'], g.get('slot', '-')), '%d/%d' % (lv, mx)))
    return out


def d_gem_quality(b):
    out = []
    for g, gem in _active_gems(b):
        q = int(gem.get('quality', 0) or 0)
        out.append(('USED' if q >= 20 else 'OPEN', '%s (%s)' % (gem['nameSpec'], g.get('slot', '-')), '%d%%' % q))
    return out


def d_gem_corrupt(b):
    if not b.main:
        return [('?', 'main group', 'no main socket group')]
    out = []
    for gem in b.main['gems']:
        if gem.get('enabled', 'true') != 'true' or not gem.get('nameSpec'):
            continue
        mx = b.gem_info(gem).get('max', 20)
        lv, q = int(gem.get('level', 0) or 0), int(gem.get('quality', 0) or 0)
        out.append(('USED' if lv > mx or q > 20 else 'OPEN', gem['nameSpec'], 'level %d, quality %d%%' % (lv, q)))
    return out


def d_support_tier(b):
    if not b.main:
        return [('?', 'main group', 'no main socket group')]
    out, names = [], gem_names()
    sup = [gem for gem in b.main['gems'] if b.gem_info(gem).get('support') and gem.get('enabled', 'true') == 'true']
    for gem in sup:
        info, name = b.gem_info(gem), gem['nameSpec']
        better = [n for n in ('Greater ' + name, 'Awakened ' + name)
                  if n in names and (names[n]['exceptional'] or n.startswith('Greater '))]
        if info.get('exceptional'):
            out.append(('USED', name, 'exceptional'))
        elif better:
            out.append(('OPEN', name, 'has ' + ', '.join(better)))
    if not any(st == 'USED' for st, _, _ in out):
        n = sum(1 for g in gems().values() if g['exceptional'] and g['support'])
        out.append(('OPEN', 'main group', 'no exceptional support (PoB tags %d supports exceptional)' % n))
    return out


def d_imbued(b):
    if not b.main:
        return [('?', 'main group', 'no main socket group')]
    v = b.main.get('imbuedSupport')
    return [('USED', 'main group', v)] if v else [('OPEN', 'main group', 'no imbued support')]


def _main_active(b):
    act = [gem for gem in (b.main or {}).get('gems', []) if not b.gem_info(gem).get('support')]
    try:
        return act[int((b.main or {}).get('mainActiveSkill', '1')) - 1]
    except (IndexError, ValueError):
        return act[0] if act else None


def d_transfigured(b):
    gem = _main_active(b)
    if gem is None:
        return [('?', 'main skill', 'not found')]
    name = gem['nameSpec']
    root = name.split(' of ')[0]
    alts = sorted(n for n in gem_names() if n.startswith(root + ' of ') and n != name)
    if name != root:
        return [('USED', name, 'transfigured')]
    return [('OPEN', name, ', '.join(alts))] if alts else [('N/A', name, 'no transfigured version')]


def d_links(b):
    if not b.main:
        return [('?', 'main group', 'no main socket group')]
    slot = b.main.get('slot')
    it = b.slots.get(slot)
    n = len([g for g in b.main['gems'] if g.get('enabled', 'true') == 'true'])
    lim = it.socket_limit if it else None
    if lim is None:
        return [('?', slot or 'main group', '%d gems, socket limit unknown' % n)]
    return [('OPEN' if n < lim else 'USED', slot, '%d of %d' % (n, lim))]


def d_empty_sockets(b):
    """Gem sockets on the gear with no gem in them (abyssal sockets are the abyss lever)."""
    out = []
    for s, it in b.gear():
        n = len(re.findall(r'[RGBW]', it.sockets))
        if not n:
            continue
        gems = sum(len([x for x in g['gems'] if x.get('nameSpec')]) for g in b.groups
                   if g.get('slot') == s and not g.get('source'))
        out.append(('OPEN', s, '%d of %d sockets empty' % (n - gems, n)) if gems < n else ('USED', s, '%d/%d' % (gems, n)))
    return out


def d_jewel_socket(b):
    t = tree_nodes(b.sattr.get('treeVersion'))
    filled = {n for n, _ in b.jewels}
    empty = [n for n in b.nodes if t.get(n, {}).get('socket') and not t[n]['charm'] and n not in filled]
    if empty:
        return [('OPEN', 'tree', '%d allocated socket(s) empty: %s' % (len(empty), ', '.join(map(str, sorted(empty)))))]
    return [('USED', 'tree', '%d jewel(s)' % len(filled))]


def _jewel_kind(b, test, what):
    have = [it.label() for _, it in b.jewels if test(it)]
    return [('USED', 'tree', ', '.join(have))] if have else [('OPEN', 'tree', 'no ' + what)]


def d_cluster_jewel(b):
    return _jewel_kind(b, lambda it: 'Cluster Jewel' in it.base, 'cluster jewel')


def d_timeless_jewel(b):
    return _jewel_kind(b, lambda it: 'Timeless Jewel' in it.base, 'timeless jewel')


def d_unique_jewel(b):
    return _jewel_kind(b, lambda it: it.unique and 'Timeless Jewel' not in it.base, 'unique jewel')


def d_abyss(b):
    out = []
    for s, it in b.gear():
        a = it.sockets.count('A')
        if a:
            got = len([1 for k in range(1, 7) if '%s Abyssal Socket %d' % (s, k) in b.slots])
            out.append(('USED' if got >= a else 'OPEN', s, '%d of %d abyssal socket(s) filled' % (got, a)))
    return out or [('OPEN', 'gear', 'no abyssal socket')]


def d_charm(b):
    t = tree_nodes(b.sattr.get('treeVersion'))
    filled = {n for n, _ in b.jewels}
    cs = [n for n in b.nodes if t.get(n, {}).get('charm')]
    if not cs:
        return [('N/A', 'tree', 'no charm socket allocated')]
    return [('USED' if n in filled else 'OPEN', 'charm socket %d' % n, '') for n in cs]


def d_tattoo(b):
    t = [o for o in b.overrides if o.startswith('Tattoo')]
    return [('USED', 'tree', '%d tattoo(s)' % len(t))] if t else [('OPEN', 'tree', 'no tattoo')]


def d_runegraft(b):
    t = [o for o in b.overrides if o.startswith('Runegraft')]
    return [('USED', 'tree', ', '.join(t))] if t else [('OPEN', 'tree', 'no runegraft')]


def d_ascendancy(b):
    # a bloodline spends the same 8 points: 6 class points plus 2 bloodline points is a full ascendancy
    t = tree_nodes(b.sattr.get('treeVersion'))
    picked = [x for x in b.nodes if t.get(x, {}).get('asc') and not t[x]['start']]
    pts = collections.Counter(t[x]['asc'] for x in picked if not t[x]['bloodline'])
    blood = sum(1 for x in picked if t[x]['bloodline'])
    n = (pts.most_common(1)[0][1] if pts else 0) + blood
    return [('USED' if n >= 8 else 'OPEN', 'ascendancy',
             '%d of 8 points' % n + (', %d of them in a bloodline' % blood if blood else ''))]


def d_bloodline(b):
    # older files allocate bloodline nodes without the class id, sometimes on a tree version that has no such node
    for t in (tree_nodes(b.sattr.get('treeVersion')), tree_nodes(None)):
        got = collections.Counter(t[x]['asc'] for x in b.nodes
                                  if t.get(x, {}).get('bloodline') and not t[x]['start'])
        if got:
            return [('USED', 'tree', ', '.join('%s %d point(s)' % kv for kv in sorted(got.items())))]
    v = b.sattr.get('secondaryAscendClassId')
    if v not in (None, '', '0', 'nil'):
        # a character import or a ladder export can carry a bloodline class id with no
        # point in it (2026-12-10: 8 of 10 ladder files, and the user's own sync)
        return [('OPEN', 'tree', 'class id %s selected, no point allocated' % v)]
    return [('OPEN', 'tree', 'none')]


def d_bandit(b):
    v = b.inputs.get('bandit') or b.battr.get('bandit')
    if not v:
        return [('?', 'bandit', 'not stored')]
    return [('USED', 'bandit', 'kill all (2 passive points)' if v in ('None', 'Eramir') else 'help ' + v)]


def d_pantheon(b):
    out = []
    for k, w in (('pantheonMajorGod', 'major'), ('pantheonMinorGod', 'minor')):
        v = b.inputs.get(k) or b.battr.get(k)
        out.append(('USED', w, v) if v and v != 'None' else ('OPEN', w, 'none'))
    return out


def d_wickerman(b):
    if '3_30' not in (b.sattr.get('treeVersion') or ''):
        return [('N/A', 'Wickerman', 'tree version is %s, not 3.30: save the file in the current PoB to check'
                 % (b.sattr.get('treeVersion') or 'unknown'))]
    return [('USED', s, b.slots[s].name) if s in b.slots else ('OPEN', s, 'empty') for s in WICKER]


def d_graft(b):
    got = [s for s in GRAFTS if s in b.slots]
    if got:
        return [('USED', s, b.slots[s].name) for s in got]
    return [('N/A', 'Graft slots', 'PoB shows them on 3.27 trees only; 3.28 stopped growing grafts')]


def d_ring3(b):
    it = b.slots.get('Ring 3')
    return [('USED', 'Ring 3', it.label())] if it else [('N/A', 'Ring 3', 'needs a +1 ring slot source')]


DETECTORS = {
    'affix_count': d_affix_count, 'affix_tier': d_affix_tier, 'bench_craft': d_bench_craft, 'influence': d_influence,
    'exclusive_mods': d_exclusive_mods, 'roll_value': None,
    'eldritch': d_eldritch, 'corruption': d_corruption, 'base_implicit': None,
    'anoint': d_anoint, 'lab_enchant': d_lab_enchant, 'other_enchant': d_other_enchant,
    'quality': d_quality, 'catalyst': d_catalyst,
    'flask_affix': d_flask_affix, 'flask_quality': d_flask_quality, 'flask_enchant': d_flask_enchant,
    'tincture': d_tincture,
    'gem_level': d_gem_level, 'gem_quality': d_gem_quality, 'gem_corrupt': d_gem_corrupt,
    'support_tier': d_support_tier, 'imbued': d_imbued, 'transfigured': d_transfigured, 'links': d_links,
    'empty_sockets': d_empty_sockets,
    'socket_colour': None,
    'jewel_socket': d_jewel_socket, 'cluster_jewel': d_cluster_jewel, 'timeless_jewel': d_timeless_jewel,
    'unique_jewel': d_unique_jewel, 'abyss': d_abyss, 'charm': d_charm, 'tattoo': d_tattoo, 'runegraft': d_runegraft,
    'mastery': None, 'tree_path': None,
    'ascendancy': d_ascendancy, 'bloodline': d_bloodline, 'bandit': d_bandit, 'pantheon': d_pantheon,
    'mercenary': None, 'wickerman': d_wickerman, 'graft': d_graft, 'ring3': d_ring3,
    'buffs': None, 'unique_variant': None,
}


# ---------------------------------------------------------------- running it

def overall(findings):
    if not findings:
        return 'N/A'
    return min((f[0] for f in findings), key=STATES.index)


def audit(xml, rows=None):
    """[(id, name, state, findings)] in catalog order."""
    b = Build(xml)
    out = []
    for lid, name, _ in rows or catalog():
        fn = DETECTORS.get(lid)
        if fn is None:
            out.append((lid, name, 'MANUAL', []))
            continue
        try:
            f = fn(b)
        except Exception as e:      # a detector bug must read as "cannot tell", never as used
            f = [('?', 'detector', '%s: %s' % (type(e).__name__, e))]
        out.append((lid, name, overall(f) if f else 'N/A', f))
    return out


def open_line(xml, rows=None):
    """One line for measure.py: the ids that are OPEN or ?, MANUAL counted."""
    res = audit(xml, rows)
    op = [lid for lid, _, st, _ in res if st == 'OPEN']
    un = [lid for lid, _, st, _ in res if st == '?']
    man = len([1 for _, _, st, _ in res if st == 'MANUAL'])
    return 'open %d: %s%s; manual %d' % (len(op), ', '.join(op), ('; cannot tell: ' + ', '.join(un)) if un else '', man)


def fmt(res):
    lines = []
    for lid, name, st, f in res:
        lines.append('%-6s %-15s %s' % (st, lid, name))
        for s in STATES:
            group = ['%s%s' % (p, (' (%s)' % n) if n else '') for st2, p, n in f if st2 == s]
            if group and (s != 'USED' or st != 'USED' or len(group) <= 3):
                lines.append('         %-6s %s' % (s, '; '.join(group)))
    return '\n'.join(lines)


def md_table(res, spec, date, name):
    head = [GENERATED, '', '產生日期：%s　指令：`python tools/levers.py --md %s %s`' % (date, name, spec), '',
            '每一列的意思和怎麼評估：buildcraft plugin 的 `07_提升手段.md`。OPEN、?、MANUAL 每一列在給升級建議之前都要量過或寫出不做的理由。', '',
            '| ID | 手段 | 狀態 | 位置 |', '|---|---|---|---|']
    for lid, name, st, f in res:
        where = '; '.join('%s %s%s' % (s, p, (' (%s)' % n) if n else '') for s, p, n in f if s != 'USED' or st == 'USED')
        head.append('| `%s` | %s | %s | %s |' % (lid, name, st, where.replace('|', '/')[:400] or '-'))
    return '\n'.join(head) + '\n'


# ---------------------------------------------------------------- --refs: what the catalog does not claim

CLAIMED_TAGS = ('{crafted}', '{range:', '{fractured}', '{variant:', '{tags:')


def base_implicits(name):
    """Templates of the implicit lines of a base and its variants ("Two-Stone Ring (Fire/Cold)")."""
    out = set()
    for n, b in bases().items():
        if n == name or n.startswith(name + ' ('):
            out |= {template(x) for x in re.split(r'\\n|\n', b.get('implicit') or '') if x}
    return out


def unclaimed(b):
    """[(where, text)] item lines and line tags no detector accounts for. Flask implicits come from the base (PoB's
    wording of them differs from the item text), so they are skipped."""
    out = []
    for s, it in b.gear() + b.gear(FLASKS) + [('jewel', it) for _, it in b.jewels]:
        base = base_implicits(it.base)
        for l in it.implicits:
            if l.startswith('{crafted}') or it.corrupted or it.influences & set(ELDRITCH) or template(l) in base \
                    or 'Cluster' in it.base or it.unique or it.type == 'Flask':
                continue
            out.append((s, 'implicit: ' + l))
        for l in it.explicits + it.implicits:
            for tag in re.findall(r'\{(\w+)', l):
                if '{' + tag not in ''.join(CLAIMED_TAGS):
                    out.append((s, 'line tag {%s}: %s' % (tag, l)))
        for h in it.head[2:]:
            if h.endswith(' Item') and h[:-5] not in INFLUENCES:
                out.append((s, 'item line: ' + h))
    return out


def refs(files):
    """Per lever, how many of the builds use it in at least one place; then the lines no lever claims."""
    rows = catalog()
    used = {lid: 0 for lid, _, _ in rows}
    holes = {}
    for fn in files:
        import pobxml as L
        whole = L.load(fn)
        titles = L.loadout_titles(whole)
        xml = L.cut_loadout(whole, titles[0]) if len(titles) > 1 else whole
        for lid, _, _, f in audit(xml, rows):
            used[lid] += any(st == 'USED' for st, _, _ in f)
        for where, text in unclaimed(Build(xml)):
            holes.setdefault(text, set()).add(os.path.basename(fn))
    print('%d build(s): %s' % (len(files), ', '.join(os.path.basename(f) for f in files)))
    print('builds that use the lever in at least one place:')
    for lid, name, _ in rows:
        print('%-15s %2d used  %s' % (lid, used[lid], name))
    print('\nlines no lever claims (%d):' % len(holes))
    for text, who in sorted(holes.items(), key=lambda kv: -len(kv[1])):
        print('  %2d  %s' % (len(who), text[:120]))


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument('specs', nargs='*')
    ap.add_argument('--md', metavar='FILE', help='write the result of the one SPEC as a generated Markdown table')
    ap.add_argument('--refs', action='store_true', help='run over the reference build files given')
    a = ap.parse_args(argv)
    if a.refs:
        if not a.specs:
            ap.error('--refs needs the reference build files')
        refs(a.specs)
        return 0
    if not a.specs:
        ap.error('give a SPEC')
    if a.md and len(a.specs) != 1:
        ap.error('--md takes one SPEC')
    import measure
    from engine import workdir
    rows = catalog()
    with workdir() as tmp:
        for tag, fn, _ in measure.build_specs(a.specs, tmp):
            path = fn if os.path.isabs(fn) else os.path.join(BUILDS, fn)
            res = audit(open(path, encoding='utf-8').read(), rows)
            print('== %s' % tag)
            print(fmt(res))
            if a.md:
                with open(a.md, 'w', encoding='utf-8', newline='\n') as fh:
                    fh.write(md_table(res, a.specs[0], datetime.datetime.now().strftime('%Y-%m-%d %H:%M'),
                                      os.path.basename(a.md)))
                print('wrote %s' % a.md)
    return 0


if __name__ == '__main__':
    sys.exit(main())
