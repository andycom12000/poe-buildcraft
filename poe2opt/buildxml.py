"""Read and rewrite the parts of a PoB2 build file the optimizer touches, leaving the rest of the text as it is.

A tree here is a Tree state: alloc {node id: mode} (mode 0 shared, 1/2/3 weapon set) and attrs {node id: attribute}
for attribute nodes ("Strength", "Dexterity", "Intelligence").
"""
import re

ATTR_KEYS = (('Strength', 'strNodes'), ('Dexterity', 'dexNodes'), ('Intelligence', 'intNodes'))
SPEC_RE = re.compile(r'<Spec\b[^>]*?(?:/>|>.*?</Spec>)', re.S)


def load(path):
    with open(path, encoding='utf-8') as f:
        return f.read()


def save(path, text):
    with open(path, 'w', encoding='utf-8') as f:
        f.write(text)


def _ids(s):
    return [int(x) for x in re.findall(r'\d+', s or '')]


def _attr(tag, name):
    m = re.search(r'\b%s="([^"]*)"' % name, tag)
    return m.group(1) if m else None


def _set_attr(tag, name, value):
    if re.search(r'\b%s="[^"]*"' % name, tag):
        return re.sub(r'\b%s="[^"]*"' % name, '%s="%s"' % (name, value), tag, count=1)
    return re.sub(r'^<(\w+)', r'<\1 %s="%s"' % (name, value), tag, count=1)


def specs(xml):
    """[(start, end, text)] of the <Spec> elements, in file order (PoB's activeSpec counts from 1 in this order)."""
    return [(m.start(), m.end(), m.group(0)) for m in SPEC_RE.finditer(xml)]


def read_spec(xml, index):
    """Tree state of Spec number index (1-based): {'title', 'alloc', 'attrs'}."""
    text = specs(xml)[index - 1][2]
    head = re.match(r'<Spec\b[^>]*>', text).group(0)
    alloc = {i: 0 for i in _ids(_attr(head, 'nodes'))}
    for k in (1, 2, 3):
        m = re.search(r'<WeaponSet%d\b[^>]*\bnodes="([^"]*)"' % k, text)
        for i in _ids(m.group(1) if m else ''):
            alloc[i] = k
    attrs = {}
    m = re.search(r'<AttributeOverride\b[^>]*>', text)
    if m:
        for name, key in ATTR_KEYS:
            for i in _ids(_attr(m.group(0), key)):
                attrs[i] = name
    return {'title': _attr(head, 'title'), 'alloc': alloc, 'attrs': attrs}


def write_spec(xml, index, alloc, attrs, title=None):
    """xml with Spec number index holding this tree. The stale <URL> is dropped (PoB reads the node list first and
    writes a new URL when it saves). Variant overrides and sockets are kept; attribute overrides are replaced."""
    if title is not None and any(c in title for c in '<>&"'):
        # PoB's XML reader mistakes these for markup inside an attribute and then drops most of the tree on load
        raise ValueError('title %r: no < > & " in titles' % title)
    start, end, text = specs(xml)[index - 1]
    head = re.match(r'<Spec\b[^>]*>', text).group(0)
    new_head = _set_attr(head, 'nodes', ','.join(str(i) for i in sorted(alloc)))
    if title is not None:
        new_head = _set_attr(new_head, 'title', title)
    body = text[len(head):]
    if head.endswith('/>'):
        new_head, body = new_head[:-2].rstrip() + '>', '\n</Spec>'
    body = re.sub(r'\s*<URL>.*?</URL>', '', body, flags=re.S)
    body = re.sub(r'\s*<WeaponSet\d\b[^>]*/>', '', body)
    ws = ''.join('\n\t\t\t<WeaponSet%d nodes="%s"/>' % (k, ','.join(str(i) for i in sorted(n for n, m in alloc.items() if m == k)))
                 for k in (1, 2, 3) if any(m == k for m in alloc.values()))
    lists = {key: ','.join(str(i) for i in sorted(n for n, a in attrs.items() if a == name and n in alloc))
             for name, key in ATTR_KEYS}
    override = '<AttributeOverride dexNodes="%s" intNodes="%s" strNodes="%s"/>' % (
        lists['dexNodes'], lists['intNodes'], lists['strNodes'])
    if re.search(r'<AttributeOverride\b[^>]*/>', body):
        body = re.sub(r'<AttributeOverride\b[^>]*/>', override, body, count=1)
    elif re.search(r'<Overrides\s*/>', body):
        body = re.sub(r'<Overrides\s*/>', '<Overrides>%s</Overrides>' % override, body, count=1)
    elif '<Overrides>' in body:
        body = body.replace('<Overrides>', '<Overrides>' + override, 1)
    else:
        body = re.sub(r'(\s*</Spec>)$', '\n\t\t\t<Overrides>%s</Overrides>\\1' % override, body)
    body = ws + body
    return xml[:start] + new_head + body + xml[end:]


def add_spec(xml, index, alloc, attrs, title):
    """(xml with a copy of Spec number index added after the last Spec and holding this tree, the new Spec's number)."""
    all_specs = specs(xml)
    _, last_end, _ = all_specs[-1]
    text = all_specs[index - 1][2]
    xml = xml[:last_end] + '\n\t\t' + text + xml[last_end:]
    n = len(all_specs) + 1
    return write_spec(xml, n, alloc, attrs, title), n


def select(xml, spec=None, item_set=None, skill_set=None, main_group=None):
    """xml with the active spec, item set, skill set and main socket group set (each None keeps the file's)."""
    for tag, attr, val in (('Tree', 'activeSpec', spec), ('Items', 'activeItemSet', item_set),
                           ('Skills', 'activeSkillSet', skill_set), ('Build', 'mainSocketGroup', main_group)):
        if val is not None:
            xml, n = re.subn(r'(<%s\b[^>]*?\b%s=")\d+' % (tag, attr), r'\g<1>%d' % val, xml, count=1)
            if n != 1:
                raise ValueError('no %s %s attribute' % (tag, attr))
    return xml


def active(xml, tag, attr):
    m = re.search(r'<%s\b[^>]*?\b%s="(\d+)"' % (tag, attr), xml)
    return int(m.group(1)) if m else None


def skill_set_body(xml, skill_set_id):
    """(start, end) of the body of <SkillSet id=...> in xml."""
    m = re.search(r'<SkillSet\b[^>]*\bid="%d"[^>]*>(.*?)</SkillSet>' % skill_set_id, xml, re.S)
    if not m:
        raise ValueError('no SkillSet id %d' % skill_set_id)
    return m.start(1), m.end(1)


def set_skill_sets(xml, skill_set_id, first_gem_sets):
    """xml with the weapon-set ticks of socket groups changed: first_gem_sets {first gem name: (set1, set2, set3)}.
    Only groups of SkillSet skill_set_id are touched. Returns (xml, names that were found)."""
    a, b = skill_set_body(xml, skill_set_id)
    found = set()

    def fix(m):
        tag, body = m.group(1), m.group(2)
        first = re.search(r'\bnameSpec="([^"]+)"', body)
        name = first.group(1) if first else None
        if name in first_gem_sets:
            found.add(name)
            for k, v in zip((1, 2, 3), first_gem_sets[name]):
                tag = _set_attr(tag, 'set%d' % k, 'true' if v else 'false')
        return tag + body + '</Skill>'

    body = re.sub(r'(<Skill\b[^>]*>)(.*?)</Skill>', fix, xml[a:b], flags=re.S)
    return xml[:a] + body + xml[b:], found


def set_config(xml, settings):
    """xml with boolean Config inputs set in the active config set: settings {input name: True/False}."""
    m = re.search(r'<Config\b[^>]*?\bactiveConfigSet="(\d+)"', xml)
    sid = m.group(1) if m else '1'
    cm = re.search(r'(<ConfigSet\b[^>]*\bid="%s"[^>]*>)(.*?)(</ConfigSet>)' % sid, xml, re.S)
    if not cm:
        raise ValueError('no ConfigSet id %s' % sid)
    body = cm.group(2)
    for name, on in settings.items():
        body = re.sub(r'\s*<Input\b[^>]*\bname="%s"[^>]*/>' % re.escape(name), '', body)
        if on:
            body = '\n\t\t\t<Input boolean="true" name="%s"/>' % name + body
    return xml[:cm.start(2)] + body + xml[cm.end(2):]
