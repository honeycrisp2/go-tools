"""Refresh gamedata.js (Pokémon, movesets and raid move stats used by Boss Lookup).

Run from anywhere:   python tools/update_data.py

It downloads the latest data, rebuilds gamedata.js, and if anything changed bumps the
cache version in sw.js so installed copies of the app pick up the new data.
Then commit and push as usual.

Sources:
  Pokémon list, GO base stats, movesets: PvPoke gamemaster (github.com/pvpoke/pvpoke)
  Raid (PvE) move power / duration / energy: PokeMiners game master (github.com/PokeMiners/game_masters)
"""
import json, re, urllib.request
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
OUT = ROOT / "gamedata.js"
SW = ROOT / "sw.js"
PVPOKE_URL = "https://raw.githubusercontent.com/pvpoke/pvpoke/master/src/data/gamemaster.json"
GM_URL = "https://raw.githubusercontent.com/PokeMiners/game_masters/master/latest/latest.json"

TYPES = ["normal","fire","water","electric","grass","ice","fighting","poison","ground",
         "flying","psychic","bug","rock","ghost","dragon","dark","steel","fairy"]
# PvPoke move ids whose game master name differs
ALIAS = {"PYRO_BALL": "PYROBALL", "TECHNO_BLAST_DOUSE": "TECHNO_BLAST_WATER"}


def fetch_json(url):
    print("Downloading", url)
    req = urllib.request.Request(url, headers={"User-Agent": "go-tools-data-update"})
    with urllib.request.urlopen(req, timeout=120) as r:
        return json.load(r)


def max_battle_forms(gm):
    """Which species/forms can Dynamax (8) or Gigantamax (16), from the game master.

    Max battles are "bread" internally: pokemonExtendedSettings.breadOverrides lists
    BREAD_MODE for Dynamax and BREAD_DOUGH_MODE(_2) for Gigantamax.
    Returns {(dex, SPECIES, FORM_SUFFIX): flags}, with "" for the regular form.
    """
    out = {}
    for x in gm:
        s = x.get("data", {}).get("pokemonExtendedSettings")
        m = re.match(r"EXTENDED_V(\d+)_POKEMON_", x["templateId"])
        if not s or not m or "breadOverrides" not in s:
            continue
        modes = {o.get("breadMode") or "" for o in s["breadOverrides"]}
        f = (8 if "BREAD_MODE" in modes else 0) | (16 if any(md.startswith("BREAD_DOUGH_MODE") for md in modes) else 0)
        if not f:
            continue
        key = (int(m.group(1)), s["uniqueId"], form_suffix(s["uniqueId"], s.get("form")))
        out[key] = out.get(key, 0) | f
    return out


def form_suffix(species, form):
    form = (form or "").removeprefix(species + "_")
    return "" if form == "NORMAL" else form


def form_matches(p, species, form):
    # PvPoke "meowth_alolan" -> suffix "ALOLAN"; game master form "ALOLA", so match on prefix.
    sid = p["speciesId"].upper()
    if not sid.startswith(species):
        return False
    suffix = sid.removeprefix(species).strip("_")
    return form == suffix or bool(suffix and form and (form.startswith(suffix) or suffix.startswith(form)))


def max_flags(p, max_forms):
    flags = 0
    for (dex, species, form), f in max_forms.items():
        if dex == p["dex"] and form_matches(p, species, form):
            flags |= f
    return flags


def max_move_name(vfx):
    # "max_flare" -> "Max Flare", "gmax_stun_shock" -> "G-Max Stun Shock"
    words = vfx.split("_")
    name = " ".join(w.capitalize() for w in words[1:])
    return ("G-Max" if words[0] == "gmax" else "Max") + " " + MAX_NAME_FIX.get(name, name)


# Effect names the game master runs together, spelled as the game shows them
MAX_NAME_FIX = {"Vinelash": "Vine Lash", "Goldrush": "Gold Rush", "Chistrike": "Chi Strike", "Drumsolo": "Drum Solo",
                "Rapidflow": "Rapid Flow", "Oneblow": "One Blow", "Foamburst": "Foam Burst", "Voltcrash": "Volt Crash",
                "Stonesurge": "Stonesurge", "Windrage": "Wind Rage", "Steelsurge": "Steelsurge"}


def max_moves(gm):
    """Max Move names by type (the type of the fast move picks it), and G-Max moves by species/form."""
    by_id = {x["templateId"]: x["data"]["moveSettings"] for x in gm
             if x["templateId"].startswith("VN_BM_") and "moveSettings" in x.get("data", {})}
    data = {x["templateId"]: x["data"] for x in gm}
    move = lambda mid: [max_move_name(by_id[mid]["vfxName"]), TYPES.index(by_id[mid]["pokemonType"].removeprefix("POKEMON_TYPE_").lower())]
    names = [""] * len(TYPES)
    for mp in data["BREAD_MOVE_MAPPING_SETTINGS"]["breadMoveMappings"]["mappings"]:
        names[TYPES.index(mp["type"].removeprefix("POKEMON_TYPE_").lower())] = move(mp["move"])[0]
    gmax = [(mp["pokemonId"], form_suffix(mp["pokemonId"], mp.get("form")), move(mp["move"]))
            for mp in data["SOURDOUGH_MOVE_MAPPING_SETTINGS"]["sourdoughMoveMappingSettings"]["mappings"]]
    return names, gmax


def build(pv, gm):
    # PvE move stats keyed by the name in the template id, e.g. V0013_MOVE_WRAP -> WRAP
    pve = {}
    for x in gm:
        s = x.get("data", {}).get("moveSettings")
        if not s:
            continue
        name = re.sub(r"^V\d+_MOVE_", "", x["templateId"])
        rec = (s.get("power", 0), s["durationMs"], s.get("energyDelta", 0))
        pve[name] = rec
        pve.setdefault(name.removesuffix("_FAST"), rec)

    pvmoves = {m["moveId"]: m for m in pv["moves"]}
    move_ids, moves_out, skipped = {}, [], set()

    def move_index(mid):
        if mid in move_ids:
            return move_ids[mid]
        m = pvmoves.get(mid)
        key = "HIDDEN_POWER_FAST" if mid.startswith("HIDDEN_POWER_") else ALIAS.get(mid, mid)
        rec = pve.get(key)
        if not m or not rec or m["type"] not in TYPES:
            skipped.add(mid)               # PvP-only variant, or no raid data yet
            return None
        power, dur, energy = rec
        move_ids[mid] = len(moves_out)
        moves_out.append([m["name"], TYPES.index(m["type"]), power, dur, energy])
        return move_ids[mid]

    def idxs(lst):
        return [i for i in (move_index(mid) for mid in lst) if i is not None]

    max_forms = max_battle_forms(gm)
    max_names, gmax_moves = max_moves(gm)
    gmax_out = {}

    mons = []
    for p in pv["pokemon"]:
        tags = p.get("tags", [])
        if "teambuilderexclude" in tags or "duplicate" in p["speciesId"]:
            continue
        flags = (1 if "shadow" in tags else 0) | (2 if "mega" in tags else 0) | (4 if p.get("released") else 0)
        if not flags & 3:
            flags |= max_flags(p, max_forms)
        if flags & 16:
            # the form's own G-Max move, else any of the species' (Butterfree's mapping has no form,
            # plain "Toxtricity" in PvPoke has no form while the game master lists Amped / Low Key)
            hits = [mv for sp, fm, mv in gmax_moves if form_matches(p, sp, fm)] or \
                   [mv for sp, fm, mv in gmax_moves if p["speciesId"].upper().startswith(sp)]
            if hits:
                gmax_out[p["speciesName"]] = hits[0]
        s = p["baseStats"]
        mons.append([p["speciesName"], p["dex"], [TYPES.index(t) for t in p["types"] if t in TYPES],
                     s["atk"], s["def"], s["hp"],
                     idxs(p.get("fastMoves", [])), idxs(p.get("chargedMoves", [])), idxs(p.get("eliteMoves", [])),
                     flags])

    # Evolutions between regular (non-Shadow, non-Mega) entries, by name. PvPoke lists them
    # under "evolutions" and also via "parent" (Alolan Raichu is only linked from its side).
    names = {p["speciesId"]: m[0] for p, m in zip(
        (p for p in pv["pokemon"] if "teambuilderexclude" not in p.get("tags", []) and "duplicate" not in p["speciesId"]),
        mons) if not m[9] & 3}
    evos = {}
    for p in pv["pokemon"]:
        fam = p.get("family") or {}
        links = [(p["speciesId"], e) for e in fam.get("evolutions", [])]
        if fam.get("parent"):
            links.append((fam["parent"], p["speciesId"]))
        for a, b in links:
            if a in names and b in names and names[b] not in evos.setdefault(names[a], []):
                evos[names[a]].append(names[b])

    cpm = next(x["data"]["playerLevel"]["cpMultiplier"] for x in gm if "playerLevel" in x.get("data", {}))[:55]
    up = next(x["data"]["pokemonUpgrades"] for x in gm if x["templateId"] == "POKEMON_UPGRADE_SETTINGS")
    upgrade = {k: up[k] for k in ("stardustCost", "candyCost", "xlCandyCost", "shadowStardustMultiplier",
                                  "shadowCandyMultiplier", "purifiedStardustMultiplier", "purifiedCandyMultiplier",
                                  "xlCandyMinPokemonLevel", "maxNormalUpgradeLevel")}

    js = ("// Generated by tools/update_data.py. Do not edit by hand.\n"
          "// Pokémon/movesets: PvPoke gamemaster (github.com/pvpoke/pvpoke).\n"
          "// Raid move stats: PokeMiners game master (github.com/PokeMiners/game_masters).\n"
          "// MOVES: [name, typeIndex, power, durationMs, energy]   (energy < 0 = charged move cost)\n"
          "// MONS:  [name, dex, [types], atk, def, hp, [fast], [charged], [elite], flags 1=shadow 2=mega 4=released 8=dynamax 16=gigantamax]\n"
          "// CPM: combat power multiplier for whole levels 1, 2, 3... (half levels are derived)\n"
          "const CPM = " + json.dumps(cpm) + ";\n"
          "// UPGRADE: power-up costs per level (each level = 2 power-ups); index 0 = level 1\n"
          "const UPGRADE = " + json.dumps(upgrade, separators=(",", ":")) + ";\n"
          "// MAX_MOVES: Max Move name for each type (a Pokémon's fast move type picks its Max Move)\n"
          "const MAX_MOVES = " + json.dumps(max_names) + ";\n"
          "// GMAX_MOVES: Pokémon name -> [G-Max move name, typeIndex]\n"
          "const GMAX_MOVES = " + json.dumps(gmax_out, ensure_ascii=False, separators=(",", ":")) + ";\n"
          "// EVOS: Pokémon name -> names it evolves into (regular forms only)\n"
          "const EVOS = " + json.dumps(evos, ensure_ascii=False, separators=(",", ":")) + ";\n"
          "const MOVES = " + json.dumps(moves_out, ensure_ascii=False, separators=(",", ":")) + ";\n"
          "const MONS = " + json.dumps(mons, ensure_ascii=False, separators=(",", ":")).replace('],["', '],\n["') + ";\n")
    return js, len(mons), len(moves_out), skipped


def bump_cache_version():
    text = SW.read_text(encoding="utf-8")
    m = re.search(r'const VERSION = "v(\d+)";', text)
    if not m:
        print("Could not find VERSION in sw.js; bump it by hand.")
        return
    new = int(m.group(1)) + 1
    SW.write_text(text.replace(m.group(0), f'const VERSION = "v{new}";'), encoding="utf-8")
    print(f"sw.js cache version -> v{new}")


def main():
    pv, gm = fetch_json(PVPOKE_URL), fetch_json(GM_URL)
    js, n_mons, n_moves, skipped = build(pv, gm)
    old = OUT.read_text(encoding="utf-8") if OUT.exists() else ""
    strip = lambda s: "\n".join(l for l in s.splitlines() if not l.startswith("//"))
    print(f"{n_mons} Pokemon, {n_moves} moves.")
    if skipped:
        print("Moves left out (no raid data):", ", ".join(sorted(skipped)))
    if strip(old) == strip(js):
        print("No changes: gamedata.js is already up to date.")
        return
    OUT.write_text(js, encoding="utf-8")
    print("Updated", OUT.name)
    bump_cache_version()
    print("Now commit and push to publish.")


if __name__ == "__main__":
    main()
