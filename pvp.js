// PvP clean-up: which IVs are worth keeping for each species, as GO search strings.
// Needs gamedata.js (and battle.js for cpmAt) loaded first.
//
// For each species and league, rank all 4096 IV spreads by stat product (attack × defense × HP at
// the highest level that fits under the CP cap, up to level 50). The "keepers" are the top N.
// GO only searches IVs in appraisal buckets (0 | 1-5 | 6-10 | 11-14 | 15), so each species gets the
// smallest range of buckets that holds every keeper of itself and everything it evolves into.
// Anything outside that range can't be a keeper, so it's safe to transfer.

const LEAGUES = [
  { id: "little", name: "Little", cap: 500 },
  { id: "great", name: "Great", cap: 1500 },
  { id: "ultra", name: "Ultra", cap: 2500 },
];
const TOP_N = [10, 25, 50, 100, 250, 500];
const PVP_MAX_LEVEL = 50;
const bucket = iv => (iv === 0 ? 0 : iv <= 5 ? 1 : iv <= 10 ? 2 : iv <= 14 ? 3 : 4);

const PVP_LEVELS = [];
for (let lv = 1; lv <= PVP_MAX_LEVEL; lv += 0.5) PVP_LEVELS.push(cpmAt(lv));

// For one species in one league: for each TOP_N threshold, the bucket box [aLo,aHi,dLo,dHi,hLo,hHi]
// holding every top-N spread, or null if it can't get under the cap at all.
function keeperBoxes(m, cap) {
  const [, , , A, D, S] = m;
  const sp = new Float64Array(4096);
  let any = false;
  for (let a = 0; a < 16; a++) for (let d = 0; d < 16; d++) for (let s = 0; s < 16; s++) {
    const at = A + a, df = D + d, st = S + s, k = at * Math.sqrt(df * st) / 10;
    // highest level with CP <= cap (binary search; CP grows with level)
    let lo = -1, hi = PVP_LEVELS.length - 1;
    while (lo < hi) {
      const mid = (lo + hi + 1) >> 1, c = PVP_LEVELS[mid];
      if (Math.max(10, Math.floor(k * c * c)) <= cap) lo = mid; else hi = mid - 1;
    }
    const i = a * 256 + d * 16 + s;
    if (lo < 0) { sp[i] = -1; continue; }
    const c = PVP_LEVELS[lo];
    sp[i] = at * c * df * c * Math.floor(st * c);
    any = true;
  }
  if (!any) return null;
  // Only the best TOP_N[last] matter: find that cut-off with a fast numeric sort, then order just those.
  const maxN = TOP_N[TOP_N.length - 1];
  const sorted = Float64Array.from(sp).sort();
  const cut = Math.max(0, sorted[sorted.length - maxN]);
  const order = [];
  for (let i = 0; i < 4096; i++) if (sp[i] >= cut && sp[i] >= 0) order.push(i);
  order.sort((x, y) => sp[y] - sp[x]);
  const boxes = [];
  const box = [4, 0, 4, 0, 4, 0];
  let n = 0;
  for (const top of TOP_N) {
    for (; n < Math.min(top, order.length); n++) {
      const i = order[n];
      const b = [bucket(i >> 8), bucket((i >> 4) & 15), bucket(i & 15)];
      for (let k = 0; k < 3; k++) {
        box[2 * k] = Math.min(box[2 * k], b[k]);
        box[2 * k + 1] = Math.max(box[2 * k + 1], b[k]);
      }
    }
    boxes.push([...box]);
  }
  return boxes;
}

// name -> { little: boxes|null, great: ..., ultra: ... }, computed once per species and cached.
const PVP_CACHE = new Map();
const MON_BY_NAME = new Map(MONS.map(m => [m[0], m]));
function boxesFor(name) {
  if (!PVP_CACHE.has(name)) {
    const m = MON_BY_NAME.get(name), r = {};
    for (const L of LEAGUES) r[L.id] = keeperBoxes(m, L.cap);
    PVP_CACHE.set(name, r);
  }
  return PVP_CACHE.get(name);
}

// The species itself and everything it can evolve into.
function withEvolutions(name, seen = new Set()) {
  if (seen.has(name)) return seen;
  seen.add(name);
  for (const e of EVOS[name] || []) withEvolutions(e, seen);
  return seen;
}

// One merged box per dex number (forms share a dex number in GO's search).
// leagues: ids to keep for; topIdx: index into TOP_N. Returns Map dex -> { box, names }.
function dexBoxes(leagues, topIdx) {
  const out = new Map();
  for (const m of MONS) {
    if (m[9] & 3 || !(m[9] & 4)) continue;        // regular, released forms only
    let e = out.get(m[1]);
    if (!e) out.set(m[1], e = { box: null, names: [] });
    e.names.push(m[0]);
    for (const n of withEvolutions(m[0])) {
      const b = boxesFor(n);
      for (const L of leagues) {
        const bx = b[L] && b[L][topIdx];
        if (!bx) continue;
        if (!e.box) e.box = [...bx];
        else for (let k = 0; k < 6; k++) e.box[k] = (k % 2 ? Math.max : Math.min)(e.box[k], bx[k]);
      }
    }
  }
  return out;
}

// "Delete if outside the box" as one GO clause: 2-4attack,0-1defense,...  ("" = nothing outside it)
function outsideClause(box) {
  const parts = [];
  const range = (lo, hi) => (lo === hi ? `${lo}` : `${lo}-${hi}`);
  ["attack", "defense", "hp"].forEach((stat, k) => {
    const lo = box[2 * k], hi = box[2 * k + 1];
    if (lo > 0) parts.push(range(0, lo - 1) + stat);
    if (hi < 4) parts.push(range(hi + 1, 4) + stat);
  });
  return parts.join(",");
}

// 16,17,18,19,41 -> 16-19,41
function dexList(nums) {
  const s = [...nums].sort((a, b) => a - b), out = [];
  for (let i = 0; i < s.length; i++) {
    let j = i;
    while (j + 1 < s.length && s[j + 1] === s[j] + 1) j++;
    out.push(j > i ? `${s[i]}-${s[j]}` : `${s[i]}`);
    i = j;
  }
  return out.join(",");
}

// Share of random IVs inside a box (bucket sizes 1, 5, 5, 4, 1 out of 16).
const BUCKET_SIZE = [1, 5, 5, 4, 1];
function boxShare(box) {
  if (!box) return 0;
  let f = 1;
  for (let k = 0; k < 3; k++) f *= BUCKET_SIZE.slice(box[2 * k], box[2 * k + 1] + 1).reduce((a, b) => a + b, 0) / 16;
  return f;
}
const unionBox = (a, b) => (!a ? b && [...b] : !b ? [...a] : a.map((v, k) => (k % 2 ? Math.max : Math.min)(v, b[k])));

// Groups of dex numbers that share a clause, biggest first, merged down to at most maxGroups.
// Merging widens a group's box (keeps more), so it never puts a keeper in a transfer search.
// Returns { groups: [{ clause, dex, names, kept }], keepAll: [names] }   (kept = share of IVs kept)
function cleanupGroups(leagues, topIdx, maxGroups = Infinity) {
  const byClause = new Map(), keepAll = [];
  for (const [dex, e] of dexBoxes(leagues, topIdx)) {
    const clause = e.box ? outsideClause(e.box) : null;
    if (clause === "") { keepAll.push(...e.names); continue; }
    const key = clause ?? "*";                     // "*": can't fit any chosen league → all IVs go
    let g = byClause.get(key);
    if (!g) byClause.set(key, g = { box: e.box, dex: [], names: [], shares: [] });
    g.dex.push(dex); g.names.push(...e.names); g.shares.push(boxShare(e.box));
  }
  let groups = [...byClause.values()];
  // Merge the pair that loses the least (extra IVs kept, summed over their species) until few enough.
  while (groups.length > maxGroups) {
    let best = null;
    for (let i = 0; i < groups.length; i++) for (let j = i + 1; j < groups.length; j++) {
      const u = unionBox(groups[i].box, groups[j].box), s = boxShare(u);
      const cost = [...groups[i].shares, ...groups[j].shares].reduce((t, x) => t + s - x, 0);
      if (!best || cost < best.cost) best = { i, j, u, cost };
    }
    const a = groups[best.i], b = groups[best.j];
    const merged = { box: best.u, dex: [...a.dex, ...b.dex], names: [...a.names, ...b.names], shares: [...a.shares, ...b.shares] };
    groups = groups.filter((_, k) => k !== best.i && k !== best.j);
    if (outsideClause(merged.box) === "") keepAll.push(...merged.names); else groups.push(merged);
  }
  groups = groups.map(g => ({ clause: g.box ? outsideClause(g.box) : null, dex: g.dex, names: g.names, kept: boxShare(g.box) }));
  return { groups: groups.sort((a, b) => b.dex.length - a.dex.length), keepAll };
}

// Work out every species' keeper boxes in small chunks so the page stays responsive (~3 s in total).
async function warmPvpCache(onProgress) {
  const names = MONS.filter(m => !(m[9] & 3) && m[9] & 4).map(m => m[0]);
  for (let i = 0; i < names.length; i++) {
    boxesFor(names[i]);
    if (i % 40 === 39) { onProgress?.(i / names.length); await new Promise(r => setTimeout(r)); }
  }
}

// "Attack 11–15 or HP 0" from a GO clause like "3-4attack,0hp"
const BUCKET_LO = [0, 1, 6, 11, 15], BUCKET_HI = [0, 5, 10, 14, 15];
function describeClause(clause) {
  return clause.split(",").map(p => {
    const [, lo, hi = lo, stat] = p.match(/^(\d)(?:-(\d))?(\w+)$/);
    const a = BUCKET_LO[lo], b = BUCKET_HI[hi];
    return `${stat === "hp" ? "HP" : stat[0].toUpperCase() + stat.slice(1)} ${a === b ? a : `${a}–${b}`}`;
  }).join(" or ");
}
