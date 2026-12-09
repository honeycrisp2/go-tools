"""Refresh store-catalog.json: the Pokémon GO Web Store's standard products (signed out), for Store Value.

Run from anywhere:   python tools/update_store.py

The store page carries its whole catalog as data (<script id="__NEXT_DATA__">), with each product's price
and exact contents by the game's item ids. This saves every product in the same shape the Store Value
bookmarklet sends, so the page reads both the same way. Signed-in deals (Recommended For You, Daily Bundles)
aren't in it: users still import those with the bookmarklet.

The store picks the country and currency from the visitor's IP, so this file is for wherever it runs
(the GitHub Action runs in the US). "updated" changes only when the products do.
A GitHub Action (.github/workflows/update-store.yml) runs this daily and commits any change.
"""
import json, re, sys, urllib.request
from datetime import datetime, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
OUT = ROOT / "store-catalog.json"
STORE_URL = "https://store.pokemongo.com/"
SKIP_CATEGORIES = {"DEFAULT"}   # promo rewards listed at a placeholder price, not for sale


def fetch_catalog():
    print("Downloading", STORE_URL)
    req = urllib.request.Request(STORE_URL, headers={"User-Agent": "Mozilla/5.0 (go-tools store update)", "Accept-Language": "en-US"})
    with urllib.request.urlopen(req, timeout=120) as r:
        html = r.read().decode("utf-8")
    m = re.search(r'<script id="__NEXT_DATA__"[^>]*>(.*?)</script>', html, re.S)
    if not m:
        sys.exit("No __NEXT_DATA__ on the store page: its layout changed")
    props = json.loads(m.group(1))["props"]["pageProps"]
    return props.get("userCountryByIp"), props["catalog"]["webstoreCategories"]


def product(cat, s):
    price = (s.get("price") or [{}])[0]
    meta = price.get("priceMetaData") or {}
    coins = next((c["quantity"] for c in s.get("bundledCurrency") or [] if c.get("currency") == "POKECOIN"), 0)
    return {
        "sku": s["skuId"], "name": s.get("localizedName") or s["skuId"], "cat": cat,
        "price": int(price.get("priceE6") or 0) / 1e6, "currency": price.get("currency"),
        "orig": int(meta.get("originalPriceE6") or price.get("priceE6") or 0) / 1e6, "coins": coins,
        "items": [[b["itemId"], b["quantity"], b.get("localizedName") or ""] for b in s.get("bundledItem") or []],
    }


def main():
    country, cats = fetch_catalog()
    skus, seen = [], set()
    for c in cats:
        if c.get("category") in SKIP_CATEGORIES:
            continue
        for s in c.get("items") or []:
            if s["skuId"] not in seen:
                seen.add(s["skuId"])
                skus.append(product(c.get("category"), s))
    if not skus:
        sys.exit("The store's catalog had no products: not overwriting " + OUT.name)
    currencies = {s["currency"] for s in skus if s["currency"]}
    if len(currencies) != 1:
        sys.exit(f"Expected one currency, got {sorted(currencies)}")

    old = json.loads(OUT.read_text(encoding="utf-8")) if OUT.exists() else {}
    if old.get("skus") == skus and old.get("country") == country:
        print("No change:", len(skus), "products")
        return
    out = {"updated": datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"), "country": country,
           "currency": currencies.pop(), "skus": skus}
    one = lambda v: json.dumps(v, ensure_ascii=False, separators=(",", ":"))
    head = ",\n".join(f" {one(k)}: {one(v)}" for k, v in out.items() if k != "skus")
    body = ",\n".join("  " + one(s) for s in skus)   # one product per line, so daily diffs are readable
    OUT.write_text("{\n" + head + ',\n "skus": [\n' + body + "\n ]\n}\n", encoding="utf-8", newline="\n")
    print("Wrote", OUT.name, "with", len(skus), "products")


if __name__ == "__main__":
    main()
