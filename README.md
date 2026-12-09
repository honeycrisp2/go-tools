# go-tools

Mobile-friendly Pokémon GO tools, hosted with GitHub Pages at
https://honeycrisp2.github.io/go-tools/

| Page | What it does |
| --- | --- |
| `boss.html` | Search a raid boss: weaknesses, resistances and best attackers |
| `type-chart.html` | Full type chart with pinned headers, Fit mode for landscape / pop-up windows |
| `dual-type.html` | Combined weaknesses for one or two types |
| `store-value.html` | What each Web Store bundle is worth in your currency, from your coin pack prices; ignore items you don't want |
| `search.html` | Build, save and copy Pokémon storage search strings, plus PvP clean-up searches |

Everything is plain HTML/CSS/JS with no build step. Shared pieces: `styles.css`,
`types.js` (type chart + helpers), `editor.js` (pop-up for fixing one of your Pokémon), `pvp.js` (PvP clean-up ranges), `store-items.js` (item coin prices for Store Value, edited by hand), `store-catalog.json` (Web Store products, generated daily), `passes.js` (GO Pass rewards, generated), `gamedata.js` (generated), `sw.js` (offline cache),
`manifest.webmanifest` (install as an app).

## Updating the Pokémon / move data

When new Pokémon, forms or moves arrive in GO, refresh the data Boss Lookup uses:

```bash
python tools/update_data.py
```

It downloads the latest data, rebuilds `gamedata.js` and `passes.js` (GO Pass rewards rank by rank,
for Store Value), and bumps the cache version in
`sw.js` so installed copies of the app pick up the change. Then commit and push.
A GitHub Action (`.github/workflows/update-data.yml`) also runs it every Monday and commits any change;
start it by hand from the Actions tab when a new GO Pass is out.
It needs only Python 3, no extra packages.

The game master only has some GO Passes, often not the current month's. For those, Store Value asks
users to paste the pass's rank list (e.g. from Serebii) and keeps it in their browser.

## Store catalog

`store-catalog.json` holds the Web Store's standard products (signed out, US prices) so Store Value shows
them without importing. A GitHub Action (`.github/workflows/update-store.yml`) refreshes it daily and commits
any change; to run it by hand:

```bash
python tools/update_store.py
```

Personal deals (Recommended For You, Daily Bundles) still come from each user's bookmarklet import, which
reads the same catalog data from their signed-in store page. In-game shop prices in `store-items.js` are
checked by hand against the shop.

Data sources: [PvPoke](https://github.com/pvpoke/pvpoke) (Pokémon, GO stats, movesets)
and [PokeMiners game master](https://github.com/PokeMiners/game_masters) (raid move stats).

## Other notes

- **Adding or renaming a page:** add it to the `FILES` list in `sw.js` and bump `VERSION`
  there, so it works offline.
- **Changing the icon:** edit `tools/make_icons.py`, then run `python tools/make_icons.py icons`.
