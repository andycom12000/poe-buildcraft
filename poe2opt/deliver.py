"""Put a finished build file into the user's PoB Builds folder: the only way files reach it.

usage: python -X utf8 poe2opt/deliver.py FILE.xml NAME --note "what it is"

Rules (the user's): the name starts with bc_; a file already there is never replaced, the copy goes to NAME_v2,
NAME_v3 ... instead; the content is ASCII only (stock PoB shows anything else as garbage). Each delivery is logged as
a line of <work>/delivered.tsv: date, file name, source, note.

The Builds folder is POE2OPT_BUILDS, else "builds" in poe2opt/local.json.
"""
import argparse
import datetime
import json
import os
import re
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
PREFIX = 'bc_'


class DeliveryError(ValueError):
    pass


def free_name(builds, name):
    """name.xml, or the first name_vN.xml not in builds (N from 2, after any _vN the name already has)."""
    stem = name[:-4] if name.lower().endswith('.xml') else name
    if not stem.startswith(PREFIX):
        raise DeliveryError('%s: a file for the user starts with %s' % (stem, PREFIX))
    if not os.path.exists(os.path.join(builds, stem + '.xml')):
        return stem + '.xml'
    m = re.match(r'(.+)_v(\d+)$', stem)
    base, n = (m.group(1), int(m.group(2)) + 1) if m else (stem, 2)
    while os.path.exists(os.path.join(builds, '%s_v%d.xml' % (base, n))):
        n += 1
    return '%s_v%d.xml' % (base, n)


def deliver(src, name, builds, note, log_path=None):
    """Copy src into builds under a free name; returns the path written."""
    if not os.path.isdir(builds):
        raise DeliveryError('no Builds folder at %s' % builds)
    with open(src, encoding='utf-8') as f:
        text = f.read()
    bad = sorted({c for c in text if ord(c) > 127})
    if bad:
        raise DeliveryError('%s has non-ASCII text %r: stock PoB shows it as garbage' % (src, ''.join(bad[:10])))
    out = os.path.join(builds, free_name(builds, name))
    with open(out, 'x', encoding='ascii', newline='') as f:     # 'x': never replaces a file
        f.write(text)
    if log_path:
        with open(log_path, 'a', encoding='utf-8') as f:
            f.write('%s\t%s\t%s\t%s\n' % (datetime.date.today().isoformat(), os.path.basename(out),
                                          os.path.abspath(src), note.replace('\t', ' ').replace('\n', ' ')))
    return out


def config():
    path = os.path.join(HERE, 'local.json')
    cfg = json.load(open(path, encoding='utf-8')) if os.path.isfile(path) else {}
    builds = os.environ.get('POE2OPT_BUILDS') or cfg.get('builds')
    if not builds:
        raise SystemExit('set POE2OPT_BUILDS, or "builds" (the PoB Builds folder) in %s' % path)
    work = os.environ.get('POE2OPT_WORK') or cfg.get('work') or os.path.join(HERE, 'work')
    return builds, work


def main(argv):
    ap = argparse.ArgumentParser(description=__doc__.split('\n')[0])
    ap.add_argument('file')
    ap.add_argument('name', help='bc_..., .xml optional')
    ap.add_argument('--note', required=True, help='what the file is, for the delivery log')
    a = ap.parse_args(argv)
    builds, work = config()
    try:
        out = deliver(a.file, a.name, builds, a.note, os.path.join(work, 'delivered.tsv'))
    except DeliveryError as e:
        print('refused: %s' % e)
        return 1
    print('wrote %s' % out)
    return 0


if __name__ == '__main__':
    for _s in (sys.stdout, sys.stderr):
        _s.reconfigure(encoding='utf-8')
    sys.exit(main(sys.argv[1:]))
