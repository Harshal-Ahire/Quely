export const W = 150;
export const H = 54;
const GAP_X = 72;
const GAP_Y = 26;
const PAD = 28;
export const ORANGE = '#F36C21';

export const label = (kind) => kind.replaceAll('_', ' ');

// Callers sit left of what they depend on. Back edges of cycles are ignored for ranking.
export function layout(nodes, edges) {
  const out = new Map(nodes.map((n) => [n.id, []]));
  edges.forEach((e) => out.get(e.source)?.push(e.target));
  const incoming = new Set(edges.map((e) => e.target));
  const state = new Map();
  const forward = [];
  const order = [];
  const visit = (id) => {
    state.set(id, 'open');
    for (const next of out.get(id) ?? []) {
      if (state.get(next) === 'open' || !out.has(next)) continue;
      forward.push([id, next]);
      if (!state.has(next)) visit(next);
    }
    state.set(id, 'done');
    order.unshift(id);
  };
  [...nodes.filter((n) => !incoming.has(n.id)), ...nodes].forEach((n) => !state.has(n.id) && visit(n.id));

  const rank = new Map(nodes.map((n) => [n.id, 0]));
  order.forEach((id) =>
    forward.filter(([a]) => a === id).forEach(([, b]) => rank.set(b, Math.max(rank.get(b), rank.get(id) + 1))),
  );

  const linked = new Set(edges.flatMap((e) => [e.source, e.target]));
  const columns = [];
  nodes.filter((n) => linked.has(n.id)).forEach((n) => (columns[rank.get(n.id)] ??= []).push(n));
  const loose = nodes.filter((n) => !linked.has(n.id));
  const filled = columns.filter(Boolean);
  for (let i = 0; i < loose.length; i += 8) filled.push(loose.slice(i, i + 8));

  const rows = Math.max(1, ...filled.map((c) => c.length));
  const height = PAD * 2 + rows * H + (rows - 1) * GAP_Y;
  const positions = new Map();
  filled.forEach((column, x) => {
    const top = (height - (column.length * H + (column.length - 1) * GAP_Y)) / 2;
    column.forEach((node, y) => positions.set(node.id, { x: PAD + x * (W + GAP_X), y: top + y * (H + GAP_Y) }));
  });
  const width = PAD * 2 + filled.length * W + Math.max(0, filled.length - 1) * GAP_X;
  return { positions, width, height };
}

export function route(a, b) {
  if (b.x > a.x) {
    const x1 = a.x + W, y1 = a.y + H / 2, x2 = b.x, y2 = b.y + H / 2;
    const bend = (x2 - x1) / 2;
    return { d: `M${x1},${y1} C${x1 + bend},${y1} ${x2 - bend},${y2} ${x2},${y2}`, x: (x1 + x2) / 2, y: (y1 + y2) / 2 };
  }
  // Same column or backwards: loop underneath.
  const x1 = a.x + W / 2, y1 = a.y + H, x2 = b.x + W / 2 + 16, y2 = b.y + H;
  const low = Math.max(y1, y2) + 40;
  return { d: `M${x1},${y1} C${x1},${low} ${x2},${low} ${x2},${y2}`, x: (x1 + x2) / 2, y: low - 12 };
}
