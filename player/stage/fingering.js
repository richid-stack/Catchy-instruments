/* Fingering and hand movement for the playing video (used by stage.js, and by the tests in node).
 *
 * plan(notes, opts) takes the notes one hand plays (each {t, dur, key}) and decides, like a pianist reading ahead:
 *   - which finger plays every note (n.slot -2..2 from left to right on the screen, n.finger from the order of the hand), so that the fingers of
 *     a chord are in the order of its notes and no finger is asked to jump when a neighbour could be there instead;
 *   - where the hand sits for every group of notes (centre c, and how far the fingers are spread, sp) so that each finger is over its key, the
 *     hand stays put while the notes stay within reach of its fingers, and moves (a smooth glide that starts early) when they do not;
 *   - how fast the hand has to move: events that no hand could manage are reported in the result (result.hard), never hidden.
 * Positions are in white-key widths (opts.pos(key)). The search is a beam search over finger choices with the hand's movement as the main cost.
 */
(function (root, factory) {
  if (typeof module === "object" && module.exports) module.exports = factory();
  else root.Fingering = factory();
})(typeof self !== "undefined" ? self : this, function () {
  "use strict";
  const clamp = (x, a, b) => Math.max(a, Math.min(b, x));
  const LEAN = 0.35;                  // how far a finger leans sideways from its place in the hand and still plays comfortably (keys)
  const LEAN_THUMB = 0.6;
  const THUMB_OUT = 1.0;              // the thumb sits a little further from its neighbour than the other fingers from theirs
  const SP_MAX = 1.75;                // the widest the fingers spread: thumb to little finger an octave apart
  const CHORD_GAP = 0.045;            // notes this close together are one chord (s)
  const BEAM = 48;
  const SLOT_SETS = {};
  (function () { for (let m = 1; m <= 5; m++) { const out = []; (function rec(start, cur) { if (cur.length === m) { out.push(cur.slice()); return; } for (let s = start; s <= 2; s++) { cur.push(s); rec(s + 1, cur); cur.pop(); } })(-2, []); SLOT_SETS[m] = out; } })();

  // where finger slot s lies across the hand, in finger widths from the middle finger (the thumb is set apart); the hand's spread scales these
  const offOf = (side) => { const th = side === "R" ? -2 : 2; return (s) => (s === th ? s * THUMB_OUT : s); };

  // events: notes of one hand that start together (a chord, or one note)
  function group(notes) {
    const ns = notes.slice().sort((a, b) => a.t - b.t || a.key - b.key), events = [];
    for (const n of ns) {
      const last = events[events.length - 1];
      if (last && n.t - last.t <= CHORD_GAP) last.notes.push(n);
      else events.push({ t: n.t, notes: [n] });
    }
    for (const e of events) {
      e.notes.sort((a, b) => a.key - b.key);
      e.keys = [];                                              // distinct keys, low to high
      for (const n of e.notes) if (!e.keys.length || e.keys[e.keys.length - 1].key !== n.key) e.keys.push({ key: n.key, u: 0, notes: [n] }); else e.keys[e.keys.length - 1].notes.push(n);
    }
    return events;
  }

  function plan(notes, opts) {
    const pos = opts.pos, side = opts.side || "R", order = opts.order;
    const isBlack = opts.isBlack || (() => false);
    const off = offOf(side);
    const events = group(notes);
    for (const e of events) for (const k of e.keys) k.u = pos(k.key);
    // --- candidate fingerings for every event: a set of slots in the order of the notes, and the range of finger spread (sp) in which every finger can reach its key
    const th = side === "R" ? -2 : 2;
    const lean = (sl) => (sl === th ? LEAN_THUMB : LEAN);
    const cand = events.map((e) => {
      let keys = e.keys, over = [];
      if (keys.length > 5) { over = keys.slice(5); keys = keys.slice(0, 5); }       // more notes than fingers: the highest ones are left over (reported)
      const out = [], m = keys.length;
      for (const slots of SLOT_SETS[m]) {
        let spmin = 1, spmax = SP_MAX;
        for (let i = 0; i < m; i++) for (let j = i + 1; j < m; j++) {
          const du = keys[j].u - keys[i].u, dof = off(slots[j]) - off(slots[i]), tol = lean(slots[i]) + lean(slots[j]);
          spmin = Math.max(spmin, (du - tol) / dof); spmax = Math.min(spmax, (du + tol) / dof);
        }
        let res = 0, spLS = 1;
        if (spmin > spmax) {                                        // not reachable with a comfortable spread: the best fit, and how far off it is
          let sb = 0, ub = 0; for (let i = 0; i < m; i++) { sb += off(slots[i]); ub += keys[i].u; } sb /= m; ub /= m;
          let sxx = 0, sxu = 0; for (let i = 0; i < m; i++) { sxx += (off(slots[i]) - sb) ** 2; sxu += (off(slots[i]) - sb) * (keys[i].u - ub); }
          spLS = clamp(sxu / sxx, 1, SP_MAX);
          let lo = -Infinity, hi = Infinity;
          for (let i = 0; i < m; i++) { const q = keys[i].u - off(slots[i]) * spLS; lo = Math.max(lo, q - lean(slots[i])); hi = Math.min(hi, q + lean(slots[i])); }
          res = Math.max(0, lo - hi); spmin = spmax = spLS;
        }
        // what it costs to use these fingers: the weak ones, the thumb on a black key
        let fc = 0;
        for (let i = 0; i < m; i++) {
          const sl = slots[i], isTh = sl === th, black = isBlack(keys[i].key), name = order[sl + 2];
          if (name === "pinky") fc += 0.5 + (black ? 0.3 : 0);
          else if (name === "ring") fc += 0.25;
          else if (isTh && black) fc += 1.0;
          else if (isTh) fc += 0.1;
        }
        out.push({ slots, keys, spmin, spmax, res, fc, over });
      }
      return out;
    });
    // the range of hand centres for which all fingers of a candidate reach their keys at a given spread
    const range = (s, sp) => {
      let lo = -Infinity, hi = Infinity;
      for (let i = 0; i < s.keys.length; i++) { const q = s.keys[i].u - off(s.slots[i]) * sp; lo = Math.max(lo, q - lean(s.slots[i])); hi = Math.min(hi, q + lean(s.slots[i])); }
      if (lo > hi) lo = hi = (lo + hi) / 2;
      return [lo, hi];
    };

    // --- beam search over the events; an entry remembers where the hand is, how wide it is spread and which notes are still held
    let beam = [{ cost: 0, c: null, sp: 1, held: [], back: null, ci: -1, prevSlots: null, t: -Infinity }];
    for (let ei = 0; ei < events.length; ei++) {
      const e = events[ei], next = [];
      for (const b of beam) {
        const dt = e.t - b.t;
        for (let ci = 0; ci < cand[ei].length; ci++) {
          const s = cand[ei][ci];
          // the spreads worth trying: the one the hand has now if it works, the narrowest that works, the middle of what works
          const sps = new Set([+clamp(b.c === null ? 1 : b.sp, s.spmin, s.spmax).toFixed(3), +s.spmin.toFixed(3), +((s.spmin + s.spmax) / 2).toFixed(3)]);
          for (const sp of sps) {
            const [lo, hi] = range(s, sp);
            let cost = b.cost + s.fc + 12 * s.res * s.res + 0.6 * (sp - 1) * (sp - 1);
            let c = (lo + hi) / 2, move = 0;
            if (b.c !== null) {
              const m = 0.1;
              c = hi - lo > 2 * m + 1e-6 ? clamp(b.c, lo + m, hi - m) : (lo + hi) / 2;
              move = Math.abs(c - b.c);
              const avail = Math.max(0.06, dt - 0.05), speed = move / avail;
              cost += 0.3 * move + 0.045 * Math.max(0, speed - 16) ** 2 + 0.8 * Math.abs(sp - b.sp) * (0.3 + Math.min(1, move));
            }
            // fingers still holding a note from before must stay over it; a held finger cannot play another key
            let bad = 0;
            for (const h of b.held) {
              if (h.end <= e.t + 0.02) continue;
              const idx = s.slots.indexOf(h.slot);
              if (idx >= 0 && s.keys[idx].key !== h.key) bad += 30;
              const d = Math.abs(h.u - (c + off(h.slot) * sp));
              if (d > 1.0) bad += 6 * (d - 1.0) ** 2;
            }
            cost += bad;
            // the same finger again soon: it has to come up and go back down
            if (b.prevSlots) for (let i = 0; i < s.slots.length; i++) {
              const j = b.prevSlots.slots.indexOf(s.slots[i]); if (j < 0) continue;
              const same = b.prevSlots.keys[j].key === s.keys[i].key;
              if (dt < 0.25) cost += same ? 0.3 + 1.2 * (1 - dt / 0.25) : 1.5 + 4 * (1 - dt / 0.25);
            }
            const held = [];
            for (const h of b.held) if (h.end > e.t + 0.02) held.push(h);
            for (let i = 0; i < s.slots.length; i++) {
              let end = 0; for (const n of s.keys[i].notes) end = Math.max(end, n.t + n.dur);
              held.push({ slot: s.slots[i], key: s.keys[i].key, u: s.keys[i].u, end: Math.min(end, e.t + 1.5) });
            }
            next.push({ cost, c, sp, held, back: b, ci, prevSlots: s, t: e.t, move });
          }
        }
      }
      next.sort((a, b) => a.cost - b.cost);
      const seen = new Set(), keep = [];
      for (const n of next) {
        const sig = n.ci + "|" + n.back.ci + "|" + Math.round(n.c * 2) + "|" + Math.round(n.sp * 4) + "|" + n.held.map((h) => h.slot + ":" + h.key).join(",");
        if (seen.has(sig)) continue; seen.add(sig); keep.push(n); if (keep.length >= BEAM) break;
      }
      beam = keep;
    }
    // --- the best path back to the start
    const path = [];
    for (let b = beam.length ? beam[0] : null; b && b.ci >= 0; b = b.back) path.push(b);
    path.reverse();
    const res = { events: [], hard: [], over: 0 };
    for (let i = 0; i < events.length; i++) {
      const e = events[i], b = path[i], s = cand[i][b.ci];
      s.keys.forEach((k, j) => { for (const n of k.notes) { n.slot = s.slots[j]; n.finger = order[s.slots[j] + 2]; } });
      for (const k of s.over || []) for (const n of k.notes) { const near = s.keys[s.keys.length - 1]; n.slot = near.notes[0].slot; n.finger = near.notes[0].finger; n.over = true; res.over++; }
      res.events.push({ t: e.t, c: b.c, sp: b.sp, move: b.move, keys: s.keys.map((k) => k.key), slots: s.slots, res: s.res });
    }
    // --- smoothing: where the notes allow it the hand drifts steadily instead of waiting and then jumping (a scale is one glide, not three leaps).
    // Every centre may move anywhere its fingers still reach their keys; the hand moves as little as possible overall. Events with a note
    // held from before keep the places chosen for them.
    {
      const n = res.events.length, lo = [], hi = [], free = [], c = res.events.map((e) => e.c);
      for (let i = 0; i < n; i++) {
        const [l, h] = range(cand[i][path[i].ci], path[i].sp), m = 0.1;
        if (h - l > 2 * m) { lo.push(l + m); hi.push(h - m); } else { lo.push((l + h) / 2); hi.push((l + h) / 2); }
        free.push(!path[i].back.held.some((x) => x.end > events[i].t + 0.02));
      }
      const w = (i, j) => 1 / Math.max(0.05, Math.abs(res.events[j].t - res.events[i].t));
      for (let it = 0; it < 300; it++) for (let i = 0; i < n; i++) {
        if (!free[i]) continue;
        const wl = i > 0 ? w(i, i - 1) : 0, wr = i < n - 1 ? w(i, i + 1) : 0;
        if (wl + wr === 0) continue;
        c[i] = clamp(((i > 0 ? c[i - 1] * wl : 0) + (i < n - 1 ? c[i + 1] * wr : 0)) / (wl + wr), lo[i], hi[i]);
      }
      for (let i = 0; i < n; i++) { res.events[i].c = c[i]; res.events[i].move = i ? Math.abs(c[i] - c[i - 1]) : 0; }
    }
    // --- the movement of the hand: it glides from one place to the next, starting early and arriving a little before the notes
    const LEAD = 0.07, wp = [];
    const ev = res.events;
    let lastArrive = -Infinity;
    for (let i = 0; i < ev.length; i++) {
      if (i === 0) { wp.push({ t0: ev[0].t, t1: ev[0].t, c0: ev[0].c, c1: ev[0].c, s0: ev[0].sp, s1: ev[0].sp }); continue; }
      const prev = ev[i - 1], dist = Math.abs(ev[i].c - prev.c), dsp = Math.abs(ev[i].sp - prev.sp);
      if (dist < 1e-3 && dsp < 1e-3) continue;
      // the hand leaves as the last note is struck (a hair before, in a quick run, so that it glides instead of stepping) and is over the new place a
      // little before the next note (less before, if the notes are close)
      const gap = ev[i].t - prev.t, earliest = Math.max(lastArrive, prev.t - Math.min(0.04, 0.3 * gap));
      let arrive = ev[i].t - Math.min(LEAD, 0.25 * gap);
      let depart = arrive - clamp(0.2 + 0.018 * Math.max(dist, 2 * dsp), 0.2, 0.65);
      if (depart < earliest) depart = earliest;
      if (arrive - depart < 0.04) arrive = Math.min(ev[i].t, depart + 0.04);
      const speed = dist / Math.max(1e-3, arrive - depart);
      if (speed > 40) res.hard.push({ t: ev[i].t, dist: +dist.toFixed(1), speed: +speed.toFixed(0), avail: +(arrive - depart).toFixed(3) });
      wp.push({ t0: depart, t1: arrive, c0: prev.c, c1: ev[i].c, s0: prev.sp, s1: ev[i].sp });
      lastArrive = arrive;
    }
    const first = ev.length ? ev[0] : { c: 0, sp: 1 };
    const ease = (u) => { u = clamp(u, 0, 1); return u * u * u * (10 - 15 * u + 6 * u * u); };
    res.at = function (t) {                                       // hand centre and spread at time t
      let lo = 0, hi = wp.length - 1, k = -1;
      while (lo <= hi) { const mid = (lo + hi) >> 1; if (wp[mid].t0 <= t) { k = mid; lo = mid + 1; } else hi = mid - 1; }
      if (k < 0) return { c: first.c, sp: first.sp };
      const w = wp[k], u = w.t1 > w.t0 ? ease((t - w.t0) / (w.t1 - w.t0)) : 1;
      return { c: w.c0 + (w.c1 - w.c0) * u, sp: w.s0 + (w.s1 - w.s0) * u };
    };
    res.waypoints = wp;
    return res;
  }

  return { plan, group, offOf, LEAN, SP_MAX };
});
