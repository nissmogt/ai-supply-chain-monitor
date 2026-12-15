import copy
import json
import os
import shutil
import subprocess
import sys
import tempfile
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
SCRIPT = os.path.join(ROOT, "scripts", "aisc_update.py")
REAL = os.path.join(ROOT, "data", "aisc")


def g20_item(**over):
    base = {"id": "2026-01-10-sample-item", "date": "2026-01-10", "published": "2026-01-10",
            "headline": "H", "summary": "S", "topic": "energy", "source_type": "leaders-declaration",
            "parties": ["G20"], "source_name": "N", "source_url": "https://example.invalid/a"}
    base.update(over)
    return base


def g20_doc(items, run="2026-01-12"):
    return {"schema": 1, "run_date": run, "retrieved_utc": run + "T20:00:00Z", "items": items}


class Data:
    def __enter__(self):
        self.td = tempfile.TemporaryDirectory()
        self.data = os.path.join(self.td.name, "aisc")
        os.makedirs(os.path.join(self.data, "snapshots"))
        with open(os.path.join(self.data, "universe.json"), "w") as f:
            json.dump({"companies": [{"ticker": "TKA"}, {"ticker": "TKB"}]}, f)
        self.put("snapshots/2026-01-12.json", {"as_of": "2026-01-12", "run_date": "2026-01-12",
                                                "values": {"TKA": {"mcap_usd_b": 10}, "TKB": {"mcap_usd_b": 5}}})
        return self

    def __exit__(self, *a):
        self.td.cleanup()

    def put(self, rel, obj):
        p = os.path.join(self.data, rel)
        os.makedirs(os.path.dirname(p), exist_ok=True)
        with open(p, "w", encoding="utf-8") as f:
            f.write(obj if isinstance(obj, str) else json.dumps(obj, separators=(",", ":"), ensure_ascii=False))
        return p

    def tmp(self, name, obj):
        p = os.path.join(self.td.name, name)
        with open(p, "w", encoding="utf-8") as f:
            json.dump(obj, f)
        return p

    def run(self, *args):
        return subprocess.run([sys.executable, "-I", SCRIPT, "--data-dir", self.data, *args],
                              capture_output=True, text=True)

    def manifest(self):
        with open(os.path.join(self.data, "manifest.json"), encoding="utf-8") as f:
            return json.load(f)

    def tree(self):
        out = {}
        for base, _, names in os.walk(self.data):
            for n in names:
                p = os.path.join(base, n)
                out[os.path.relpath(p, self.data)] = open(p, "rb").read()
        return out


class UpdateTests(unittest.TestCase):
    def test_real_data_legacy_keys_unchanged(self):
        with tempfile.TemporaryDirectory() as td:
            data = os.path.join(td, "aisc")
            shutil.copytree(REAL, data)
            before = json.load(open(os.path.join(data, "manifest.json")))
            r = subprocess.run([sys.executable, "-I", SCRIPT, "--data-dir", data], capture_output=True, text=True)
            self.assertEqual(r.returncode, 0, r.stderr)
            after = json.load(open(os.path.join(data, "manifest.json")))
            for k in ("schema", "updated", "snapshots", "briefs", "history"):
                self.assertEqual(before[k], after[k], k)
            self.assertIn("g20", after)

    def test_no_g20_dir_gives_empty_block(self):
        with Data() as d:
            r = d.run()
            self.assertEqual(r.returncode, 0, r.stderr)
            self.assertEqual(d.manifest()["g20"], {"schema": 1, "checked": None, "files": 0,
                                                   "items_total": 0, "truncated": 0, "items": []})

    def test_empty_items_sets_checked(self):
        with Data() as d:
            r = d.run("--g20", d.tmp("g.json", g20_doc([])))
            self.assertEqual(r.returncode, 0, r.stderr)
            g = d.manifest()["g20"]
            self.assertEqual((g["checked"], g["files"], g["items_total"], g["items"]), ("2026-01-12", 1, 0, []))

    def test_valid_item_published(self):
        with Data() as d:
            r = d.run("--g20", d.tmp("g.json", g20_doc([g20_item()])))
            self.assertEqual(r.returncode, 0, r.stderr)
            self.assertEqual(d.manifest()["g20"]["items"], [g20_item()])
            self.assertIn("g20: files=1 read=1 dupes=0 kept=1 published=1 truncated=0", r.stdout)

    def test_bad_inputs_exit_nonzero_and_write_nothing(self):
        bad = [
            g20_item(topic="weather"),
            g20_item(source_type="blog"),
            g20_item(date="2026-02-30"),
            g20_item(date="2026-01-13"),
            g20_item(published="2026-01-13"),
            g20_item(id="BAD ID"),
            g20_item(parties=["usa"]),
            g20_item(parties=[]),
            g20_item(headline=""),
            g20_item(headline="x" * 201),
            g20_item(summary="a‮b"),
            g20_item(source_url="javascript:alert(1)"),
            g20_item(source_url="http://example.invalid/a"),
            g20_item(source_url="https://"),
            g20_item(extra="x"),
            {k: v for k, v in g20_item().items() if k != "summary"},
        ]
        for it in bad:
            with Data() as d:
                before = d.tree()
                r = d.run("--g20", d.tmp("g.json", g20_doc([it])))
                self.assertNotEqual(r.returncode, 0, it)
                self.assertEqual(d.tree(), before, it)

    def test_bad_envelope_rejected(self):
        docs = [dict(g20_doc([]), schema=2), dict(g20_doc([]), retrieved_utc="2026-01-12 20:00"),
                dict(g20_doc([]), retrieved_utc="2026-01-11T20:00:00Z"), dict(g20_doc([]), items={}),
                dict(g20_doc([]), extra=1), g20_doc([g20_item(), g20_item()])]
        for doc in docs:
            with Data() as d:
                self.assertNotEqual(d.run("--g20", d.tmp("g.json", doc)).returncode, 0, doc)

    def test_same_file_twice_is_noop(self):
        with Data() as d:
            p = d.tmp("g.json", g20_doc([g20_item()]))
            self.assertEqual(d.run("--g20", p).returncode, 0)
            first = d.tree()
            r = d.run("--g20", p)
            self.assertEqual(r.returncode, 0, r.stderr)
            self.assertIn("unchanged", r.stdout)
            self.assertEqual(d.tree(), first)

    def test_changed_file_for_same_run_refused(self):
        with Data() as d:
            self.assertEqual(d.run("--g20", d.tmp("a.json", g20_doc([g20_item()]))).returncode, 0)
            before = d.tree()
            r = d.run("--g20", d.tmp("b.json", g20_doc([g20_item(summary="T")])))
            self.assertNotEqual(r.returncode, 0)
            self.assertEqual(d.tree(), before)

    def test_cross_file_duplicate_counted(self):
        with Data() as d:
            d.put("g20/2026-01-11.json", g20_doc([g20_item()], run="2026-01-11"))
            r = d.run("--g20", d.tmp("g.json", g20_doc([g20_item()])))
            self.assertEqual(r.returncode, 0, r.stderr)
            self.assertIn("g20: files=2 read=2 dupes=1 kept=1 published=1 truncated=0", r.stdout)
            self.assertEqual(d.manifest()["g20"]["items_total"], 1)

    def test_conflicting_duplicate_dies(self):
        with Data() as d:
            d.put("g20/2026-01-11.json", g20_doc([g20_item()], run="2026-01-11"))
            r = d.run("--g20", d.tmp("g.json", g20_doc([g20_item(headline="Other")])))
            self.assertNotEqual(r.returncode, 0)

    def test_file_name_must_match_run_date(self):
        with Data() as d:
            d.put("g20/2026-01-11.json", g20_doc([], run="2026-01-10"))
            self.assertNotEqual(d.run().returncode, 0)

    def test_bad_file_on_disk_fails_loudly(self):
        with Data() as d:
            d.put("g20/2026-01-11.json", g20_doc([g20_item(source_url="javascript:x")], run="2026-01-11"))
            self.assertNotEqual(d.run().returncode, 0)

    def test_cap_and_truncated_reconcile(self):
        with Data() as d:
            items = [g20_item(id="2026-01-10-item-%03d" % i) for i in range(65)]
            r = d.run("--g20", d.tmp("g.json", g20_doc(items)))
            self.assertEqual(r.returncode, 0, r.stderr)
            g = d.manifest()["g20"]
            self.assertEqual((g["items_total"], len(g["items"]), g["truncated"]), (65, 60, 5))
            self.assertEqual(g["items"][0]["id"], "2026-01-10-item-064")
            self.assertIn("kept=65 published=60 truncated=5", r.stdout)

    def test_items_ordered_newest_first(self):
        with Data() as d:
            items = [g20_item(id="2026-01-01-old-one", date="2026-01-01"), g20_item(id="2026-01-11-new-one", date="2026-01-11")]
            self.assertEqual(d.run("--g20", d.tmp("g.json", g20_doc(items))).returncode, 0)
            self.assertEqual([i["id"] for i in d.manifest()["g20"]["items"]], ["2026-01-11-new-one", "2026-01-01-old-one"])

    def test_brief_with_unsafe_source_url_refused(self):
        brief = {"date": "2026-01-12", "items": [{"headline": "H", "summary": "S", "layer": "energy",
                                                  "source_url": "javascript:alert(1)"}]}
        with Data() as d:
            before = d.tree()
            self.assertNotEqual(d.run("--brief", d.tmp("b.json", brief)).returncode, 0)
            self.assertEqual(d.tree(), before)

    def test_brief_with_https_source_url_accepted(self):
        brief = {"date": "2026-01-12", "items": [{"headline": "H", "summary": "S", "layer": "energy",
                                                  "source_url": "https://example.invalid/a"}]}
        with Data() as d:
            self.assertEqual(d.run("--brief", d.tmp("b.json", brief)).returncode, 0)

    def test_bad_g20_blocks_snapshot_install(self):
        with Data() as d:
            before = d.tree()
            snap = {"as_of": "2026-01-13", "run_date": "2026-01-13", "values": {"TKA": {"mcap_usd_b": 1}, "TKB": {"mcap_usd_b": 1}}}
            r = d.run("--snapshot", d.tmp("s.json", snap), "--g20", d.tmp("g.json", g20_doc([g20_item(topic="x")])))
            self.assertNotEqual(r.returncode, 0)
            self.assertEqual(d.tree(), before)
