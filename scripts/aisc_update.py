#!/usr/bin/env python3
"""Install a weekly AI Supply Chain Monitor snapshot and brief, then rebuild the manifest.

    scripts/aisc_update.py --snapshot new-snapshot.json --brief new-brief.json

Either argument may be omitted. The manifest is always rebuilt from whatever is
on disk, so a bad run can be repaired by deleting the offending file and
re-running with no arguments. The page at /projects/aisc/ reads only
data/aisc/manifest.json plus the files it names.
"""
import argparse, json, os, re, shutil, sys, unicodedata
from datetime import date
from urllib.parse import urlsplit

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
DATA = os.path.join(ROOT, "data", "aisc")
DATE = re.compile(r"^\d{4}-\d{2}-\d{2}$")
LAYERS = {"hyperscaler", "datacenter-cloud", "servers", "networking-optics", "compute",
          "memory", "foundry", "packaging", "substrates", "equipment", "materials",
          "eda-ip", "energy", "power-cooling", "policy"}
UTC_STAMP = re.compile(r"^\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}Z$")
G20_ID = re.compile(r"^\d{4}-\d{2}-\d{2}-[a-z0-9-]{3,60}$")
G20_PARTY = re.compile(r"^(G20|[A-Z]{2})$")
G20_TOPICS = {"energy", "critical-minerals"}
G20_SOURCES = {"leaders-declaration", "ministerial-outcome", "government-release", "joint-statement", "news"}
G20_FIELDS = {"id", "date", "published", "headline", "summary", "topic", "source_type", "parties",
              "source_name", "source_url"}
G20_TEXT = {"headline": 200, "summary": 600, "source_name": 80}
G20_CAP = 60


def die(msg):
    sys.exit("aisc_update: " + msg)


def load(path):
    try:
        with open(path) as f:
            return json.load(f)
    except Exception as e:
        die("cannot read %s: %s" % (path, e))


def real_date(s):
    if not isinstance(s, str) or not DATE.match(s):
        return None
    try:
        return date.fromisoformat(s)
    except ValueError:
        return None


def has_control(s):
    return any(unicodedata.category(c).startswith("C") for c in s)


def https_url(s):
    if not isinstance(s, str) or not 0 < len(s) <= 500 or has_control(s) or any(c.isspace() for c in s):
        return False
    try:
        parts = urlsplit(s)
    except ValueError:
        return False
    return parts.scheme == "https" and bool(parts.hostname)


def check_snapshot(doc, tickers):
    for field in ("as_of", "run_date", "values"):
        if field not in doc:
            die("snapshot is missing %r" % field)
    if not DATE.match(str(doc["as_of"])):
        die("snapshot as_of must be YYYY-MM-DD, got %r" % doc["as_of"])
    vals = doc["values"]
    if not isinstance(vals, dict) or not vals:
        die("snapshot values must be a non-empty object")
    unknown = sorted(set(vals) - tickers)
    if unknown:
        die("snapshot has tickers not in universe.json: %s" % ", ".join(unknown))
    priced = [t for t, v in vals.items() if isinstance(v, dict) and v.get("mcap_usd_b")]
    if len(priced) < len(tickers) // 2:
        die("only %d of %d companies have a market cap — refusing a half-empty snapshot"
            % (len(priced), len(tickers)))
    missing = sorted(tickers - set(vals))
    return doc["as_of"], len(priced), missing


def check_brief(doc):
    for field in ("date", "items"):
        if field not in doc:
            die("brief is missing %r" % field)
    if not DATE.match(str(doc["date"])):
        die("brief date must be YYYY-MM-DD, got %r" % doc["date"])
    if not isinstance(doc["items"], list) or not doc["items"]:
        die("brief needs at least one item")
    for i, it in enumerate(doc["items"]):
        for field in ("headline", "summary", "layer"):
            if not it.get(field):
                die("brief item %d is missing %r" % (i, field))
        if it["layer"] not in LAYERS:
            die("brief item %d has unknown layer %r" % (i, it["layer"]))
        if it.get("source_url") and not https_url(it["source_url"]):
            die("brief item %d source_url must be an https URL" % i)
    return doc["date"]


def check_g20(doc, label):
    if not isinstance(doc, dict) or set(doc) != {"schema", "run_date", "retrieved_utc", "items"}:
        die("%s must hold exactly schema, run_date, retrieved_utc, items" % label)
    if doc["schema"] != 1:
        die("%s schema must be 1" % label)
    run = real_date(doc["run_date"])
    if run is None:
        die("%s run_date must be a real YYYY-MM-DD date" % label)
    if not isinstance(doc["retrieved_utc"], str) or not UTC_STAMP.match(doc["retrieved_utc"]) \
            or doc["retrieved_utc"][:10] != doc["run_date"]:
        die("%s retrieved_utc must be YYYY-MM-DDTHH:MM:SSZ on run_date" % label)
    if not isinstance(doc["items"], list):
        die("%s items must be a list" % label)
    seen = set()
    for i, it in enumerate(doc["items"]):
        where = "%s item %d" % (label, i)
        if not isinstance(it, dict) or set(it) != G20_FIELDS:
            die("%s must hold exactly %s" % (where, ", ".join(sorted(G20_FIELDS))))
        if not isinstance(it["id"], str) or not G20_ID.match(it["id"]):
            die("%s has a bad id" % where)
        if it["id"] in seen:
            die("%s repeats id %s" % (where, it["id"]))
        seen.add(it["id"])
        for k in ("date", "published"):
            d = real_date(it[k])
            if d is None:
                die("%s %s must be a real YYYY-MM-DD date" % (where, k))
            if d > run:
                die("%s %s is after run_date" % (where, k))
        for k, cap in G20_TEXT.items():
            v = it[k]
            if not isinstance(v, str) or not v.strip() or len(v) > cap or has_control(v):
                die("%s %s must be 1-%d plain characters" % (where, k, cap))
        if it["topic"] not in G20_TOPICS:
            die("%s has unknown topic %r" % (where, it["topic"]))
        if it["source_type"] not in G20_SOURCES:
            die("%s has unknown source_type %r" % (where, it["source_type"]))
        p = it["parties"]
        if not isinstance(p, list) or not p or len(p) > 25 or len(set(p)) != len(p) \
                or not all(isinstance(x, str) and G20_PARTY.match(x) for x in p):
            die("%s parties must be G20 or two-letter country codes" % where)
        if not https_url(it["source_url"]):
            die("%s source_url must be an https URL" % where)
    return doc["run_date"]


def dumps(obj):
    return json.dumps(obj, separators=(",", ":"), ensure_ascii=False)


def install_g20(doc):
    run = check_g20(doc, "g20 input")
    path = os.path.join(DATA, "g20", run + ".json")
    if os.path.exists(path):
        with open(path, encoding="utf-8") as f:
            if f.read() == dumps(doc):
                print("g20 %s already installed, unchanged" % run)
                return
        die("g20/%s.json exists with different content; earlier files are never edited" % run)
    write(path, doc)
    print("g20 %s installed, %d items" % (run, len(doc["items"])))


def build_g20():
    runs = sorted(dates_in("g20"))
    kept, read, dupes = {}, 0, 0
    for d in runs:
        doc = load(os.path.join(DATA, "g20", d + ".json"))
        if check_g20(doc, "g20/%s.json" % d) != d:
            die("g20/%s.json run_date does not match its file name" % d)
        for it in doc["items"]:
            read += 1
            prev = kept.get(it["id"])
            if prev is None:
                kept[it["id"]] = it
            elif dumps(prev) == dumps(it):
                dupes += 1
            else:
                die("g20 id %s appears twice with different content" % it["id"])
    ordered = sorted(kept.values(), key=lambda it: (it["date"], it["id"]), reverse=True)
    shown = ordered[:G20_CAP]
    truncated = len(ordered) - len(shown)
    if read - dupes != len(kept) or len(shown) + truncated != len(kept):
        die("g20 counts do not reconcile")
    print("g20: files=%d read=%d dupes=%d kept=%d published=%d truncated=%d"
          % (len(runs), read, dupes, len(kept), len(shown), truncated))
    return {"schema": 1, "checked": runs[-1] if runs else None, "files": len(runs),
            "items_total": len(kept), "truncated": truncated, "items": shown}


def write(path, obj):
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, "w", encoding="utf-8") as f:
        f.write(dumps(obj))


def dates_in(subdir):
    d = os.path.join(DATA, subdir)
    if not os.path.isdir(d):
        return []
    return sorted((f[:-5] for f in os.listdir(d) if f.endswith(".json") and DATE.match(f[:-5])),
                  reverse=True)


def main():
    global DATA
    ap = argparse.ArgumentParser()
    ap.add_argument("--snapshot")
    ap.add_argument("--brief")
    ap.add_argument("--g20")
    ap.add_argument("--data-dir", default=DATA)
    args = ap.parse_args()
    DATA = os.path.abspath(args.data_dir)

    universe = load(os.path.join(DATA, "universe.json"))
    tickers = {c["ticker"] for c in universe.get("companies", [])}
    if not tickers:
        die("universe.json lists no companies")
    g20_doc = load(args.g20) if args.g20 else None
    if g20_doc is not None:
        check_g20(g20_doc, "g20 input")

    if args.snapshot:
        doc = load(args.snapshot)
        as_of, priced, missing = check_snapshot(doc, tickers)
        write(os.path.join(DATA, "snapshots", as_of + ".json"), doc)
        print("snapshot %s installed — %d/%d companies priced" % (as_of, priced, len(tickers)))
        if missing:
            print("  no value this week for: %s" % ", ".join(missing))

    if args.brief:
        doc = load(args.brief)
        date = check_brief(doc)
        write(os.path.join(DATA, "briefs", date + ".json"), doc)
        print("brief %s installed — %d items" % (date, len(doc["items"])))

    snaps, briefs, history = dates_in("snapshots"), [], []
    for d in reversed(snaps):
        doc = load(os.path.join(DATA, "snapshots", d + ".json"))
        total = sum((v or {}).get("mcap_usd_b") or 0 for v in doc["values"].values())
        history.append({"as_of": d, "total_usd_b": round(total, 2)})
    for d in dates_in("briefs"):
        doc = load(os.path.join(DATA, "briefs", d + ".json"))
        briefs.append({"date": d, "week_label": doc.get("week_label", ""), "title": doc.get("title", "")})

    if g20_doc is not None:
        install_g20(g20_doc)

    if not snaps:
        die("no snapshots on disk — nothing to publish")
    g20 = build_g20()

    write(os.path.join(DATA, "manifest.json"), {
        "schema": 1,
        "updated": snaps[0],
        "snapshots": snaps,
        "briefs": briefs,
        "history": history,
        "g20": g20,
    })
    print("manifest rebuilt — %d snapshots, %d briefs, latest %s at $%.2fT"
          % (len(snaps), len(briefs), snaps[0], history[-1]["total_usd_b"] / 1000))


if __name__ == "__main__":
    main()
