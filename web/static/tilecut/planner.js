/* 타일 배치·재단 조각 계산 (브라우저 미리보기용). 서버는 결과 조각 목록을 그대로 저장한다. */
(function (g) {
  const E = 0.01;
  const area = p => { let a = 0; for (let i = 0; i < p.length; i++) { const [x1, y1] = p[i], [x2, y2] = p[(i + 1) % p.length]; a += x1 * y2 - x2 * y1 } return Math.abs(a) / 2 };
  const bbox = p => { const xs = p.map(q => q[0]), ys = p.map(q => q[1]); return [Math.min(...xs), Math.min(...ys), Math.max(...xs), Math.max(...ys)] };
  const ngon = (cx, cy, r, n) => { n = Math.max(4, Math.round(n)); const R = r / Math.cos(Math.PI / n); return Array.from({ length: n }, (_, i) => [cx + R * Math.cos(2 * Math.PI * (i + .5) / n), cy + R * Math.sin(2 * Math.PI * (i + .5) / n)]) };
  const poly = (c, seg) => c.circle ? ngon(...c.circle, seg) : c;

  function clip(P, x0, y0, x1, y1) {
    let out = P;
    const ed = [
      [p => p[0] >= x0, (a, b) => [x0, a[1] + (x0 - a[0]) / (b[0] - a[0]) * (b[1] - a[1])]],
      [p => p[0] <= x1, (a, b) => [x1, a[1] + (x1 - a[0]) / (b[0] - a[0]) * (b[1] - a[1])]],
      [p => p[1] >= y0, (a, b) => [a[0] + (y0 - a[1]) / (b[1] - a[1]) * (b[0] - a[0]), y0]],
      [p => p[1] <= y1, (a, b) => [a[0] + (y1 - a[1]) / (b[1] - a[1]) * (b[0] - a[0]), y1]]];
    for (const [ins, cut] of ed) {
      const inp = out; out = []; if (!inp.length) break;
      for (let i = 0; i < inp.length; i++) {
        const a = inp[(i + inp.length - 1) % inp.length], b = inp[i];
        if (ins(b)) { if (!ins(a)) out.push(cut(a, b)); out.push(b) } else if (ins(a)) out.push(cut(a, b));
      }
    }
    return out;
  }
  function cutSegs(P, w, h) {
    const s = [];
    for (let i = 0; i < P.length; i++) {
      const a = P[i], b = P[(i + 1) % P.length];
      if (Math.hypot(b[0] - a[0], b[1] - a[1]) < .5) continue;
      const on = (v, t) => Math.abs(a[v] - t) < E && Math.abs(b[v] - t) < E;
      if (on(0, 0) || on(0, w) || on(1, 0) || on(1, h)) continue;
      s.push([a, b]);
    }
    return s;
  }
  const segLen = s => s.reduce((t, [a, b]) => t + Math.hypot(b[0] - a[0], b[1] - a[1]), 0);
  const isDiag = s => s.some(([a, b]) => Math.abs(a[0] - b[0]) > E && Math.abs(a[1] - b[1]) > E);

  function specDims(S, spec, ori) {
    let [w, h] = spec === 'A' ? [S.spec_a_w, S.spec_a_h] : [S.spec_b_w, S.spec_b_h];
    if (ori === 'h' && w < h) [w, h] = [h, w];
    if (ori === 'v' && w > h) [w, h] = [h, w];
    return [w, h];
  }
  function pieceTime(S, segs) {
    const L = segLen(segs) / S.scale;
    return S.pick_s + 2 * S.peel_s + S.passes * L / S.cut_speed + segs.length * S.turn_s;
  }

  function compute(room, o, S) {
    const seg = S.circle_segments;
    const cols = room.cols.map(c => poly(c, seg));
    const [tw, th] = specDims(S, o.spec, o.ori), g = S.grout, px = tw + g, py = th + g;
    const [minx, miny, maxx, maxy] = bbox(room.outer), W = maxx - minx, H = maxy - miny;
    let ox = minx, oy = miny;
    if (o.origin === 'center') {
      const lx = ((W + g) % px) / 2, ly = ((H + g) % py) / 2;
      ox = minx + lx - (lx > 1 ? px : 0); oy = miny + ly - (ly > 1 ? py : 0);
    }
    const tiles = [], pieces = []; let full = 0, thin = 0, small = 0, n = 0, row = 0;
    for (let y = oy; y < maxy; y += py, row++) {
      const sh = o.pattern === 'half' && row % 2 ? px / 2 : 0;
      for (let x = ox - (sh ? px : 0) + sh; x < maxx; x += px) {
        if (x + tw <= minx) continue;
        const po = clip(room.outer, x, y, x + tw, y + th); if (po.length < 3) continue;
        let a = area(po); const holes = []; let circ = false;
        cols.forEach((c, i) => { const pc = clip(c, x, y, x + tw, y + th); if (pc.length >= 3) { a -= area(pc); holes.push(pc); if (room.cols[i].circle) circ = true } });
        if (a < 1) continue;
        const t = { x, y, w: tw, h: th, po, holes };
        if (a >= tw * th * .998) { t.kind = 'full'; full++; tiles.push(t); continue }
        const loc = p => p.map(q => [q[0] - x, q[1] - y]);
        const lo = loc(po), lh = holes.map(loc);
        const segs = [...cutSegs(lo, tw, th), ...lh.flatMap(h => cutSegs(h, tw, th))];
        const [bx0, by0, bx1, by1] = bbox(lo), bw = bx1 - bx0, bh = by1 - by0;
        if (a / Math.max(bw, bh) / S.scale < S.min_cut || Math.min(bw, bh) / S.scale < S.min_cut * .6) { t.kind = 'thin'; thin++; tiles.push(t); continue }
        n++;
        const type = holes.length ? (circ ? 'poly' : 'hole') : isDiag(segs) ? 'diag' : 'line';
        const pickable = Math.min(bw, bh) / S.scale >= S.min_pick;
        if (!pickable) small++;
        const p = { no: n, id: `${room.code}-${String(n).padStart(2, '0')}`, type, lo, lh, segs, tw, th, bw, bh, area: a, len: segLen(segs), time: pieceTime(S, segs), pickable };
        t.kind = 'cut'; t.piece = p; tiles.push(t); pieces.push(p);
      }
    }
    const warn = [];
    if (tw / S.scale > S.jig_w || th / S.scale > S.jig_h) warn.push({ level: 'block', text: `타일이 지그 재단 영역 ${S.jig_w}×${S.jig_h}mm 초과` });
    if (thin) warn.push({ level: 'info', text: `최소 단위 미만 ${thin}곳 · 시공 시 몰탈 마감` });
    if (small) warn.push({ level: 'warn', text: `집기 크기 미만 ${small}조각 · 작업자 수거` });
    const areaM2 = (area(room.outer) - cols.reduce((s, c) => s + area(c), 0)) / 1e6;
    return { room, opts: o, tw, th, tiles, pieces, full, thin, small, warn, areaM2, cols, time: pieces.reduce((s, p) => s + p.time, 0), len: pieces.reduce((s, p) => s + p.len, 0) };
  }

  function manual(S, o) {
    const [tw, th] = specDims(S, o.spec, 'v');
    const W = Math.min(o.w, tw), H = Math.min(o.h, th), y0 = th - H, err = [];
    if (o.w > tw || o.h > th) err.push('타일보다 큽니다');
    if (!(o.w > 0 && o.h > 0)) err.push('치수를 입력하세요');
    if ((tw - W > 0 && (tw - W) / S.scale < S.min_cut) || (th - H > 0 && (th - H) / S.scale < S.min_cut)) err.push('잘라낼 폭이 최소 단위 미만');
    let lo = [[0, y0], [W, y0], [W, th], [0, th]];
    if (o.corner && o.ca > 0 && o.cb > 0) {
      const a = Math.min(o.ca, W), b = Math.min(o.cb, H);
      lo = { tl: [[0, y0 + b], [a, y0], [W, y0], [W, th], [0, th]], tr: [[0, y0], [W - a, y0], [W, y0 + b], [W, th], [0, th]], bl: [[0, y0], [W, y0], [W, th], [a, th], [0, th - b]], br: [[0, y0], [W, y0], [W, th - b], [W - a, th], [0, th]] }[o.corner];
    }
    const lh = [];
    if (o.d > 0) {
      const r = o.d / 2, X = o.hx, Y = y0 + o.hy;
      if (X - r < 0 || X + r > W || Y - r < y0 || Y + r > th) err.push('구멍이 조각 밖'); else lh.push(ngon(X, Y, r, S.circle_segments));
    }
    const segs = [...cutSegs(lo, tw, th), ...lh.flatMap(h => cutSegs(h, tw, th))];
    const [a0, b0, a1, b1] = bbox(lo);
    const type = lh.length ? 'poly' : o.corner ? 'diag' : 'line';
    return { piece: { tw, th, lo, lh, segs, bw: a1 - a0, bh: b1 - b0, len: segLen(segs), time: pieceTime(S, segs), type, pickable: true }, err };
  }

  g.Planner = { compute, manual, bbox, area, specDims, poly, ngon, segLen, pieceTime };   // segLen·pieceTime: 수동 재단 격자 지정에서 사용 (2026-12-14)
})(typeof window !== 'undefined' ? window : globalThis);
