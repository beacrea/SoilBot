"""Tests for tools/profiles.py. Run: python -m unittest discover -s tools -p 'test_*.py'"""
from __future__ import annotations

import json
import shutil
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import profiles as P  # noqa: E402

FIX = Path(__file__).resolve().parent / "fixtures"


def msgs(issues, level="error"):
    return " | ".join(i.msg for i in issues if i.level == level)


class LibraryTestCase(unittest.TestCase):
    """Each test gets a temp copy of the real library so --fix/import never touch the repo."""

    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp())
        self.plants = self.tmp / "plants"
        self.templates = self.tmp / "templates"
        shutil.copytree(P.PLANTS_DIR, self.plants)
        shutil.copytree(P.TEMPLATES_DIR, self.templates)

    def tearDown(self):
        shutil.rmtree(self.tmp)

    def lint(self, fix=False):
        return P.lint(self.plants, self.templates, fix=fix)

    def add_bad(self, name):
        shutil.copy(FIX / "bad" / f"{name}.json", self.plants / f"{name}.json")
        issues, _ = self.lint()
        return [i for i in issues if i.path.endswith(f"{name}.json")]


class TestLint(LibraryTestCase):
    def test_repo_library_is_clean(self):
        issues, plants = P.lint()
        self.assertEqual(P.errors_only(issues), [], msgs(issues))
        self.assertIn("default", plants)

    def test_bad_fixtures(self):
        expected = {
            "out_of_range": "maximum of 99",
            "unordered": "need tooWetAbove > happyAbove > thirstyAbove",
            "narrow_gap": "bands need >= 5 % gaps",
            "long_name": "is too long",
            "non_ascii": "does not match",
            "reserved_char": "does not match",
            "extra_key": "Additional properties are not allowed",
            "id_mismatch": "must match file name",
            "dup_alias": "alias 'devil's ivy' also claimed by",
            "opb_missing_ref": "'sourceRef' is a required property",
            "bad_json": "invalid JSON",
        }
        for name, needle in expected.items():
            with self.subTest(name):
                shutil.copy(FIX / "bad" / f"{name}.json", self.plants / f"{name}.json")
                try:
                    # cross-file rules (dup alias) may land on either file: check all issues
                    self.assertIn(needle, msgs(self.lint()[0]))
                finally:
                    (self.plants / f"{name}.json").unlink()

    def test_dry_category_is_warning_not_error(self):
        issues = self.add_bad("dry_category_warn")
        self.assertEqual(msgs(issues), "")
        self.assertIn("looks wet for a cactus", msgs(issues, "warning"))

    def test_duplicate_name_rejected(self):
        d = json.loads((self.plants / "pothos.json").read_text())
        d["id"], d["aliases"] = "pothos2", []
        (self.plants / "pothos2.json").write_text(P.canonical_text(d, P.key_order(P.load_schema())))
        self.assertIn("names must be unique", msgs(self.lint()[0]))

    def test_alias_shadowing_id_rejected(self):
        d = json.loads((self.plants / "basil.json").read_text())
        d["aliases"] = ["tomato"]
        (self.plants / "basil.json").write_text(P.canonical_text(d, P.key_order(P.load_schema())))
        self.assertIn("shadows plant id", msgs(self.lint()[0]))

    def test_fix_is_idempotent(self):
        p = self.plants / "basil.json"
        p.write_text(json.dumps(json.loads(p.read_text()), indent=4, sort_keys=True))
        self.assertIn("not canonically formatted", msgs(self.lint()[0]))
        self.lint(fix=True)
        once = p.read_text()
        self.lint(fix=True)
        self.assertEqual(once, p.read_text())
        self.assertEqual(P.errors_only(self.lint()[0]), [])

    def test_template_is_validated(self):
        t = self.templates / "plant.template.json"
        d = json.loads(t.read_text())
        d["happyAbove"] = 99
        t.write_text(P.canonical_text(d, P.key_order(P.load_schema())))
        self.assertIn("need tooWetAbove", msgs(self.lint()[0]))


class TestGenerate(unittest.TestCase):
    def test_committed_output_is_fresh(self):
        self.assertEqual(P.cmd_check(None), 0)

    def test_render_is_sorted_and_deterministic(self):
        _, plants = P.lint()
        a, b = P.render(plants), P.render(dict(reversed(list(plants.items()))))
        self.assertEqual(a, b)
        ids = [line.split('"')[1] for line in a["plants.h"].splitlines() if line.strip().startswith('{"')]
        self.assertEqual(ids, sorted(ids))
        self.assertIn('DEFAULT_PLANT_ID = "default"', a["plants.h"])


class FakeApi:
    """Stands in for openplantbook_sdk.OpenPlantBookApi using synthetic fixtures."""

    def __init__(self, fail_times=0, retry_after="7"):
        self.calls, self.fail_times, self.retry_after = [], fail_times, retry_after

    def _maybe_fail(self):
        if self.fail_times:
            self.fail_times -= 1

            class RateLimitError(Exception):
                pass

            class Cause(Exception):
                headers = {"Retry-After": self.retry_after}

            err = RateLimitError()
            err.__cause__ = Cause()
            raise err

    async def async_plant_search(self, q):
        self.calls.append(("search", q))
        self._maybe_fail()
        f = FIX / "opb" / f"search_{q}.json"
        return json.loads(f.read_text()) if f.exists() else {"count": 0, "results": []}

    async def async_plant_detail_get(self, pid):
        self.calls.append(("detail", pid))
        self._maybe_fail()
        return json.loads((FIX / "opb" / f"detail_{pid.replace(' ', '_')}.json").read_text())


class TestOpenPlantbook(LibraryTestCase):
    def client(self, **kw):
        self.sleeps = []
        return P.OpbClient(api=FakeApi(**kw), cache_dir=self.tmp / "cache", sleep=self.sleeps.append)

    def test_band_mapping(self):
        self.assertEqual(P.map_bands(20, 65), (65, 31, 20))
        self.assertEqual(P.map_bands(0, 100), (99, 25, 1))  # clamped into schema range

    def test_import_writes_linted_plant(self):
        out = []
        path = P.import_plant(self.client(), "pepper", pick=0, plants_dir=self.plants, out=out.append)
        d = json.loads(path.read_text())
        self.assertEqual(path.name, "capsicum_annuum.json")
        self.assertEqual((d["tooWetAbove"], d["happyAbove"], d["thirstyAbove"]), (65, 31, 20))
        self.assertEqual((d["source"], d["sourceRef"], d["estimate"]), ("openplantbook", "capsicum annuum", True))
        self.assertEqual(d["category"], "vegetable")
        self.assertEqual(d["aliases"], ["chili pepper", "bell pepper", "Paprika"])
        self.assertNotIn("min_temp", json.dumps(d))  # only thresholds, no bulk data
        self.assertEqual(P.errors_only([i for i in self.lint()[0] if i.path.endswith(path.name)]), [])

    def test_multiple_matches_require_pick(self):
        with self.assertRaises(SystemExit) as cm:
            P.import_plant(self.client(), "pepper", plants_dir=self.plants, out=lambda *_: None)
        self.assertIn("--pick", str(cm.exception))

    def test_sanitizes_untrusted_text(self):
        d = P.build_plant(json.loads((FIX / "opb" / "detail_unicode.json").read_text()))
        self.assertRegex(d["name"], r"^[A-Za-z0-9 .'()&+/-]{1,16}$")
        self.assertRegex(d["id"], r"^[a-z][a-z0-9_]{0,23}$")
        self.assertEqual(d["category"], "succulent")

    def test_narrow_span_flagged_not_adjusted(self):
        d = P.build_plant(json.loads((FIX / "opb" / "detail_narrow.json").read_text()))
        self.assertEqual((d["tooWetAbove"], d["happyAbove"], d["thirstyAbove"]), (47, 42, 40))
        self.assertIn("gaps", msgs(P.check_bands(d, "x")))
        self.assertEqual(d["category"], "general")

    def test_missing_moisture_rejected(self):
        with self.assertRaises(ValueError):
            P.build_plant(json.loads((FIX / "opb" / "detail_no_moist.json").read_text()))

    def test_rate_limit_retry_honours_retry_after(self):
        c = self.client(fail_times=2, retry_after="7")
        self.assertEqual(len(c.search("pepper")), 2)
        self.assertEqual(self.sleeps, [7.0, 7.0])

    def test_rate_limit_gives_up(self):
        c = self.client(fail_times=10)
        c.max_retries = 1
        with self.assertRaises(Exception):
            c.search("pepper")

    def test_cache_prevents_second_call(self):
        c = self.client()
        c.search("pepper"); c.search("pepper")
        self.assertEqual(c.api.calls, [("search", "pepper")])

    def test_overwrite_guard(self):
        c = self.client()
        with self.assertRaises(SystemExit) as cm:
            P.import_plant(c, "pepper", pick=0, plant_id="pothos", plants_dir=self.plants, out=lambda *_: None)
        self.assertIn("--force", str(cm.exception))

    def test_missing_credentials(self):
        import os
        saved = {k: os.environ.pop(k, None) for k in ("OPB_CLIENT_ID", "OPB_CLIENT_SECRET")}
        try:
            with self.assertRaises(SystemExit) as cm:
                P.OpbClient()
            self.assertIn("OPB_CLIENT_ID", str(cm.exception))
        finally:
            for k, v in saved.items():
                if v is not None:
                    os.environ[k] = v


if __name__ == "__main__":
    unittest.main()
