#!/usr/bin/env python3
"""Refresh the copy of Price & Source's public GLP-1 price data and the README tables.

Downloads prices.json, companies.json and openapi.json from priceandsource.com, writes a flat
CSV of each provider's lowest month-to-month price per drug, and rewrites the tables in
README.md between the DATA markers. Writes nothing when only the build date changed, so the
repository gets a commit only when a price or fact changed.
"""
from __future__ import annotations

import csv
import datetime as dt
import io
import json
import re
import sys
import urllib.request
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
DATA = ROOT / "data"
BASE = "https://priceandsource.com/api/public/"
FILES = ["prices.json", "companies.json", "openapi.json"]
UA = "glp1-telehealth-prices-sync (+https://github.com/aaron-krav-main/glp1-telehealth-prices)"

DRUGS = {
    "tirzepatide-compounded-injection": ("Compounded tirzepatide (injection)", True),
    "tirzepatide-compounded-oral": ("Compounded tirzepatide (oral)", True),
    "semaglutide-compounded-injection": ("Compounded semaglutide (injection)", True),
    "semaglutide-compounded-oral": ("Compounded semaglutide (oral)", True),
    "zepbound": ("Zepbound", False),
    "mounjaro": ("Mounjaro", False),
    "wegovy": ("Wegovy (injection)", False),
    "wegovy-pill": ("Wegovy pill", False),
    "ozempic": ("Ozempic", False),
    "foundayo": ("Foundayo", False),
}
ORDER = list(DRUGS)
MONTH_TO_MONTH = {"monthly", "1-month"}
KNOWN_PLANS = MONTH_TO_MONTH | {"3-month", "6-month", "12-month", "yearly membership", "plan", ""}
FRESH_DAYS = 21  # the site never uses an older price as a cheapest answer


def fetch(name: str) -> bytes:
    req = urllib.request.Request(BASE + name, headers={"User-Agent": UA})
    with urllib.request.urlopen(req, timeout=60) as r:
        if r.status != 200:
            sys.exit(f"{name}: HTTP {r.status}")
        return r.read()


def glp1_only(raw: bytes) -> bytes:
    """prices.json without the site's other topics: its "providers" list holds GLP-1 providers only,
    its "prices" hold every topic. Same formatting as the site's file."""
    doc = json.loads(raw)
    ids = {p["id"] for p in doc["providers"]}
    every = doc["prices"]
    doc["prices"] = {k: v for k, v in every.items() if v["provider"] in ids}
    if not doc["prices"]:
        sys.exit("no price belongs to a listed provider: refusing to overwrite")
    gone = {v["kind"] for v in every.values()} - {v["kind"] for v in doc["prices"].values()}
    doc["notes"] = [n for n in doc["notes"] if not any(n.startswith(f'"{k}"') for k in gone)]
    return (json.dumps(doc, ensure_ascii=False, indent=2) + "\n").encode()


def comparable(raw: bytes | None, name: str):
    """The file without its build date, so a nightly rebuild alone is not a change."""
    if raw is None:
        return None
    doc = json.loads(raw)
    if isinstance(doc, dict):
        doc.pop("generated_on", None)
    return doc


def compounded_flag(r: dict, known: bool | None) -> str:
    flag = r.get("compounded")
    if flag is None:
        flag = known
    return "unknown" if flag is None else ("yes" if flag else "no")


def drug(product: str) -> tuple[str, bool | None]:
    if product not in DRUGS:
        print(f"warning: unknown product id {product}", file=sys.stderr)
    return DRUGS.get(product, (product, None))


def rows(prices: dict) -> list[dict]:
    out = []
    for p in prices["providers"]:
        for r in p.get("real_monthly") or []:
            name, compounded = drug(r["product"])
            out.append({
                "provider": p["name"],
                "drug": name,
                "compounded_not_fda_approved": compounded_flag(r, compounded),
                "usd_per_month": r["usd"],
                "note": r.get("note") or "",
                "dose": (r.get("dose") or "").replace("\u2013", " to ").replace("\u2014", " to "),
                "plan": r.get("plan") or "",
                "checked_at": r["checked_at"],
                "review_url": p.get("review_url") or "",
                "product_id": r["product"],
            })
    unknown = sorted({x["plan"] for x in out if x["plan"] not in KNOWN_PLANS})
    if unknown:
        sys.exit(f"unknown plan text {unknown}: add it to MONTH_TO_MONTH or KNOWN_PLANS before publishing")
    out.sort(key=lambda x: (ORDER.index(x["product_id"]) if x["product_id"] in ORDER else 99,
                            x["usd_per_month"] is None, x["usd_per_month"] or 0, x["provider"]))
    return out


GAP_NOTES = {
    "month-to-month price not published": "Not published by {name}",
    "shown only after the medical intake": "Shown by {name} only after the medical intake",
}


def gap_label(r: dict) -> str:
    """The site's wording for a missing price, only for a note the site writes word for word."""
    note = (r.get("note") or "").strip()
    known = GAP_NOTES.get(note.lower())
    if known:
        return esc(known.format(name=r["provider"]))
    return "No price recorded" + (f" ({esc(note)})" if note else "")


def esc(s) -> str:
    return str(s).replace("|", "\\|").replace("\n", " ").replace("\r", " ")


def money(v) -> str:
    if v is None:
        return ""
    return f"${v:,.0f}" if float(v).is_integer() else f"${v:,.2f}"


def tables(prices: dict, flat: list[dict]) -> str:
    lines = [
        f"Data as of {prices['latest_check']} (latest check in the files). "
        "Each price is what the provider charges per month for that drug at the highest dose on the shortest "
        "plan it publishes, membership or monthly fees included; first-month offers are not counted. "
        "Compounded drugs are not FDA-approved. Some prices hold only under a condition (for example a refill "
        "bought within a set window); the review page linked from each row says which.",
        "",
        "### Lowest month-to-month price per drug",
        "",
        f"Month-to-month plans only, from prices checked in the last {FRESH_DAYS} days, as on the site's cheapest pages.",
        "",
        "| Drug | Lowest | Provider | Checked | Providers with a price |",
        "|---|---|---|---|---|",
    ]
    by_drug: dict[str, list[dict]] = {}
    built = dt.date.fromisoformat(prices["generated_on"])
    for r in flat:
        if r["usd_per_month"] is None or r["plan"] not in MONTH_TO_MONTH or (built - dt.date.fromisoformat(r["checked_at"])).days > FRESH_DAYS:
            continue
        by_drug.setdefault(r["product_id"], []).append(r)
    for pid in sorted(by_drug, key=lambda k: ORDER.index(k) if k in ORDER else 99):
        best = min(by_drug[pid], key=lambda r: (r["usd_per_month"], r["provider"]))
        label = best["drug"] + (" (compounded, not FDA-approved)" if best["compounded_not_fda_approved"] == "yes"
                                and "Compounded" not in best["drug"] else "")
        lines.append(f"| {esc(label)} | {money(best['usd_per_month'])} | [{esc(best['provider'])}](<{best['review_url']}>) "
                     f"| {best['checked_at']} | {len(by_drug[pid])} |")
    lines += [
        "",
        "### Every provider, every drug",
        "",
        "Price per month on the plan shown; a longer plan is usually billed up front.",
        "",
        "| Provider | Drug | Per month | Dose | Plan | Checked |",
        "|---|---|---|---|---|---|",
    ]
    for r in flat:
        price = money(r["usd_per_month"]) or gap_label(r)
        lines.append(f"| [{esc(r['provider'])}](<{r['review_url']}>) | {esc(r['drug'])} | {price} "
                     f"| {esc(r['dose'])} | {esc(r['plan'])} | {r['checked_at']} |")
    return "\n".join(lines)


def main() -> None:
    DATA.mkdir(exist_ok=True)
    fresh = {n: fetch(n) for n in FILES}
    prices = json.loads(fresh["prices.json"])
    if not prices.get("providers"):
        sys.exit("prices.json has no providers: refusing to overwrite")
    fresh["prices.json"] = glp1_only(fresh["prices.json"])
    prices = json.loads(fresh["prices.json"])
    changed = [n for n in FILES
               if comparable(fresh[n], n) != comparable((DATA / n).read_bytes() if (DATA / n).exists() else None, n)]
    for n, key in (("companies.json", "companies"), ("openapi.json", "openapi")):
        if key not in json.loads(fresh[n]):
            sys.exit(f"{n} has no '{key}': refusing to overwrite")
    old = DATA / "prices.json"
    if old.exists():
        before = len(json.loads(old.read_bytes()).get("providers", []))
        before_rows = len(rows(json.loads(old.read_bytes())))
        if len(prices["providers"]) < 0.8 * before:
            sys.exit(f"providers fell from {before} to {len(prices['providers'])}: refusing to overwrite")
    flat = rows(prices)
    if old.exists() and len(flat) < 0.8 * before_rows:
        sys.exit(f"price rows fell from {before_rows} to {len(flat)}: refusing to overwrite")
    if not flat:
        sys.exit("no price rows: refusing to overwrite")
    readme = ROOT / "README.md"
    text = readme.read_text()
    new = re.sub(r"(<!-- DATA:START -->).*?(<!-- DATA:END -->)",
                 lambda m: m.group(1) + "\n" + tables(prices, flat) + "\n" + m.group(2), text, flags=re.S)
    if not changed and new == text and (DATA / "monthly-prices.csv").exists():
        print("no change in the data")
        return
    for n in FILES:
        (DATA / n).write_bytes(fresh[n])
    buf = io.StringIO()
    w = csv.DictWriter(buf, fieldnames=list(flat[0].keys()), lineterminator="\n")
    w.writeheader()
    w.writerows(flat)
    (DATA / "monthly-prices.csv").write_text(buf.getvalue())
    readme.write_text(new)
    print("updated:", ", ".join(changed) or "first build")


if __name__ == "__main__":
    main()
