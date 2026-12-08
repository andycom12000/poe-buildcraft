"""Run one of the tree helpers in tools/lua on a build file in the Builds folder.

usage: python tools/runlua.py <script.lua> <build file> [args...]

  leafcost.lua  FILE              what each allocated leaf passive is worth (reloads the build per candidate)
  nodedist.lua  FILE NAME [...]   is the named notable allocated, and the shortest path to it
  resnodes.lua  FILE [maxDist]    unallocated resistance passives within maxDist points of the tree
  attrnodes.lua FILE              allocated +10 attribute nodes, attributes against requirements
  lifespeed.lua FILE [FILE ...]   where Life and the main skill's attack speed come from (items, tree nodes, skills)
  defparts.lua  FILE [FILE ...]   what EHP and DPS are made of: life, armour, charges, resistances, damage-taken
                                  multipliers and their sources, gem level, crit, weapon, more-damage sources

FILE is a name in the Builds folder or an absolute path. It must be a single-loadout file; cut one first (pobxml.cut_loadout) when the source has several.
"""
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

from engine import run_lua  # noqa: E402
from paths import BUILDS  # noqa: E402

if __name__ == '__main__':
    rest = sys.argv[2:]
    folder = BUILDS
    if rest and os.path.isabs(rest[0]):     # a file outside the Builds folder, e.g. a copy in a temp directory
        folder, rest[0] = os.path.split(rest[0])
    sys.stdout.write(run_lua(sys.argv[1], [folder] + rest))
