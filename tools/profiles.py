#!/usr/bin/env python3
"""SoilBot plant library tool.

  lint [--fix]                      validate plants/ + templates/ (schema + cross-field rules)
  generate                          lint, then write generated/plants.h + generated/plant_options.yaml
  check                             fail if generated/ is stale
  list [--category C]               print the library
  import-openplantbook QUERY        fetch one plant from OpenPlantbook into plants/<id>.json
"""
from __future__ import annotations

import argparse
import asyncio
import json
import os
import re
import sys
import time
import unicodedata
from dataclasses import dataclass
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
PLANTS_DIR = ROOT / "plants"
TEMPLATES_DIR = ROOT / "templates"
SCHEMA_PATH = ROOT / "schema" / "plant.schema.json"
GEN_DIR = ROOT / "generated"
CACHE_DIR = ROOT / ".cache" / "openplantbook"

MIN_GAP = 5  # minimum % between adjacent band thresholds
DRY_CATEGORIES = {"succulent", "cactus"}
DRY_CATEGORY_MAX_THIRSTY = 35
SCHEMA_REF = "../schema/plant.schema.json"


@dataclass(frozen=True)
class Issue:
    path: str
    where: str
    msg: str
    level: str = "error"

    def __str__(self) -> str:
        loc = f"{self.path}:{self.where}" if self.where else self.path
        return f"{self.level}: {loc}: {self.msg}"


# ---------------------------------------------------------------- helpers

def load_schema() -> dict:
    return json.loads(SCHEMA_PATH.read_text())


def key_order(schema: dict) -> list[str]:
    return list(schema["properties"].keys())


def canonical_text(data: dict, order: list[str]) -> str:
    ordered = {k: data[k] for k in order if k in data}
    ordered.update({k: v for k, v in data.items() if k not in ordered})
    return json.dumps(ordered, indent=2, ensure_ascii=False) + "\n"


def rel(p: Path) -> str:
    try:
        return str(p.relative_to(ROOT))
    except ValueError:
        return str(p)


def _validator(schema: dict):
    from jsonschema import Draft202012Validator

    return Draft202012Validator(schema, format_checker=Draft202012Validator.FORMAT_CHECKER)


def check_bands(d: dict, path: str) -> list[Issue]:
    out: list[Issue] = []
    w, h, t = d.get("tooWetAbove"), d.get("happyAbove"), d.get("thirstyAbove")
    if not all(isinstance(x, int) for x in (w, h, t)):
        return out  # schema already reported it
    if not (w > h > t):
        out.append(Issue(path, "bands", f"need tooWetAbove > happyAbove > thirstyAbove, got {w} / {h} / {t}"))
    else:
        for hi_name, hi, lo_name, lo in (("tooWetAbove", w, "happyAbove", h), ("happyAbove", h, "thirstyAbove", t)):
            if hi - lo < MIN_GAP:
                out.append(Issue(path, "bands", f"{hi_name} - {lo_name} = {hi - lo}; bands need >= {MIN_GAP} % gaps"))
    if d.get("category") in DRY_CATEGORIES and t > DRY_CATEGORY_MAX_THIRSTY:
        out.append(Issue(path, "thirstyAbove",
                         f"{t} looks wet for a {d['category']} (usually <= {DRY_CATEGORY_MAX_THIRSTY})", "warning"))
    return out


def lint(plants_dir: Path = PLANTS_DIR, templates_dir: Path = TEMPLATES_DIR, fix: bool = False
         ) -> tuple[list[Issue], dict[str, dict]]:
    """Return (issues, plants-by-id). Only plants_dir entries feed codegen."""
    schema = load_schema()
    validator = _validator(schema)
    order = key_order(schema)
    issues: list[Issue] = []
    plants: dict[str, dict] = {}
    names: dict[str, str] = {}
    aliases: dict[str, str] = {}

    files = [(p, False) for p in sorted(plants_dir.glob("*.json"))]
    files += [(p, True) for p in sorted(templates_dir.glob("*.json"))] if templates_dir.exists() else []
    if not any(not is_tpl for _, is_tpl in files):
        issues.append(Issue(rel(plants_dir), "", "library is empty"))

    for path, is_template in files:
        rp = rel(path)
        raw = path.read_text(encoding="utf-8")
        try:
            data = json.loads(raw)
        except json.JSONDecodeError as e:
            issues.append(Issue(rp, f"{e.lineno}:{e.colno}", f"invalid JSON: {e.msg}"))
            continue
        if not isinstance(data, dict):
            issues.append(Issue(rp, "", "top level must be an object"))
            continue

        schema_errors = sorted(validator.iter_errors(data), key=lambda e: list(e.absolute_path))
        for err in schema_errors:
            where = "/".join(str(x) for x in err.absolute_path) or "(root)"
            issues.append(Issue(rp, where, err.message))
        issues.extend(check_bands(data, rp))

        canon = canonical_text(data, order)
        if raw != canon:
            if fix:
                path.write_text(canon, encoding="utf-8")
            else:
                issues.append(Issue(rp, "", "not canonically formatted (run: profiles.py lint --fix)"))

        if is_template:
            continue
        pid = data.get("id")
        if isinstance(pid, str):
            if pid != path.stem:
                issues.append(Issue(rp, "id", f"'{pid}' must match file name '{path.stem}'"))
            if pid in plants:
                issues.append(Issue(rp, "id", f"duplicate id '{pid}'"))
            plants[pid] = data
        name = data.get("name")
        if isinstance(name, str):
            if name.lower() in names:
                issues.append(Issue(rp, "name", f"'{name}' already used by '{names[name.lower()]}' (names must be unique: they are select options)"))
            names.setdefault(name.lower(), path.stem)
        for a in data.get("aliases", []) if isinstance(data.get("aliases"), list) else []:
            if not isinstance(a, str):
                continue
            k = a.strip().lower()
            if k in aliases and aliases[k] != path.stem:
                issues.append(Issue(rp, "aliases", f"alias '{a}' also claimed by '{aliases[k]}'"))
            aliases.setdefault(k, path.stem)

    # aliases must not shadow another plant's id
    for k, owner in aliases.items():
        if k in plants and k != owner:
            issues.append(Issue(rel(plants_dir / f"{owner}.json"), "aliases", f"alias '{k}' shadows plant id '{k}'"))
    return issues, plants


def errors_only(issues: list[Issue]) -> list[Issue]:
    return [i for i in issues if i.level == "error"]


# ---------------------------------------------------------------- codegen

def _c_str(s: str) -> str:
    return json.dumps(s)  # printable ASCII guaranteed by schema; JSON escaping is valid C


def render(plants: dict[str, dict]) -> dict[str, str]:
    items = sorted(plants.values(), key=lambda d: d["id"])
    head = "GENERATED by tools/profiles.py generate from plants/*.json - DO NOT EDIT."
    rows = "\n".join(
        f"    {{{_c_str(d['id'])}, {_c_str(d['name'])}, {d['tooWetAbove']}, {d['happyAbove']}, "
        f"{d['thirstyAbove']}, {'true' if d['estimate'] else 'false'}}},"
        for d in items
    )
    default_id = "default" if "default" in plants else items[0]["id"]
    header = (
        f"#pragma once\n// {head}\n#include \"soilbot/bands.h\"\n\nnamespace soilbot {{\n\n"
        f"inline constexpr PlantProfile PLANTS[] = {{\n{rows}\n}};\n"
        f"inline constexpr size_t PLANT_COUNT = sizeof(PLANTS) / sizeof(PLANTS[0]);\n"
        f"inline constexpr const char *DEFAULT_PLANT_ID = {_c_str(default_id)};\n\n"
        f"}}  // namespace soilbot\n"
    )
    options = f"# {head}\n" + "".join(f"- {json.dumps(d['name'])}\n" for d in items)
    return {"plants.h": header, "plant_options.yaml": options}


def cmd_lint(args) -> int:
    issues, plants = lint(fix=args.fix)
    for i in issues:
        print(i)
    errs = errors_only(issues)
    print(f"{len(plants)} plants, {len(errs)} errors, {len(issues) - len(errs)} warnings")
    return 1 if errs else 0


def cmd_generate(args) -> int:
    issues, plants = lint()
    if errors_only(issues):
        for i in issues:
            print(i)
        print("refusing to generate: fix lint errors first", file=sys.stderr)
        return 1
    GEN_DIR.mkdir(exist_ok=True)
    for name, text in render(plants).items():
        (GEN_DIR / name).write_text(text)
        print(f"wrote {rel(GEN_DIR / name)}")
    return 0


def cmd_check(args) -> int:
    issues, plants = lint()
    if errors_only(issues):
        for i in errors_only(issues):
            print(i)
        return 1
    stale = [n for n, t in render(plants).items()
             if not (GEN_DIR / n).exists() or (GEN_DIR / n).read_text() != t]
    for n in stale:
        print(f"error: generated/{n} is stale (run: profiles.py generate)")
    return 1 if stale else 0


def cmd_list(args) -> int:
    _, plants = lint()
    rows = [d for d in sorted(plants.values(), key=lambda d: (d.get("category", ""), d["id"]))
            if not args.category or d.get("category") == args.category]
    print(f"{'id':<14} {'name':<16} {'category':<10} {'wet>':>5} {'ok>':>4} {'thirsty>':>8}  src")
    for d in rows:
        flag = " (untuned)" if d.get("estimate") and d.get("source") != "estimate" else ""
        print(f"{d['id']:<14} {d['name']:<16} {d.get('category', ''):<10} {d['tooWetAbove']:>5} "
              f"{d['happyAbove']:>4} {d['thirstyAbove']:>8}  {d.get('source', '')}{flag}")
    return 0


# ---------------------------------------------------------------- OpenPlantbook import

CATEGORY_KEYWORDS = [
    ("cactus", ("cactaceae", "cactus", "cacti")),
    ("succulent", ("succulent", "crassulaceae", "aloe", "agave", "echeveria", "sansevieria", "dracaena trifasciata")),
    ("fern", ("fern", "polypodiaceae", "nephrolepis", "pteridaceae")),
    ("aroid", ("araceae", "aroid", "monstera", "philodendron", "epipremnum", "anthurium")),
    ("herb", ("herb", "lamiaceae", "ocimum", "mentha", "thyme", "rosmarinus")),
    ("vegetable", ("solanaceae", "vegetable", "lycopersicum", "capsicum", "cucumis", "lactuca")),
    ("tropical", ("tropical", "marantaceae", "calathea", "goeppertia", "spathiphyllum", "bromeliaceae")),
]


def ascii_fold(text: str) -> str:
    """Untrusted community text -> printable ASCII (HD44780-safe)."""
    folded = unicodedata.normalize("NFKD", str(text)).encode("ascii", "ignore").decode("ascii")
    folded = re.sub(r"[^ -~]", "", folded)
    return re.sub(r"\s+", " ", folded).strip()


def slugify(text: str) -> str:
    s = re.sub(r"[^a-z0-9]+", "_", ascii_fold(text).lower()).strip("_")
    if not s or not s[0].isalpha():
        s = "p_" + s
    return s[:24].rstrip("_")


def map_category(*hints: str) -> str:
    hay = " ".join(ascii_fold(h).lower() for h in hints if h)
    for cat, words in CATEGORY_KEYWORDS:
        if any(w in hay for w in words):
            return cat
    return "general"


def map_bands(min_moist: int, max_moist: int) -> tuple[int, int, int]:
    """OpenPlantbook min/max soil moisture -> (tooWetAbove, happyAbove, thirstyAbove).
    Below min = dry; the lowest quarter of the healthy span = needs water; above max = too wet."""
    lo, hi = int(min_moist), int(max_moist)
    happy = lo + round(0.25 * (hi - lo))
    clamp = lambda v: max(1, min(99, v))  # noqa: E731
    return clamp(hi), clamp(happy), clamp(lo)


def build_plant(detail: dict, plant_id: str | None = None) -> dict:
    pid = str(detail.get("pid", "")).strip()
    display = ascii_fold(detail.get("display_pid") or pid)
    if not pid or not display:
        raise ValueError("OpenPlantbook record has no pid/display_pid")
    try:
        mn, mx = int(detail["min_soil_moist"]), int(detail["max_soil_moist"])
    except (KeyError, TypeError, ValueError) as e:
        raise ValueError(f"record '{pid}' has no usable min/max_soil_moist") from e
    if not (0 <= mn <= 100 and 0 <= mx <= 100):
        raise ValueError(f"record '{pid}' has out-of-range soil moisture {mn}..{mx}")
    wet, happy, thirsty = map_bands(mn, mx)
    name = re.sub(r"[^A-Za-z0-9 .'()&+/-]", "", display.title())[:16].strip() or "Plant"
    aliases: list[str] = []
    raw_alias = detail.get("alias") or ""
    for a in re.split(r"[,;/]", str(raw_alias)):
        a = ascii_fold(a)[:64]
        if a and a.lower() not in {x.lower() for x in aliases} and a.lower() != name.lower():
            aliases.append(a)
    d = {
        "$schema": SCHEMA_REF,
        "id": plant_id or slugify(display),
        "name": name,
        "scientificName": ascii_fold(pid)[:100] or display,
        "category": map_category(str(detail.get("category") or ""), pid, display),
    }
    if aliases:
        d["aliases"] = aliases[:16]
    d.update(tooWetAbove=wet, happyAbove=happy, thirstyAbove=thirsty, estimate=True,
             source="openplantbook", sourceRef=pid[:100], sourceMinMoist=mn, sourceMaxMoist=mx,
             notes="Imported from OpenPlantbook; % scale differs from SoilBot's per-pot calibration - tune on hardware.")
    return d


class OpbClient:
    """Thin wrapper: credentials from env, on-disk cache, 429 backoff. `api` is injectable for tests."""

    def __init__(self, api=None, cache_dir: Path = CACHE_DIR, max_retries: int = 3, sleep=time.sleep):
        if api is None:
            cid, secret = os.environ.get("OPB_CLIENT_ID"), os.environ.get("OPB_CLIENT_SECRET")
            if not cid or not secret:
                raise SystemExit("error: set OPB_CLIENT_ID and OPB_CLIENT_SECRET (free account at open.plantbook.io)")
            from openplantbook_sdk import OpenPlantBookApi

            api = OpenPlantBookApi(cid, secret)
        self.api, self.cache_dir, self.max_retries, self.sleep = api, cache_dir, max_retries, sleep

    def _cached(self, key: str, fetch):
        self.cache_dir.mkdir(parents=True, exist_ok=True)
        f = self.cache_dir / (re.sub(r"[^a-zA-Z0-9_.-]", "_", key) + ".json")
        if f.exists():
            return json.loads(f.read_text())
        for attempt in range(self.max_retries + 1):
            try:
                result = asyncio.run(fetch())
                break
            except Exception as e:  # SDK raises RateLimitError (cause: aiohttp ClientResponseError)
                if type(e).__name__ != "RateLimitError" or attempt == self.max_retries:
                    raise
                headers = getattr(e.__cause__, "headers", None) or {}
                try:
                    wait = float(headers.get("Retry-After", ""))
                except ValueError:
                    wait = 2.0 ** (attempt + 1)
                wait = min(wait, 120.0)
                print(f"rate limited; retrying in {wait:.0f}s", file=sys.stderr)
                self.sleep(wait)
        f.write_text(json.dumps(result))
        return result

    def search(self, query: str) -> list[dict]:
        res = self._cached(f"search_{query.lower()}", lambda: self.api.async_plant_search(query))
        return list((res or {}).get("results", []))

    def detail(self, pid: str) -> dict:
        return self._cached(f"detail_{pid.lower()}", lambda: self.api.async_plant_detail_get(pid))


def import_plant(client: OpbClient, query: str, pick: int | None = None, plant_id: str | None = None,
                 force: bool = False, plants_dir: Path = PLANTS_DIR, out=print) -> Path:
    if len(query.strip()) < 3:
        raise SystemExit("error: query must be at least 3 characters")
    results = client.search(query)
    if not results:
        raise SystemExit(f"error: no OpenPlantbook results for '{query}'")
    if pick is None and len(results) > 1:
        for n, r in enumerate(results[:20]):
            out(f"  [{n}] {ascii_fold(r.get('display_pid', ''))}  (pid: {ascii_fold(r.get('pid', ''))})")
        raise SystemExit("multiple matches: re-run with --pick N")
    idx = pick or 0
    if not 0 <= idx < len(results):
        raise SystemExit(f"error: --pick must be 0..{len(results) - 1}")
    plant = build_plant(client.detail(str(results[idx]["pid"])), plant_id)
    target = plants_dir / f"{plant['id']}.json"
    if target.exists() and not force:
        raise SystemExit(f"error: {rel(target)} exists (use --force to overwrite)")
    target.write_text(canonical_text(plant, key_order(load_schema())))
    out(f"wrote {rel(target)}: bands {plant['tooWetAbove']}/{plant['happyAbove']}/{plant['thirstyAbove']} "
        f"from OpenPlantbook {plant['sourceMinMoist']}-{plant['sourceMaxMoist']} %")
    issues = [i for i in lint(plants_dir=plants_dir)[0] if i.path.endswith(target.name)]
    for i in issues:
        out(str(i))
    if errors_only(issues):
        out("fix the errors above by hand (band gaps too narrow are common), then run generate")
    return target


def cmd_import(args) -> int:
    import_plant(OpbClient(), args.query, args.pick, args.id, args.force)
    return 0


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = ap.add_subparsers(dest="cmd", required=True)
    p = sub.add_parser("lint"); p.add_argument("--fix", action="store_true"); p.set_defaults(fn=cmd_lint)
    sub.add_parser("generate").set_defaults(fn=cmd_generate)
    sub.add_parser("check").set_defaults(fn=cmd_check)
    p = sub.add_parser("list"); p.add_argument("--category"); p.set_defaults(fn=cmd_list)
    p = sub.add_parser("import-openplantbook")
    p.add_argument("query"); p.add_argument("--pick", type=int); p.add_argument("--id")
    p.add_argument("--force", action="store_true"); p.set_defaults(fn=cmd_import)
    args = ap.parse_args(argv)
    return args.fn(args)


if __name__ == "__main__":
    sys.exit(main())
