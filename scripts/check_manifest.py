import argparse
import ast
import hashlib
import json
import os
import sys
from datetime import datetime, timezone

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
SKIP = {"manifest.json", "manifest_log.json"}


class ManifestError(Exception):
    pass


def sha(data):
    return hashlib.sha256(data).hexdigest()


def scan(tests_dir):
    tests, files = {}, {}
    for base, dirs, names in os.walk(tests_dir):
        dirs[:] = sorted(d for d in dirs if d != "__pycache__")
        for n in sorted(names):
            rel = os.path.relpath(os.path.join(base, n), tests_dir).replace(os.sep, "/")
            if rel in SKIP or n.endswith(".pyc"):
                continue
            raw = open(os.path.join(base, n), "rb").read()
            files[rel] = sha(raw.replace(b"\r\n", b"\n"))
            if base != tests_dir or not (n.startswith("test_") and n.endswith(".py")):
                continue
            src = raw.decode("utf-8").replace("\r\n", "\n")
            lines = src.split("\n")
            mod = n[:-3]
            for node in ast.parse(src).body:
                if not isinstance(node, ast.ClassDef):
                    continue
                seen = set()
                for fn in node.body:
                    if not isinstance(fn, (ast.FunctionDef, ast.AsyncFunctionDef)) or not fn.name.startswith("test"):
                        continue
                    if fn.name in seen:
                        raise ManifestError(f"duplicate test {mod}.{node.name}.{fn.name}")
                    seen.add(fn.name)
                    start = min([fn.lineno] + [d.lineno for d in fn.decorator_list])
                    body = "\n".join(lines[start - 1:fn.end_lineno]).encode("utf-8")
                    tests[f"{mod}.{node.name}.{fn.name}"] = sha(body)
    return tests, files


def diff(old, new):
    added = sorted(set(new) - set(old))
    removed = sorted(set(old) - set(new))
    changed = sorted(k for k in set(old) & set(new) if old[k] != new[k])
    return added, removed, changed


def load(path, default):
    if not os.path.exists(path):
        return default
    try:
        return json.load(open(path, encoding="utf-8"))
    except ValueError:
        raise ManifestError(f"corrupt {os.path.basename(path)}")


def main(argv=None):
    p = argparse.ArgumentParser(prog="check_manifest")
    p.add_argument("--tests-dir", default=os.path.join(ROOT, "tests"))
    p.add_argument("--update", action="store_true")
    p.add_argument("--reason", default="")
    p.add_argument("--allow-removed", action="store_true")
    a = p.parse_args(argv)
    mpath = os.path.join(a.tests_dir, "manifest.json")
    lpath = os.path.join(a.tests_dir, "manifest_log.json")
    try:
        tests, files = scan(a.tests_dir)
        man = load(mpath, {"schema": 1, "tests": {}, "files": {}})
        log = load(lpath, [])
        if man.get("schema") != 1 or not isinstance(man.get("tests"), dict) or not isinstance(man.get("files"), dict) or not isinstance(log, list):
            raise ManifestError("corrupt manifest")
    except ManifestError as e:
        print(f"error: {e}", file=sys.stderr)
        return 2
    t_add, t_rem, t_chg = diff(man["tests"], tests)
    f_add, f_rem, f_chg = diff(man["files"], files)
    report = {"added": t_add, "removed": t_rem, "changed": t_chg, "files_changed": sorted(f_add + f_rem + f_chg)}
    dirty = any(report.values())
    if not a.update:
        tampered = os.path.exists(mpath) and (not log or log[-1].get("manifest_sha256") != sha(open(mpath, "rb").read()))
        for k, v in report.items():
            for x in v:
                print(f"{k}: {x}")
        if tampered:
            print("manifest does not match its log", file=sys.stderr)
        print(f"tests={len(tests)} clean={not dirty and not tampered}")
        return 1 if dirty or tampered else 0
    if not dirty:
        print("no change")
        return 0
    reason = " ".join(a.reason.split())[:300]
    if len(reason) < 10:
        print("error: --reason of at least 10 characters required", file=sys.stderr)
        return 2
    if t_rem and not a.allow_removed:
        print("error: removed tests need --allow-removed", file=sys.stderr)
        return 2
    prev = sha(open(mpath, "rb").read()) if os.path.exists(mpath) else None
    text = json.dumps({"schema": 1, "tests": tests, "files": files}, indent=1, sort_keys=True) + "\n"
    with open(mpath, "w", encoding="utf-8") as f:
        f.write(text)
    log.append({"date": datetime.now(timezone.utc).date().isoformat(), "reason": reason, **report,
                "prev_manifest_sha256": prev, "manifest_sha256": sha(text.encode("utf-8"))})
    with open(lpath, "w", encoding="utf-8") as f:
        f.write(json.dumps(log, indent=1) + "\n")
    print(f"updated tests={len(tests)}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
