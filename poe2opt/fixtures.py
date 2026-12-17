"""Make single-loadout build files for the optimizer from a multi-page guide file or a character file.

usage:
  python poe2opt/fixtures.py page GUIDE.xml OUT.xml --spec 7 --items 1 --skills 8 --main 1 [--add-asc 1,2,3]
  python poe2opt/fixtures.py sets BUILD.xml OUT.xml --set2-only "Frost Bomb,Elemental Weakness,Mana Tempest"

page  picks one page (tree spec, item set, skill set, main socket group) and can add ascendancy nodes to the spec.
sets  ticks the named skills (by first gem) for weapon set II only, in the active skill set.
config turns boolean Config inputs on: python poe2opt/fixtures.py config BUILD.xml OUT.xml --on NAME[,NAME]
compare adds the active tree of each result file to BUILD as a new tree page, for side-by-side viewing in PoB:
      python poe2opt/fixtures.py compare BUILD.xml OUT.xml --add "TITLE=RESULT.xml" [--add ...]
The source file is only read.
"""
import argparse
import json
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import buildxml  # noqa: E402


def page(src, out, spec, items, skills, main, add_asc=()):
    xml = buildxml.load(src)
    xml = buildxml.select(xml, spec=spec, item_set=items, skill_set=skills, main_group=main)
    if add_asc:
        st = buildxml.read_spec(xml, spec)
        alloc = dict(st['alloc'])
        for i in add_asc:
            alloc[i] = 0
        xml = buildxml.write_spec(xml, spec, alloc, st['attrs'])
    buildxml.save(out, xml)


def sets(src, out, names):
    xml = buildxml.load(src)
    sid = buildxml.active(xml, 'Skills', 'activeSkillSet') or 1
    xml, found = buildxml.set_skill_sets(xml, sid, {n: (False, True, False) for n in names})
    missing = [n for n in names if n not in found]
    if missing:
        raise SystemExit('no socket group starts with: %s' % ', '.join(missing))
    buildxml.save(out, xml)


def main():
    ap = argparse.ArgumentParser()
    sub = ap.add_subparsers(dest='what', required=True)
    p = sub.add_parser('page')
    p.add_argument('src')
    p.add_argument('out')
    p.add_argument('--spec', type=int, required=True)
    p.add_argument('--items', type=int, required=True)
    p.add_argument('--skills', type=int, required=True)
    p.add_argument('--main', type=int, default=1)
    p.add_argument('--add-asc', default='')
    s = sub.add_parser('sets')
    s.add_argument('src')
    s.add_argument('out')
    s.add_argument('--set2-only', required=True)
    c = sub.add_parser('config')
    c.add_argument('src')
    c.add_argument('out')
    c.add_argument('--on', required=True)
    k = sub.add_parser('compare')
    k.add_argument('src')
    k.add_argument('out')
    k.add_argument('--add', action='append', required=True)
    a = ap.parse_args()
    if a.what == 'compare':
        xml = buildxml.load(a.src)
        base = buildxml.active(xml, 'Tree', 'activeSpec') or 1
        made = []
        for item in a.add:
            title, path = item.split('=', 1)
            rx = buildxml.load(path)
            st = buildxml.read_spec(rx, buildxml.active(rx, 'Tree', 'activeSpec') or 1)
            xml, n = buildxml.add_spec(xml, base, st['alloc'], st['attrs'], title)
            made.append(n)
        buildxml.save(a.out, xml)
        print(json.dumps({'written': a.out, 'base_spec': base, 'new_specs': made}))
        return
    if a.what == 'config':
        buildxml.save(a.out, buildxml.set_config(buildxml.load(a.src), {n.strip(): True for n in a.on.split(',') if n.strip()}))
    elif a.what == 'page':
        page(a.src, a.out, a.spec, a.items, a.skills, a.main,
             [int(x) for x in a.add_asc.split(',') if x.strip()])
    else:
        sets(a.src, a.out, [n.strip() for n in a.set2_only.split(',') if n.strip()])
    print(json.dumps({'written': a.out}))


if __name__ == '__main__':
    main()
