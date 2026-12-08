"""Rebuild GloriousVanity.bin for the headless engine (it has no zlib Inflate of its own).

usage: python tools/rebuild_gv.py [out path]     default: the engine's own GloriousVanity.bin

Run it once after cloning the engine (a fresh clone has only the compressed parts), and when engine.run_lua reports
that the file is missing or changed size (a script without the NewFileSearch override, or the pob MCP, loaded a build
with a Glorious Vanity and emptied it).
"""
import glob
import os
import sys
import zlib

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

from paths import GV_BIN, GV_MIN  # noqa: E402

parts = sorted(glob.glob(os.path.join(os.path.dirname(GV_BIN), "GloriousVanity.zip.part*")),
               key=lambda p: int(p.rsplit("part", 1)[1]))
assert parts, "no GloriousVanity.zip.part* files next to the .bin"
data = zlib.decompress(b"".join(open(p, "rb").read() for p in parts))
assert len(data) >= GV_MIN, len(data)
out = sys.argv[1] if len(sys.argv) > 1 else GV_BIN
open(out, "wb").write(data)
print("wrote %s, %d bytes" % (out, len(data)))
