// Classify the explicit lines of items into prefixes and suffixes and rank each affix's tier, with the affix matcher
// of the pob MCP (the folder of the "pob" server in the project's .mcp.json; it reads PoB's ModExplicit and ModMaster tables).
//
// usage: node tools/affixes.mjs <pob-mcp folder>   (stdin: JSON list of {key, lines, tags, ilvl}; stdout: JSON)
//
// Per item: {key, prefixes, suffixes, openPrefixes, openSuffixes, unmatched, affixes: [{type, group, lines, crafted,
// level, rank, tiers}]}. rank 1 is the best tier this base can roll at its item level (spawn weight above 0 for one of
// its tags), counted among the tiers of the same group; null when the values match no tier or the group has no tier
// for these tags. open counts are null when the matcher could not account for every line (tools/levers.py then says
// "can't tell"). Called by tools/levers.py; not meant to be run by hand.
import { readFileSync } from 'node:fs';
import { pathToFileURL } from 'node:url';
import path from 'node:path';

const root = process.argv[2];
const load = (rel) => import(pathToFileURL(path.join(root, 'build', rel)).href);
const { loadAllMods } = await load('services/modDataStore.js');
const { resolveAffixes } = await load('services/affixMatcher.js');

const items = JSON.parse(readFileSync(0, 'utf8'));
const mods = loadAllMods();
const byGroup = new Map();
for (const m of mods) {
  if (m.source !== 'explicit') continue;
  if (!byGroup.has(m.group)) byGroup.set(m.group, []);
  byGroup.get(m.group).push(m);
}

const out = items.map(({ key, lines, tags, ilvl }) => {
  const crafted = new Set(lines.filter((l) => l.startsWith('{crafted}')).map((l) => l.replace(/^(\{[^}]*\})+/, '').trim()));
  const r = resolveAffixes(lines, mods);
  const affixes = r.affixes.map((a) => {
    const isCrafted = a.lines.some((l) => crafted.has(l)) || a.source === 'master';
    const pool = (byGroup.get(a.group) || []).filter((m) => m.type === a.type && m.level <= ilvl
      && m.slotTags.some((t) => tags.includes(t)));
    const levels = [...new Set(pool.map((m) => m.level))].sort((x, y) => y - x);
    const matched = a.tiers.filter((t) => pool.some((m) => m.id === t.id)).map((t) => t.level);
    const level = matched.length ? Math.max(...matched) : null;
    return {
      type: a.type, group: a.group, lines: a.lines, crafted: isCrafted, level,
      rank: level === null || isCrafted ? null : levels.indexOf(level) + 1, tiers: levels.length,
    };
  });
  return {
    key, prefixes: r.prefixCount, suffixes: r.suffixCount, openPrefixes: r.openPrefixes, openSuffixes: r.openSuffixes,
    unmatched: r.unmatched, affixes,
  };
});
process.stdout.write(JSON.stringify(out));
