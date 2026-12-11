import { H, W, label, layout, route } from './layout.js';

const strip = (text) => String(text ?? '').replace(/\*\*(.+?)\*\*/g, '$1');

// ---------- answers ----------
export function answerToMarkdown(query, response) {
  const out = [];
  if (query) out.push(`# ${query}`, '');
  const cite = (c) => (c?.length ? ` ${c.map((n) => `[${n}]`).join('')}` : '');
  out.push(`${response.summary.text}${cite(response.summary.cites)}`, '');
  for (const s of response.sections) {
    if (s.title) out.push(`## ${s.title}`, '');
    s.items.forEach((item, i) => out.push(`${s.style === 'steps' ? `${i + 1}.` : '-'} ${item.text}${cite(item.cites)}`));
    out.push('');
  }
  for (const t of response.tables) {
    if (t.title) out.push(`## ${t.title}`, '');
    out.push(`| ${t.columns.join(' | ')} |`, `| ${t.columns.map(() => '---').join(' | ')} |`);
    t.rows.forEach((r) => out.push(`| ${r.map((c) => String(c).replaceAll('|', '\\|')).join(' | ')} |`));
    out.push('');
  }
  if (response.code_block) out.push('```' + response.code_block.language, response.code_block.code, '```', '');
  if (response.sources.length) {
    out.push('## Sources', '');
    response.sources.forEach((s) => out.push(`${s.id}. \`${s.file}\` · ${s.lines}`));
  }
  return out.join('\n').trim() + '\n';
}

// ---------- maps ----------
const ids = (nodes) => new Map(nodes.map((n, i) => [n.id, `n${i + 1}`]));
const esc = (text) => String(text).replace(/[&<>"']/g, (c) => ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' })[c]);

export function mapToMermaid(graph) {
  const key = ids(graph.nodes);
  const lines = ['flowchart LR'];
  const shape = { database: ['[(', ')]'], queue: ['>', ']'], external: ['([', '])'], api: ['{{', '}}'] };
  for (const n of graph.nodes) {
    const [open, close] = shape[n.type] ?? ['[', ']'];
    lines.push(`  ${key.get(n.id)}${open}"${n.name.replaceAll('"', "'")}"${close}`);
  }
  for (const e of graph.edges) {
    if (!key.has(e.source) || !key.has(e.target)) continue;
    const arrow = e.inferred ? '-.->' : '-->';
    lines.push(`  ${key.get(e.source)} ${arrow}|${label(e.relationship)}| ${key.get(e.target)}`);
  }
  return lines.join('\n') + '\n';
}

export function mapToJSON(graph) {
  return JSON.stringify(
    {
      components: graph.nodes.map(({ id, name, type, description, origin }) => ({ id, name, type, description, origin })),
      relationships: graph.edges.map((e) => ({
        source: e.source, target: e.target, relationship: e.relationship, inferred: Boolean(e.inferred),
        rationale: e.rationale || undefined, evidence: e.evidence || undefined,
        document: e.source_document || undefined, lines: e.lines || undefined,
      })),
    },
    null,
    2,
  );
}

// A standalone SVG (no foreignObject, so it also draws to a canvas).
export function mapToSVG(graph) {
  const { positions, width, height } = layout(graph.nodes, graph.edges);
  const parts = [
    `<svg xmlns="http://www.w3.org/2000/svg" width="${width}" height="${height + 30}" viewBox="0 0 ${width} ${height + 30}" font-family="Inter, Arial, sans-serif">`,
    '<rect width="100%" height="100%" fill="#FFFFFF"/>',
    '<defs><marker id="a" viewBox="0 0 10 10" refX="9" refY="5" markerWidth="7" markerHeight="7" orient="auto-start-reverse"><path d="M0,0 L10,5 L0,10 z" fill="#86868B"/></marker></defs>',
  ];
  for (const e of graph.edges) {
    const a = positions.get(e.source), b = positions.get(e.target);
    if (!a || !b) continue;
    const p = route(a, b);
    parts.push(`<path d="${p.d}" fill="none" stroke="#86868B" stroke-width="1"${e.inferred ? ' stroke-dasharray="4 3"' : ''} marker-end="url(#a)"/>`);
    parts.push(`<text x="${p.x}" y="${p.y - 5}" text-anchor="middle" font-size="10" fill="#86868B">${esc(label(e.relationship))}</text>`);
  }
  for (const n of graph.nodes) {
    const p = positions.get(n.id);
    if (!p) continue;
    parts.push(
      `<rect x="${p.x}" y="${p.y}" width="${W}" height="${H}" rx="6" fill="#FFFFFF" stroke="#E8E8ED"/>`,
      `<text x="${p.x + 12}" y="${p.y + 23}" font-size="13" font-weight="600" fill="#1D1D1F">${esc(n.name.length > 20 ? `${n.name.slice(0, 19)}…` : n.name)}</text>`,
      `<text x="${p.x + 12}" y="${p.y + 40}" font-size="10" fill="#86868B">${esc(n.type.toUpperCase())}</text>`,
    );
  }
  parts.push('</svg>');
  return parts.join('\n');
}

// ---------- files ----------
export function download(filename, content, type = 'text/plain') {
  const blob = content instanceof Blob ? content : new Blob([content], { type: `${type};charset=utf-8` });
  const url = URL.createObjectURL(blob);
  const a = Object.assign(document.createElement('a'), { href: url, download: filename });
  document.body.append(a);
  a.click();
  a.remove();
  setTimeout(() => URL.revokeObjectURL(url), 1000);
}

export async function svgToPng(svg, scale = 2) {
  const url = URL.createObjectURL(new Blob([svg], { type: 'image/svg+xml' }));
  try {
    const image = await new Promise((resolve, reject) => {
      const img = new Image();
      img.onload = () => resolve(img);
      img.onerror = () => reject(new Error('Could not draw the map as an image.'));
      img.src = url;
    });
    const canvas = Object.assign(document.createElement('canvas'), { width: image.width * scale, height: image.height * scale });
    canvas.getContext('2d').drawImage(image, 0, 0, canvas.width, canvas.height);
    return await new Promise((resolve, reject) => canvas.toBlob((b) => (b ? resolve(b) : reject(new Error('Export failed'))), 'image/png'));
  } finally {
    URL.revokeObjectURL(url);
  }
}

export const slug = (text) => String(text).toLowerCase().replace(/[^a-z0-9]+/g, '-').replace(/^-|-$/g, '').slice(0, 40) || 'quely';
export { strip };
