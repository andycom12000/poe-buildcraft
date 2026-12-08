"""Cut one loadout out of a PoB file into a standalone file that is safe to share.

usage: python tools/share.py <src.xml> <out.xml> <loadout title> <new title> <notes.txt>

<notes.txt> is the Notes text for the reader (English, ASCII). It is a required argument on purpose:
write it for the loadout being shared, so a share file never repeats the notes of an older plan.

The share file carries nothing that identifies the account or character: the <Import> element is
reset and the script stops if any item still has a "Unique ID:" line. Cut from P0..P5 of the plan
file (their items have no such line), never from S Sync.
Uploading the result anywhere is a separate step that needs the user's go-ahead.
"""
import io
import os
import re
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

from pobxml import attr, cut_loadout, head_of, sets, write_build  # noqa: E402

SRC, DST, WANT, NEW, NOTES_FILE = sys.argv[1:6]
notes = io.open(NOTES_FILE, encoding='utf-8').read()
out = cut_loadout(io.open(SRC, encoding='utf-8').read(), WANT, NEW)

out, n = re.subn(r'<Import\b[^>]*/>', '<Import exportParty="false"/>', out)
assert n == 1, n
esc = notes.replace('&', '&amp;').replace('<', '&lt;').replace('>', '&gt;')
out, n = re.subn(r'<Notes>.*?</Notes>', lambda m: '<Notes>' + esc + '</Notes>', out, count=1, flags=re.S)
assert n == 1

assert all(ord(c) < 128 for c in out), 'non-ASCII text: stock PoB renders it as garbage'
assert 'Unique ID' not in out, 'an item still carries its in-game id'
assert not re.search(r'last\w*Hash|importLink', out), 'import identifiers left in the file'
backup = write_build(DST, out)
if backup:
    print('backed up the old %s to %s' % (DST, backup))
print('wrote %s, %d bytes' % (DST, len(out.encode('utf-8'))))
print('skill groups:')
for g in re.findall(r'<Skill\b[^>]*?/>|<Skill\b[^>]*>.*?</Skill>', sets(out, 'Skills', 'SkillSet')[0], re.S):
    h = head_of(g, 'Skill')
    gems = re.findall(r'nameSpec="([^"]*)"', g)
    en = re.findall(r'<Gem\b[^>]*\benabled="([^"]*)"', g)
    print('  ', attr(h, 'slot'), '| enabled', attr(h, 'enabled'), '|', ', '.join(
        (name if e == 'true' else name + ' (off)') for name, e in zip(gems, en)) or attr(h, 'source'))
