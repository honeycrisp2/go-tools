"""Refresh gamedata.js (Pokémon, movesets and raid move stats used by Boss Lookup)
and passes.js (GO Pass rewards rank by rank, used by Store Value).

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
PASSES_OUT = ROOT / "passes.js"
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


# Game master item ids → item ids in store-items.js. Anything else is kept with a readable name.
PASS_ITEMS = {
    "ITEM_POKE_BALL": "pokeball", "ITEM_GREAT_BALL": "greatball", "ITEM_ULTRA_BALL": "ultraball",
    "ITEM_POTION": "potion", "ITEM_SUPER_POTION": "superpot", "ITEM_HYPER_POTION": "hyperpot",
    "ITEM_MAX_POTION": "maxpot", "ITEM_REVIVE": "revive", "ITEM_MAX_REVIVE": "maxrevive",
    "ITEM_RAZZ_BERRY": "razz", "ITEM_NANAB_BERRY": "nanab", "ITEM_PINAP_BERRY": "pinap",
    "ITEM_GOLDEN_RAZZ_BERRY": "goldrazz", "ITEM_GOLDEN_PINAP_BERRY": "silvpinap",
    "ITEM_INCENSE_ORDINARY": "incense", "ITEM_TROY_DISK": "lure", "ITEM_TROY_DISK_GLACIAL": "speclure",
    "ITEM_TROY_DISK_MOSSY": "speclure", "ITEM_TROY_DISK_MAGNETIC": "speclure", "ITEM_TROY_DISK_RAINY": "speclure",
    "ITEM_TROY_DISK_SPARKLY": "goldlure", "ITEM_LUCKY_EGG": "luckyegg", "ITEM_STAR_PIECE": "starpiece",
    "ITEM_INCUBATOR_BASIC": "incubator", "ITEM_INCUBATOR_SUPER": "superinc",
    "ITEM_REMOTE_RAID_TICKET": "remote", "ITEM_PAID_RAID_TICKET": "premium",
    "ITEM_RARE_CANDY": "rarecandy", "ITEM_XL_RARE_CANDY": "xlcandy",
    "ITEM_MOVE_REROLL_FAST_ATTACK": "fasttm", "ITEM_MOVE_REROLL_SPECIAL_ATTACK": "chargedtm",
    "ITEM_MOVE_REROLL_ELITE_FAST_ATTACK": "elitefast", "ITEM_MOVE_REROLL_ELITE_SPECIAL_ATTACK": "elitech",
    "ITEM_POFFIN": "poffin", "ITEM_MP": "maxparticles", "ITEM_LEADER_MAP_FRAGMENT": "component",
    "ITEM_LUCKY_FRIEND_APPLICATOR": "trinket", "ITEM_LEADER_MAP": "radar",
}


def nice(s):
    """GROWLITHE_HISUIAN → Growlithe Hisuian"""
    return " ".join(w.capitalize() for w in s.split("_"))


def pass_reward(r):
    """One game master reward → [item id, amount] or [item id, amount, label]."""
    t = r["type"]
    if t == "ITEM":
        it = r["item"]
        iid = it["item"]
        return [PASS_ITEMS[iid], it.get("amount", 1)] if iid in PASS_ITEMS else ["other", it.get("amount", 1), nice(iid.removeprefix("ITEM_"))]
    if t == "STARDUST":
        return ["stardust", r["stardust"]]
    if t == "EXPERIENCE":
        return ["xp", r["exp"]]
    if t == "CANDY":
        return ["candy", r["candy"].get("amount", 1), nice(r["candy"]["pokemonId"])]
    if t == "XL_CANDY":
        return ["speciesxl", r["xlCandy"].get("amount", 1), nice(r["xlCandy"]["pokemonId"])]
    if t == "POKEMON_ENCOUNTER":
        return ["encounter", 1, nice(r["pokemonEncounter"]["pokemonId"])]
    if t == "AVATAR_CLOTHING":
        return ["other", 1, "Avatar item"]
    return None   # PLAYER_ATTRIBUTE = milestone bonuses (more gifts etc.), no item


def pass_name(prefix):
    """EVENT_PASS_AUGUST2026_SEASON → August 2026; EVENT_PASS_WCS2026_EVENT → WCS 2026 Event"""
    words = [w for w in re.findall(r"[A-Z]+|\d+", prefix.removeprefix("EVENT_PASS_")) if w != "SEASON"]
    # Short words are initials (WCS, GO); longer ones are ordinary words.
    return " ".join(w if w.isdigit() or len(w) <= 3 else w.capitalize() for w in words)


def build_passes(gm):
    """Every GO Pass in the game master, rank by rank, for the Store Value page."""
    tiers = {}
    passes = []
    for x in gm:
        d = x.get("data", {})
        if "eventPassTierSettings" in d:
            tiers[x["templateId"]] = d["eventPassTierSettings"]
        elif "eventPassSettings" in d:
            passes.append(d["eventPassSettings"])
    out = []
    for s in passes:
        prefix, top = s["prefix"], s.get("maxTierLevel", 0)
        free, deluxe, points = [], [], []
        for rank in range(1, top + 1):
            f = tiers.get(f"{prefix}_{rank}_FREE", {})
            p = tiers.get(f"{prefix}_{rank}_PREMIUM", {})
            free.append([y for y in map(pass_reward, f.get("rewards", [])) if y])
            deluxe.append([y for y in map(pass_reward, p.get("rewards", [])) if y])
            points.append(f.get("minPointsRequired", 0))
        if not any(free) and not any(deluxe):
            continue
        bonus = s.get("additionalBonusTiersLevel") or top + 1   # bonus ranks (mostly Stardust) start here
        out.append({"id": prefix, "name": pass_name(prefix), "ends": s.get("expirationTime", "")[:10],
                    "base": bonus - 1, "max": top, "points": points, "free": free, "deluxe": deluxe})
    out.sort(key=lambda p: p["ends"], reverse=True)
    js = ("// Generated by tools/update_data.py from the PokeMiners game master. Do not edit by hand.\n"
          "// Each pass: rewards per rank (index 0 = rank 1) on the free and Deluxe tracks,\n"
          "// as [item id from store-items.js, amount, optional label]. base = ranks before the bonus ranks.\n"
          "const PASSES = [\n" +
          ",\n".join(json.dumps(p, ensure_ascii=False, separators=(",", ":")) for p in out) + "\n];\n")
    return js, len(out)


def write_if_changed(path, js):
    old = path.read_text(encoding="utf-8") if path.exists() else ""
    strip = lambda s: "\n".join(l for l in s.splitlines() if not l.startswith("//"))
    if strip(old) == strip(js):
        print(f"No changes: {path.name} is already up to date.")
        return False
    path.write_text(js, encoding="utf-8")
    print("Updated", path.name)
    return True


def main():
    pv, gm = fetch_json(PVPOKE_URL), fetch_json(GM_URL)
    js, n_mons, n_moves, skipped = build(pv, gm)
    print(f"{n_mons} Pokemon, {n_moves} moves.")
    if skipped:
        print("Moves left out (no raid data):", ", ".join(sorted(skipped)))
    passes_js, n_passes = build_passes(gm)
    print(f"{n_passes} GO Passes with rewards.")
    changed = write_if_changed(OUT, js)
    changed = write_if_changed(PASSES_OUT, passes_js) or changed
    if not changed:
        return
    bump_cache_version()
    print("Now commit and push to publish.")


if __name__ == "__main__":
    main()
