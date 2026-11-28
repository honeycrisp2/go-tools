// Shared "fix this Pokémon" pop-up, used by My Pokémon, Boss Lookup and the Power-Up Planner.
// Needs types.js, gamedata.js, battle.js and collection.js loaded first.
//
//   pokeEditor.open(key, onChange)    edit one of your Pokémon (key = record.k)
//   pokeEditor.markGone(key, onChange) mark it as gone, with an Undo toast
//   pokeEditor.rows()                  every saved Pokémon with fixes applied + review info
// onChange runs after anything is saved, so the page can redraw.

const pokeEditor = (() => {
  const esc = s => String(s).replace(/&/g, "&amp;").replace(/</g, "&lt;").replace(/"/g, "&quot;");
  const num = x => x.toLocaleString();
  const SH_LABEL = { 1: "Shadow", 2: "Purified" };
  const BASE_NAMES = MONS.filter(m => !(m[9] & 3)).map(m => m[0]);

  let dlg, toastEl, key = null, onChange = () => {}, undoGone = null;

  function setup() {
    if (dlg) return;
    document.body.insertAdjacentHTML("beforeend", `
      <datalist id="peNames">${BASE_NAMES.map(x => `<option value="${esc(x)}">`).join("")}</datalist>
      <dialog class="pe-dlg" id="peDlg"></dialog>
      <div class="pe-toast" id="peToast"></div>`);
    dlg = document.getElementById("peDlg");
    toastEl = document.getElementById("peToast");
    dlg.addEventListener("click", onClick);
    dlg.addEventListener("input", onInput);
    dlg.addEventListener("submit", onSubmit);
    dlg.addEventListener("close", () => { key = null; });
    toastEl.addEventListener("click", e => {
      if (e.target.id !== "peUndo" || !undoGone) return;
      undoGone(); undoGone = null; toastEl.classList.remove("show");
    });
  }

  // Every saved Pokémon with your fixes applied, plus what reviewing it needs.
  function rows() {
    const data = myStore.load();
    if (!data) return [];
    const hidden = myStore.hidden(), edits = myStore.edits();
    const all = data.records.map(raw => ({ raw, r: withEdits(raw, edits), gone: isGone(raw, hidden) }));
    const dups = findDuplicates(all.filter(x => !x.gone).map(x => x.r));
    for (const x of all) {
      x.dup = dups.get(x.raw.k);
      x.missing = [!x.r.iv && "no IVs", !x.r.fast && "no fast move", !x.r.ch.length && "no charged move"].filter(Boolean);
    }
    return all;
  }
  const row = k => rows().find(x => x.raw.k === k);

  function tagsHTML(x) {
    const r = x.r;
    return [
      SH_LABEL[r.sh] && `<span class="pe-tag">${SH_LABEL[r.sh]}</span>`,
      r.lu && `<span class="pe-tag">Lucky</span>`,
      r.edited && `<span class="pe-tag fix">Fixed</span>`,
      x.gone && `<span class="pe-tag">Gone</span>`,
      ...x.missing.map(m => `<span class="pe-tag warn">${m}</span>`),
    ].filter(Boolean).join("");
  }

  function moveOptions(list, cur) {
    const names = list.map(i => MOVES[i][0]);
    if (cur && !names.some(nm => moveNorm(nm) === moveNorm(cur))) names.unshift(cur);
    return `<option value="">Unknown</option>` + names.map(nm =>
      `<option ${moveNorm(nm) === moveNorm(cur || "") ? "selected" : ""}>${esc(nm)}</option>`).join("");
  }

  function cpHintHTML(r) {
    if (!MON_INDEX.has(r.mon)) return `<p class="pe-hint warn">Pick a Pokémon from the list.</p>`;
    const calc = cpOf(r.mon, r.lv, r.iv);
    if (calc == null) return `<p class="pe-hint">Enter all three IVs to check the CP.</p>`;
    if (calc === r.cp) return `<p class="pe-hint">✓ Level ${r.lv} with these IVs gives CP ${num(calc)}.</p>`;
    return `<p class="pe-hint warn">Level ${r.lv} with these IVs gives CP ${num(calc)}, not ${num(r.cp)}.
      <button class="chip" type="button" data-act="fitlv">Set level from CP</button></p>`;
  }

  // The form. `r` may be a draft (e.g. species changed but not saved yet).
  function formHTML(x, r = x.r) {
    const m = MONS[MON_INDEX.get(r.mon)];
    const iv = r.iv || ["", "", ""];
    return `<form class="pe-form" method="dialog">
      <div class="pe-head">
        <div><b>${esc(x.r.mon)}</b>${tagsHTML(x)}
          <small>Scanned ${esc(x.r.scan || "?")}${x.r.cat ? " · caught " + esc(x.r.cat) : ""}</small>
          ${x.dup ? `<small class="pe-dup">${esc(x.dup)}</small>` : ""}</div>
        <button class="chip" type="button" data-act="close" aria-label="Close">✕</button>
      </div>
      <label>Pokémon<input type="text" name="mon" list="peNames" value="${esc(r.mon)}" autocomplete="off"></label>
      <div class="pe-row2">
        <label>Shadow / Purified<select name="sh">${["Normal", "Shadow", "Purified"].map((l, i) =>
          `<option value="${i}" ${+r.sh === i ? "selected" : ""}>${l}</option>`).join("")}</select></label>
        <label class="pe-check"><input type="checkbox" name="lu" ${r.lu ? "checked" : ""}> Lucky</label>
      </div>
      <div class="pe-row3">${["Attack", "Defense", "HP"].map((l, i) =>
        `<label>${l} IV<input type="number" name="iv${i}" min="0" max="15" inputmode="numeric" value="${iv[i]}" placeholder="?"></label>`).join("")}</div>
      <div class="pe-row2">
        <label>CP<input type="number" name="cp" min="10" inputmode="numeric" value="${r.cp}"></label>
        <label>Level<input type="number" name="lv" min="1" max="51" step="0.5" inputmode="decimal" value="${r.lv}"></label>
      </div>
      <div class="pe-cphint">${cpHintHTML(r)}</div>
      <label>Fast move<select name="fast">${moveOptions(m ? m[6] : [], r.fast)}</select></label>
      <div class="pe-row2">
        <label>Charged move<select name="ch0">${moveOptions(m ? m[7] : [], r.ch[0])}</select></label>
        <label>Second charged move<select name="ch1">${moveOptions(m ? m[7] : [], r.ch[1])}</select></label>
      </div>
      <div class="btnrow">
        <button class="big" type="submit">Save fix</button>
        ${x.r.edited ? `<button class="chip" type="button" data-act="undo">Undo my fixes</button>` : ""}
        ${x.gone ? `<button class="chip" type="button" data-act="restore">Restore</button>`
                 : `<button class="chip pe-danger" type="button" data-act="gone">I don't have this</button>`}
        ${x.dup && !x.gone ? `<button class="chip" type="button" data-act="keeponly">Keep this, hide its duplicates</button>` : ""}
      </div>
      <p class="pe-hint">Fixes stay until you scan this Pokémon again; then the new scan wins.</p>
    </form>`;
  }

  // Read the form into a record-shaped draft.
  function readForm(f) {
    const v = name => f.elements[name].value.trim();
    const ivs = [0, 1, 2].map(i => v("iv" + i));
    return {
      mon: v("mon"), sh: +v("sh"), lu: f.elements.lu.checked ? 1 : 0,
      iv: ivs.every(s => s !== "") ? ivs.map(s => Math.max(0, Math.min(15, Math.round(+s)))) : null,
      cp: Math.round(+v("cp")) || 0, lv: Math.max(1, Math.min(51, Math.round(+v("lv") * 2) / 2 || 1)),
      fast: v("fast"), ch: [v("ch0"), v("ch1")].filter(Boolean),
    };
  }

  // Highest level whose CP matches (powering up raises CP, so this is where the Pokémon is now).
  function levelFromCp(mon, iv, cp) {
    let best = null;
    for (let lv = 1; lv <= 51; lv += 0.5) if (cpOf(mon, lv, iv) === cp) best = lv;
    return best;
  }

  function render(draft) {
    const x = row(key);
    if (!x) { dlg.close(); return; }
    dlg.innerHTML = formHTML(x, draft ? { ...x.r, ...draft } : x.r);
  }

  function open(k, cb) {
    setup();
    key = k; onChange = cb || (() => {});
    render();
    if (!dlg.open) dlg.showModal();
    dlg.scrollTop = 0;
  }

  function changed() { dlg.close(); onChange(); }

  function onInput(e) {
    const f = e.target.form;
    if (!f) return;
    const draft = readForm(f), name = e.target.name;
    if (name === "mon") {
      if (MON_INDEX.has(draft.mon)) {        // a new species brings new move lists
        render(draft);
        const el = dlg.querySelector('[name="mon"]');
        el.focus(); el.setSelectionRange(el.value.length, el.value.length);
      }
    } else if (["iv0", "iv1", "iv2", "cp", "lv"].includes(name)) {
      // Only the CP check changes, so the field being typed in keeps its focus.
      f.querySelector(".pe-cphint").innerHTML = cpHintHTML({ ...row(key).r, ...draft });
    }
  }

  function onSubmit(e) {
    e.preventDefault();
    const x = row(key), draft = readForm(e.target);
    if (!MON_INDEX.has(draft.mon)) { alert("Pick a Pokémon from the list."); return; }
    // Only store what differs from the scan.
    const diff = {};
    const blank = { ch: [], iv: null };
    for (const k of ["mon", "sh", "lu", "iv", "cp", "lv", "fast", "ch"])
      if (JSON.stringify(draft[k]) !== JSON.stringify(x.raw[k] ?? (k in blank ? blank[k] : ""))) diff[k] = draft[k];
    const edits = myStore.edits();
    if (Object.keys(diff).length) edits.set(x.raw.k, { at: Date.now(), f: diff });
    else edits.delete(x.raw.k);
    myStore.setEdits(edits);
    changed();
    toast("Saved.");
  }

  function onClick(e) {
    if (e.target === dlg) { dlg.close(); return; }          // tapped outside the sheet
    const b = e.target.closest("button[data-act]");
    if (!b) return;
    const act = b.dataset.act;
    if (act === "close") { dlg.close(); return; }
    if (act === "fitlv") {
      const d = readForm(b.closest("form")), lv = levelFromCp(d.mon, d.iv, d.cp);
      if (lv == null) { alert(`No level gives CP ${d.cp} with ${d.iv.join("/")} IVs. The IVs or the Pokémon may be wrong.`); return; }
      render({ ...d, lv });
      return;
    }
    const k = key, hidden = myStore.hidden();
    if (act === "undo") {
      const ed = myStore.edits(); ed.delete(k); myStore.setEdits(ed);
      changed(); toast("Back to the scanned values.");
    } else if (act === "gone") {
      const cb = onChange;
      dlg.close(); markGone(k, cb);
    } else if (act === "restore") {
      hidden.delete(k); myStore.setHidden(hidden); changed(); toast("Restored.");
    } else if (act === "keeponly") {
      const all = rows(), me = all.find(x => x.raw.k === k);
      const others = all.filter(x => x.raw.k !== k && !x.gone && x.dup && x.r.mon === me.r.mon && x.r.sh === me.r.sh &&
        (!x.r.iv || !me.r.iv || x.r.iv.join() === me.r.iv.join()));
      if (!others.length || !confirm(`Mark ${others.length} other ${me.r.mon} as gone? You can restore them later.`)) return;
      const now = Date.now();
      for (const o of others) hidden.set(o.raw.k, now);
      myStore.setHidden(hidden);
      const cb = onChange;
      changed();
      offerUndo(`Hid ${others.length} duplicate${others.length > 1 ? "s" : ""}.`, () => {
        const h = myStore.hidden(); for (const o of others) h.delete(o.raw.k); myStore.setHidden(h); cb();
      });
    }
  }

  function markGone(k, cb = () => {}) {
    setup();
    const h = myStore.hidden(); h.set(k, Date.now()); myStore.setHidden(h);
    cb();
    offerUndo("Marked as gone.", () => { const h2 = myStore.hidden(); h2.delete(k); myStore.setHidden(h2); cb(); });
  }

  function toast(html) {
    setup();
    toastEl.innerHTML = html; toastEl.classList.add("show");
    clearTimeout(toast.h); toast.h = setTimeout(() => { toastEl.classList.remove("show"); undoGone = null; }, 6000);
  }
  function offerUndo(msg, undo) { undoGone = undo; toast(`${msg} <button id="peUndo">Undo</button>`); }

  return { open, markGone, rows, tagsHTML };
})();
