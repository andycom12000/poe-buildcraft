"""Price check through the official trade site's public search API.

usage: python -I tools/tradeq.py <query name> [n]        search, print the n cheapest listings (default 8, at most 10)
       python -I tools/tradeq.py --list                   the names of the project's queries
       python -I tools/tradeq.py --urls <query name>...   print the matching trade-site search links
       python -I tools/tradeq.py --fetch-stats            download the stat-id list and the item list (DATA)
       python -I tools/tradeq.py --find <word> [word...]  look up stat ids in that list
       python -I tools/tradeq.py --static <word> [word...] look up bulk-exchange item ids (oils, currency); nothing is saved
       python -I tools/tradeq.py --exchange <want id> [have id] [n]
                                                          bulk exchange: the n cheapest offers of <want> paid in <have>
                                                          (default chaos), as "pay per piece" with the seller's stock

Queries live in the project, not in this file: tradeq_queries.py in the project folder (buildcraft.json "trade_queries"
changes the name) adds entries to Q with the helpers below, e.g.
    Q["belt"] = query([s(LIFE, 100), s(CHAOS, 30)], cat="accessory.belt", misc=BM, count=OPEN_SUF)
then run it by name. The downloaded lists go to .buildcraft/trade/ in the project ("trade_data" changes it).
--league NAME searches another league than LEAGUE below (the trade league of the current season; it changes with each
plugin release).

Listings: Instant Buyout only by default (status "securable", what a player sees with the site's Instant Buyout setting). Add --all to a
query or to --urls to include listings that need a whisper (status "available" = Instant Buyout and In Person). The
option ids are from the API's /data/filters: available, securable, onlineleague, online, any.

Rules this script keeps:
  - no login, a descriptive User-Agent, and the API's rate rules (5 per 10 s, 15 per 60 s, 30 per 300 s):
    one search plus one fetch per call, so leave a few seconds between calls;
  - prints prices, mods, quality and sockets only, never the seller fields ({c} marks a bench craft, {f} a
    fractured mod, {e} an enchant such as the Harvest one that stops quality adding physical damage; the armour figure is at the listed quality, while the site's armour filter counts a listing
    below 20% quality as if it were at 20%);
  - any answer other than HTTP 200 (403, 429, a verification page) ends the run: report it to the user
    instead of retrying or finding another way in;
  - a query's base type (type_) must be on the trade site's item list (items.json in the trade data folder, saved
    by --fetch-stats) or the run stops before the request: a guessed name answered HTTP 400 "Unknown item base type"
    three times (Coin of Power and Greater Gladiator's Heart 2026-12-01, Brutality 2026-12-06).
The stat list is downloaded data: it sits in its own folder and this script is run with -I.

What the trade site does that the code cannot show (seen on the listings, 2026-11-30 to 12-01):
  - pseudo. total life counts strength, pseudo. total resistance counts bench crafts. An explicit. id does NOT
    count strength but DOES match a bench craft of the same stat; to want a rolled mod, add a "not" group with the
    crafted. id of that stat (ROLLED and strict() below). Whether a combined craft (e.g. lightning and chaos)
    matches is unverified: read every {c} line of a listing before naming it.
  - One mod line has three ids: implicit., explicit., fractured. "Nothing listed" needs all three (VULN_ANY).
    Restrict rarity when looking for a mod, or uniques fill the count.
  - {i} marks an implicit. Output before 2026-12-01 printed no {c}: a missing {c} there proves nothing.
  - Stat ids can be read from the engine's Data/TradeSiteStats.lua; --find needs --fetch-stats first.
  - No filter syntax for a gem's built-in (imbued) support is known (HTTP 400 on 2026-11-30).
"""
import json, os, sys, time, urllib.request, urllib.error, urllib.parse

# `python -I` ignores PYTHONUTF8, so a Windows console codec (cp950) is in force; an item name it cannot encode
# (seen 2026-12-01: "ö") stopped the listing halfway.
sys.stdout.reconfigure(encoding="utf-8", errors="replace")

# item fields a gem listing always has; the rest get printed (the imbued support had no known field name on 2026-12-06)
GEM_USUAL = {"verified", "w", "h", "icon", "league", "id", "name", "typeLine", "baseType", "identified", "ilvl", "properties",
             "requirements", "secDescrText", "explicitMods", "descrText", "frameType", "extended", "support", "corrupted",
             "implicitMods", "enchantMods", "additionalProperties", "nextLevelRequirements", "gemSockets", "gemTabs",
             "gemBackground", "gemSkill", "realm", "duplicated", "socket", "colour", "note", "forum_note", "flavourText"}
UA = "poe-buildcraft/0.1 (+https://github.com/andycom12000/poe-buildcraft)"
API = "https://www.pathofexile.com/api/trade"
LEAGUE = "Covens"
NOINF = {"corrupted": {"option": "false"}, "shaper_item": {"option": "false"}, "elder_item": {"option": "false"},
         "crusader_item": {"option": "false"}, "redeemer_item": {"option": "false"}, "hunter_item": {"option": "false"},
         "warlord_item": {"option": "false"}, "synthesised_item": {"option": "false"}}
LIFE = "pseudo.pseudo_total_life"
FIRE = "pseudo.pseudo_total_fire_resistance"
COLD = "pseudo.pseudo_total_cold_resistance"
LIGHT = "pseudo.pseudo_total_lightning_resistance"
CHAOS = "pseudo.pseudo_total_chaos_resistance"
MS = "pseudo.pseudo_increased_movement_speed"
ESUF = "pseudo.pseudo_number_of_empty_suffix_mods"
CSUF = "pseudo.pseudo_number_of_crafted_suffix_mods"


def s(i, mn=None, mx=None):
    v = {}
    if mn is not None:
        v["min"] = mn
    if mx is not None:
        v["max"] = mx
    return {"id": i, "value": v} if v else {"id": i}


def opt(i, option):
    """A stat picked from a list (PoB's Data/TradeSiteStats.lua writes these as "id|option")."""
    return {"id": i, "value": {"option": option}}


def query(stats, cat=None, armour=None, misc=None, name=None, type_=None, links=None, count=None, status="securable", weapon=None, rarity=None,
          sockets=None):
    q = {"status": {"option": status}}
    if name:
        q["name"] = name
    if type_:
        q["type"] = type_
    q["stats"] = [{"type": "and", "filters": stats}]
    if count:
        q["stats"].append(count)
    f = {}
    if cat:
        f["type_filters"] = {"filters": {"category": {"option": cat}}}
    if rarity:
        f.setdefault("type_filters", {"filters": {}})["filters"]["rarity"] = {"option": rarity}
    if armour:
        f["armour_filters"] = {"filters": armour}
    if weapon:
        f["weapon_filters"] = {"filters": weapon}
    if misc:
        f["misc_filters"] = {"filters": misc}
    if links:
        f["socket_filters"] = {"filters": {"links": {"min": links}}}
    if sockets:
        f.setdefault("socket_filters", {"filters": {}})["filters"]["sockets"] = {"min": sockets}
    q["filters"] = f
    return q


OPEN_SUF = {"type": "count", "filters": [s(ESUF, 1), s(CSUF, 1)], "value": {"min": 1}}
BM = {"corrupted": {"option": "false"}}
# a prefix free or holding a bench craft
OPEN_PRE = {"type": "count", "filters": [s("pseudo.pseudo_number_of_empty_prefix_mods", 1), s("pseudo.pseudo_number_of_crafted_prefix_mods", 1)], "value": {"min": 1}}
Q = {}


def sockets(item):
    """"R-R-W W" : colours, linked sockets joined by "-", link groups separated by a space."""
    groups = {}
    for so in item.get("sockets", []):
        groups.setdefault(so.get("group"), []).append(so.get("sColour") or "?")
    return " ".join("-".join(g) for g in groups.values()) or "-"


def named(name, everything=False):
    """The query by name; everything=True widens it from Instant Buyout to Instant Buyout and In Person."""
    if name not in Q:
        raise SystemExit("no query %r in %s (python -I tools/tradeq.py --list shows the names)" % (name, QUERIES))
    q = json.loads(json.dumps(Q[name]))
    if everything and q["status"]["option"] == "securable":
        q["status"]["option"] = "available"
    return q


def url(name, everything=False):
    return "https://www.pathofexile.com/trade/search/%s?q=%s" % (LEAGUE, urllib.parse.quote(json.dumps({"query": named(name, everything), "sort": {"price": "asc"}}, separators=(",", ":"))))


def call(path, body=None):
    req = urllib.request.Request(API + path, data=json.dumps(body).encode() if body is not None else None,
                                 headers={"User-Agent": UA, "Content-Type": "application/json", "Accept": "application/json"})
    try:
        with urllib.request.urlopen(req, timeout=30) as r:
            return r.status, json.loads(r.read().decode("utf-8")), dict(r.headers)
    except urllib.error.HTTPError as e:
        return e.code, e.read().decode("utf-8", "replace")[:300], dict(e.headers)


def _project():
    """The project folder: BUILDCRAFT_PROJECT, else the nearest folder from the working directory upward that holds
    buildcraft.json or .mcp.json, else the working directory."""
    if os.environ.get("BUILDCRAFT_PROJECT"):
        return os.environ["BUILDCRAFT_PROJECT"]
    d = os.getcwd()
    while True:
        if os.path.isfile(os.path.join(d, "buildcraft.json")) or os.path.isfile(os.path.join(d, ".mcp.json")):
            return d
        up = os.path.dirname(d)
        if up == d:
            return os.getcwd()
        d = up


PROJECT = _project()
_cfg = os.path.join(PROJECT, "buildcraft.json")
CONFIG = json.load(open(_cfg, encoding="utf-8")) if os.path.isfile(_cfg) else {}
QUERIES = os.path.join(PROJECT, CONFIG.get("trade_queries", "tradeq_queries.py"))
DATA = os.path.join(PROJECT, CONFIG.get("trade_data", os.path.join(".buildcraft", "trade")))
STATS = os.path.join(DATA, "stats.json")
ITEMS = os.path.join(DATA, "items.json")


def load_queries(path=QUERIES):
    """Fill Q from the project's query file. The file is run with this module's names (s, opt, query, the pseudo
    stat ids, NOINF, BM, OPEN_SUF, OPEN_PRE, Q) already defined, and adds its queries to Q."""
    if not os.path.isfile(path):
        return Q
    ns = dict(globals())
    exec(compile(open(path, encoding="utf-8").read(), path, "exec"), ns)
    Q.update(ns.get("Q") or {})
    return Q


def unknown_type(q, items_path=ITEMS):
    """None when the query names no base type or names one on the trade site's item list (the "type" of the
    /data/items entries); otherwise why to stop before the request."""
    t = q.get("type")
    if isinstance(t, dict):
        t = t.get("option")
    if not t:
        return None
    if not os.path.isfile(items_path):
        return "no item list at %s: run --fetch-stats once, then this query again" % items_path
    types = {e.get("type") for g in json.load(open(items_path, encoding="utf-8"))["result"] for e in g["entries"]}
    if t in types:
        return None
    import difflib
    near = difflib.get_close_matches(t, sorted(x for x in types if x), n=6, cutoff=0.5)
    return "\"%s\" is not a base type on the trade site's item list; close: %s" % (t, ", ".join(near) or "none")


def stop(st, res):
    print("STOPPED: the trade API answered HTTP %s. Do not retry or route around it; tell the user." % st)
    print(str(res)[:300])
    sys.exit(2)


if __name__ == "__main__":
    EVERYTHING = "--all" in sys.argv
    sys.argv = [a for a in sys.argv if a != "--all"]
    if "--league" in sys.argv:
        _i = sys.argv.index("--league")
        LEAGUE = sys.argv[_i + 1]
        del sys.argv[_i:_i + 2]
    if len(sys.argv) < 2:
        print(__doc__)
        sys.exit(1)
    load_queries()
    if sys.argv[1] in ("--list", "-l"):
        for k in sorted(Q):
            print(k)
        sys.exit(0)
    if sys.argv[1] == "--urls":
        for k in sys.argv[2:]:
            why = unknown_type(named(k, EVERYTHING))
            print(k, "SKIPPED: " + why if why else url(k, EVERYTHING))
        sys.exit(0)
    if sys.argv[1] == "--fetch-stats":
        st, res, hd = call("/data/stats")
        if st != 200:
            stop(st, res)
        os.makedirs(os.path.dirname(STATS), exist_ok=True)
        json.dump(res, open(STATS, "w", encoding="utf-8"))
        print("saved", STATS)
        time.sleep(2)
        st, res, hd = call("/data/items")
        if st != 200:
            stop(st, res)
        json.dump(res, open(ITEMS, "w", encoding="utf-8"))
        print("saved", ITEMS)
        sys.exit(0)
    if sys.argv[1] == "--find":
        for grp in json.load(open(STATS, encoding="utf-8"))["result"]:
            for e in grp["entries"]:
                t = e.get("text", "")
                if all(w.lower() in t.lower() for w in sys.argv[2:]):
                    print(e["id"], "|", t.replace("\n", " / ")[:160])
        sys.exit(0)
    if sys.argv[1] == "--static":
        st, res, hd = call("/data/static")
        if st != 200:
            stop(st, res)
        for grp in res["result"]:
            for e in grp["entries"]:
                if all(w.lower() in (e.get("text") or "").lower() for w in sys.argv[2:]):
                    print(e["id"], "|", e.get("text"), "|", grp.get("label") or grp.get("id"))
        sys.exit(0)
    if sys.argv[1] == "--exchange":
        want = sys.argv[2]
        have = sys.argv[3] if len(sys.argv) > 3 and not sys.argv[3].isdigit() else "chaos"
        n = int(sys.argv[-1]) if sys.argv[-1].isdigit() else 8
        st, res, hd = call("/exchange/" + LEAGUE, {"query": {"status": {"option": "online"}, "have": [have], "want": [want]},
                                                   "sort": {"have": "asc"}, "engine": "new"})
        print("EXCHANGE", want, "for", have, "HTTP", st, "limit-state", hd.get("X-Rate-Limit-Ip-State"), "rules", hd.get("X-Rate-Limit-Ip"))
        if st != 200:
            stop(st, res)
        print("total", res.get("total"))
        rows = []
        for r in (res.get("result") or {}).values():
            for o in r["listing"].get("offers", []):
                ex, it = o["exchange"], o["item"]
                rows.append((ex["amount"] / it["amount"], ex["amount"], ex["currency"], it["amount"], it.get("stock")))
        for per, pay, cur, get, stock in sorted(rows)[:n]:
            print("  %.2f %s each | offer %s %s for %s | stock %s" % (per, cur, pay, cur, get, stock))
        sys.exit(0)
    name = sys.argv[1]
    why = unknown_type(named(name, EVERYTHING))
    if why:
        print("STOPPED before the request:", why)
        sys.exit(2)
    n = min(int(sys.argv[2]) if len(sys.argv) > 2 else 8, 10)    # the fetch endpoint takes at most 10 ids (HTTP 400 above that)
    st, res, hd = call("/search/" + LEAGUE, {"query": named(name, EVERYTHING), "sort": {"price": "asc"}})
    print("SEARCH", name, "(with in-person listings)" if EVERYTHING else "(instant buyout only)", "HTTP", st, "limit-state", hd.get("X-Rate-Limit-Ip-State"), "rules", hd.get("X-Rate-Limit-Ip"))
    if st != 200:
        stop(st, res)
    print("total", res.get("total"))
    ids = res.get("result", [])[:n]
    if ids:
        time.sleep(2)
        st, got, hd = call("/fetch/%s?query=%s" % (",".join(ids), res["id"]))
        print("FETCH HTTP", st)
        if st == 200:
            for it in got["result"]:
                item, lst = it["item"], it["listing"]
                p = lst.get("price") or {}
                def txt(m):
                    mark = ""
                    if isinstance(m, dict):
                        # the API lists a bench craft among explicitMods, told apart by its domain
                        mark = {"crafted": "{c} ", "fractured": "{f} "}.get(m.get("domain"), "")
                        m = m.get("text") or m.get("description") or m.get("name") or json.dumps(m)[:80]
                    return mark + str(m).replace("\n", " ")
                mods = (["{e} " + txt(m) for m in item.get("enchantMods", [])] + ["{i} " + txt(m) for m in item.get("implicitMods", [])] + [txt(m) for m in item.get("explicitMods", [])]
                        + ["{f} " + txt(m) for m in item.get("fracturedMods", [])] + ["{c} " + txt(m) for m in item.get("craftedMods", [])])
                ar = [x["values"][0][0] for x in item.get("properties", []) if x.get("name") == "Armour"]
                ql = [x["values"][0][0] for x in item.get("properties", []) if x.get("name") == "Quality"]
                lv = [x["values"][0][0] for x in item.get("properties", []) if x.get("name") == "Level"]
                if lv:      # a gem: its level, and any field the API adds beyond the usual ones (2026-12-06: the imbued support)
                    mods = ["{lv} " + str(lv[0])] + mods + ["{%s} %s" % (k, json.dumps(item[k])[:160]) for k in sorted(item)
                                                            if k not in GEM_USUAL]
                print("  %s %s | %s %s | ar %s | q %s | sockets %s | ilvl %s | %s" % (
                    p.get("amount"), p.get("currency"), item.get("name", ""), item.get("typeLine", ""), ar[0] if ar else "-",
                    ql[0] if ql else "0", sockets(item), item.get("ilvl"), " ; ".join(mods)))
        else:
            stop(st, got)
