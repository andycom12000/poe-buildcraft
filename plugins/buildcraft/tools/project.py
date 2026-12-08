"""Find the project folder: the nearest folder, from a start folder upward, whose .mcp.json registers a "pob" server.

Kept apart from paths.py, which stops the program when there is no project: doctor.py and the hook must report that
instead of stopping.
"""
import json
import os


def has_pob(folder):
    try:
        with open(os.path.join(folder, ".mcp.json"), encoding="utf-8") as f:
            return "pob" in json.load(f).get("mcpServers", {})
    except (OSError, ValueError, AttributeError):
        return False


def walk_up(start):
    """The nearest folder from start upward with a "pob" server in its .mcp.json, or None."""
    d = os.path.abspath(start)
    while True:
        if has_pob(d):
            return d
        up = os.path.dirname(d)
        if up == d:
            return None
        d = up


def find_project(start=None):
    """BUILDCRAFT_PROJECT when set, else walk_up from start (default: the working directory)."""
    env = os.environ.get("BUILDCRAFT_PROJECT")
    if env:
        return os.path.abspath(env)
    return walk_up(start or os.getcwd())
