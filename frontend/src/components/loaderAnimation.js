// Three squares that climb, leap, stack into a tower, get whipped out from underneath and
// drop. Motion comes from real rotation and gravity, sampled into CSS keyframes once.
const G = 46, SPEED = 560, SHRINK = 0.86, FPS = 36;
const easings = { io: t => 0.5 * t + 0.5 * t * t * (3 - 2 * t), in: t => t * t * (0.4 + 0.6 * t), out: t => 1 - Math.pow(1 - t, 2.4) };
const rot = (x, y, d) => { const r = d * Math.PI / 180, c = Math.cos(r), s = Math.sin(r); return [x * c - y * s, x * s + y * c]; };
const cell = (x, L) => [x + 0.5, -L + 0.5];

// a quarter or half turn over one corner, rolling right (+) or left (-)
function move(dir, x, L, L2) {
  const dh = L2 - L, a = dh === 0 ? 90 : 180;
  const px = dir > 0 ? x + 1 : x;
  const py = dh === 1 ? -L : -L + 1;
  return { p: [px, py], a, dir };
}
const roll = (path) => path.slice(0, -1).map((c, i) => move(path[i + 1][0] > c[0] ? 1 : -1, c[0], c[1], path[i + 1][1]));

function chainAt(start, moves, theta) {
  let c = [...start], left = theta, ang = 0;
  for (const m of moves) {
    const phi = Math.min(left, m.a);
    const [dx, dy] = rot(c[0] - m.p[0], c[1] - m.p[1], m.dir * phi);
    c = [m.p[0] + dx, m.p[1] + dy]; ang += m.dir * phi; left -= phi;
    if (left <= 0) break;
  }
  return [c[0], c[1], ang];
}
const pulse = (tau, amp) => (tau < 0 ? 0 : amp * Math.exp(-tau / 0.07) * Math.cos(tau * 18));
// a push: the block slides away quickly, then eases back (normalised so dx is the peak distance)
const slideRaw = (tau) => (1 - Math.exp(-tau / 0.045)) * Math.exp(-tau / 0.24);
let slidePeak = 0; for (let i = 0; i < 400; i++) slidePeak = Math.max(slidePeak, slideRaw(i / 400));
const slide = (tau, dx) => (tau < 0 ? 0 : dx * slideRaw(tau) / slidePeak);
const wobble = (tau, deg) => (tau < 0 ? 0 : deg * Math.exp(-tau / 0.16) * Math.sin(tau * 24));
const flightTime = (from, to, H) => { const vy = -Math.sqrt(2 * G * H); return (-vy + Math.sqrt(vy * vy + 2 * G * (to[1] - from[1]))) / G; };

function bounce(tau, vImp, ground) {
  let v = vImp * 0.36, d = 0;
  for (let i = 0; i < 2; i++) {
    const dur = 2 * v / G;
    if (tau < d + dur) { const u = tau - d; return ground - (v * u - 0.5 * G * u * u); }
    d += dur; v *= 0.4;
  }
  return ground;
}
const bounceTime = (vImp) => { let v = vImp * 0.36, d = 0; for (let i = 0; i < 2; i++) { d += 2 * v / G; v *= 0.4; } return d; };

// ---- scene description -----------------------------------------------------------------
const roller = (t0, path, o = {}) => {
  const moves = roll(path), total = moves.reduce((s, m) => s + m.a, 0);
  return { type: 'chain', t0, moves, total, dur: o.dur || total / SPEED * 1.25, ease: o.ease || 'io', impact: o.impact ?? 0.10 };
};
const glider = (t0, to, dur, o = {}) => ({ type: 'glide', t0, to, dur, ease: o.ease || 'out', impact: o.impact ?? 0.08 });
const flyer = (t0, to, H, angle, o = {}) => ({ type: 'jump', t0, to, H, angle, noBounce: !!o.noBounce, amp: o.amp ?? 0.17 });

function prepare(actor) {
  let c = actor.start, ang = 0;
  for (const ev of actor.events || []) {
    ev.fromC = c; ev.fromAng = ang;
    if (ev.type === 'glide') {
      ev.endC = ev.to; ev.endAng = ang; ev.impactT = ev.t0 + ev.dur; ev.impactAmp = ev.impact; ev.tail = 0.4;
    } else if (ev.type === 'chain') {
      const r = chainAt(c, ev.moves, ev.total);
      ev.endC = [r[0], r[1]]; ev.endAng = ang + r[2]; ev.impactT = ev.t0 + ev.dur; ev.impactAmp = ev.impact; ev.tail = 0.5;
    } else {
      ev.vy = -Math.sqrt(2 * G * ev.H); const dy = ev.to[1] - c[1];
      ev.T = (-ev.vy + Math.sqrt(ev.vy * ev.vy + 2 * G * dy)) / G;
      ev.vx = (ev.to[0] - c[0]) / ev.T; ev.vImp = ev.vy + G * ev.T;
      ev.endC = ev.to; ev.endAng = ang + ev.angle; ev.impactT = ev.t0 + ev.T; ev.impactAmp = ev.amp; ev.tail = bounceTime(ev.vImp);
    }
    c = ev.endC; ang = ev.endAng;
  }
}

function stateAt(actor, time) {
  let c = actor.start, ang = 0, sq = 0, dx = 0;
  for (const ev of actor.events || []) {
    if (time < ev.t0) break;
    if (ev.type === 'glide') {
      const p = Math.min(1, (time - ev.t0) / ev.dur), e = easings[ev.ease](p);
      if (p < 1) return fin([ev.fromC[0] + (ev.to[0] - ev.fromC[0]) * e, ev.fromC[1]], ev.fromAng, 0, 0, actor, time, ev);
      c = ev.endC; ang = ev.endAng;
    } else if (ev.type === 'chain') {
      const p = Math.min(1, (time - ev.t0) / ev.dur);
      if (p < 1) { const r = chainAt(ev.fromC, ev.moves, ev.total * easings[ev.ease](p)); return fin([r[0], r[1]], ev.fromAng + r[2], 0, 0, actor, time, ev); }
      c = ev.endC; ang = ev.endAng;
    } else {
      const u = time - ev.t0;
      if (u < ev.T) return fin([ev.fromC[0] + ev.vx * u, ev.fromC[1] + ev.vy * u + 0.5 * G * u * u], ev.fromAng + ev.angle * (u / ev.T), 0, 0, actor, time, ev);
      c = ev.noBounce ? [...ev.to] : [ev.to[0], bounce(u - ev.T, ev.vImp, ev.to[1])]; ang = ev.endAng;
    }
    sq = Math.max(sq, pulse(time - ev.impactT, ev.impactAmp));
  }
  return fin(c, ang, sq, dx, actor, time, null);
}
function fin(c, ang, sq, dx, actor, time) {
  for (const k of actor.kicks || []) {
    sq = Math.max(sq, pulse(time - k.t, k.sq || 0));
    dx += slide(time - k.t, k.dx || 0);
    ang += wobble(time - k.t, k.rot || 0);
  }
  return [c[0] + dx, c[1], ang, sq];
}


function scene() {
  const col3 = cell(3, 1), top = cell(1, 3);
  const tHop = 0.95, dHop = flightTime(col3, col3, 0.45);           // a little anticipation hop
  const tLeap = tHop + dHop, dLeap = flightTime(col3, top, 3.4);    // then a spinning leap onto the pair
  const land = tLeap + dLeap;
  const t4 = land + 0.95;                                           // the bottom block is whipped out
  const tDrop = t4 + 0.09, dDrop = flightTime(cell(1, 2), cell(1, 1), 0);
  const tHome = tDrop + dDrop + 0.35;
  const tCheer = tHome + 0.62;

  const S = { start: cell(1, 1), kicks: [
    { t: 0.85, sq: 0.10 },                                          // A lands on top
    { t: land, dx: -0.20, sq: 0.12 },                               // the leap lands: the pair slides and settles
    { t: land + 0.40, dx: -0.07, rot: 2.5 },                        // a playful wiggle
    { t: land + 0.62, dx: 0.07, rot: -2.5 },
  ], events: [glider(t4, cell(-1, 1), 0.36, { impact: 0.10 })] };
  const A = { start: cell(-1, 1), kicks: [
    { t: land, dx: 0.16, rot: 5, sq: 0.14 },
    { t: land + 0.40, dx: -0.09, rot: -3.5 },
    { t: land + 0.62, dx: 0.09, rot: 3.5 },
  ], events: [
    roller(0.25, [[-1, 1], [0, 1], [1, 2]]),
    flyer(tDrop, cell(1, 1), 0, 0, { amp: 0.22 }),
  ] };
  const B = { start: col3, kicks: [{ t: land + 0.40, dx: -0.11, rot: 4.5 }, { t: land + 0.62, dx: 0.11, rot: -4.5 }], events: [
    flyer(tHop, col3, 0.45, 0, { amp: 0.14 }),
    flyer(tLeap, top, 3.4, -360),
    flyer(tDrop, cell(1, 2), 0, 0, { amp: 0.12 }),
    roller(tHome, [[1, 2], [2, 1], [3, 1]], { dur: 0.6 }),
    flyer(tCheer, col3, 0.5, 0, { amp: 0.14 }),
  ] };
  return { ref: 1.5, actors: [S, A, B], end: tCheer + flightTime(col3, col3, 0.5) + 0.3 };
}

/** The keyframes as CSS text. The second half of the loop is the mirror image, so the
 *  other square takes its turn climbing. Squares are identical, so the swap is invisible.
 *  The build writes this into index.html, so the very first screen uses the same animation. */
export function loaderCss() {
  const sc = scene();
  sc.actors.forEach(prepare);
  const END = sc.end, total = END * 2, n = Math.ceil(total * FPS);
  let css = '';
  sc.actors.forEach((actor, i) => {
    const frames = [];
    for (let k = 0; k <= n; k++) {
      const time = Math.min(total, k / FPS);
      const mirrored = time >= END;
      let [cx, cy, ang, sq] = stateAt(actor, mirrored ? time - END : time);
      if (mirrored) { cx = 2 * sc.ref - cx; ang = -ang; }
      let sy = 1 - sq, sx = 1 + sq * 0.6;
      const cyAdj = cy + (1 - sy) * 0.5;
      if (Math.round(ang / 90) % 2 !== 0) [sx, sy] = [sy, sx];
      frames.push(`${(time / total * 100).toFixed(3)}%{transform:translate(calc(var(--size)*${(cx - sc.ref - 0.5).toFixed(3)}),calc(var(--size)*${(cyAdj + 0.5).toFixed(3)})) rotate(${ang.toFixed(2)}deg) scale(${(sx * SHRINK).toFixed(3)},${(sy * SHRINK).toFixed(3)})}`);
    }
    css += `@keyframes qload-${i}{${frames.join('')}}\n.qload span:nth-child(${i + 1}){animation-name:qload-${i};animation-duration:${total.toFixed(3)}s}\n`;
  });
  css += '@media (prefers-reduced-motion: reduce){.qload span{animation:none!important;transform:translate(calc(var(--size)*var(--rx,0)),0)}}';
  return css;
}

/** Fallback for dev servers that do not run the build step. */
export function ensureLoaderStyles() {
  if (typeof document === 'undefined' || document.getElementById('qload-css')) return;
  const style = document.createElement('style');
  style.id = 'qload-css';
  style.textContent = loaderCss();
  document.head.appendChild(style);
}
