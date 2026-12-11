import { useEffect, useMemo, useRef, useState } from 'react';
import { addComponent, addLink, createShare, editComponent, getComponent, removeComponent, removeLink } from '../api/client.js';
import { download, mapToJSON, mapToMermaid, mapToSVG, slug, svgToPng } from '../lib/exporters.js';
import { ComponentForm, LinkForm } from './MapEditor.jsx';
import { H, ORANGE, W, label, layout, route } from '../lib/layout.js';

function Dependencies({ title, items, nameOf, side, onSelect, onRemove }) {
  return (
    <div className="min-w-0">
      <div className="text-[11px] font-medium uppercase tracking-wider text-[#86868B] mb-2">{title}</div>
      {items.length === 0 && <p className="text-[13px] text-[#86868B]">None documented.</p>}
      <ul className="space-y-2">
        {items.map((edge) => (
          <li key={edge.id} className="rounded-[4px] border border-[#E8E8ED] bg-[#FFFFFF] p-2.5">
            <div className="flex items-center justify-between gap-2">
              <button type="button" onClick={() => onSelect(edge[side])} className="text-[13px] font-medium text-[#1D1D1F] hover:text-[#F36C21] text-left transition-colors">
                {nameOf(edge[side])}
              </button>
              <span className="flex items-center gap-2 flex-shrink-0">
                {edge.inferred && <span className="font-mono text-[10px] uppercase rounded-[4px] border border-dashed border-[#86868B] px-1 text-[#86868B]">inferred</span>}
                <span className="font-mono text-[11px] text-[#F36C21]">{label(edge.relationship)}</span>
              </span>
            </div>
            {edge.inferred && edge.rationale && <p className="mt-1 text-[12px] leading-relaxed text-[#1D1D1F]">Why: {edge.rationale}</p>}
            {edge.evidence && <p className="mt-1 text-[12px] leading-relaxed text-[#86868B]">“{edge.evidence}”</p>}
            <div className="mt-1 flex items-center justify-between gap-2">
              <p className="font-mono text-[11px] text-[#86868B] break-all">{edge.source_document ? `${edge.source_document} · ` : ''}{edge.lines}</p>
              {onRemove && <button type="button" onClick={() => onRemove(edge)} className="text-[11px] text-[#86868B] hover:text-[#B42318] shrink-0">Remove link</button>}
            </div>
          </li>
        ))}
      </ul>
    </div>
  );
}

export default function ArchitectureMap({ graph, selected, onSelect, documentCount, onChanged, readOnly = false }) {
  const [filter, setFilter] = useState('all');
  const [details, setDetails] = useState(null);
  const [error, setError] = useState('');
  const [showInferred, setShowInferred] = useState(true);
  const [editing, setEditing] = useState(null); // 'add' | 'edit' | 'link'
  const [exportOpen, setExportOpen] = useState(false);
  const [notice, setNotice] = useState('');
  const frame = useRef(null);
  const [frameWidth, setFrameWidth] = useState(0);
  useEffect(() => {
    const el = frame.current;
    if (!el || typeof ResizeObserver === 'undefined') return undefined;
    const watch = new ResizeObserver(() => setFrameWidth(el.clientWidth));
    watch.observe(el);
    setFrameWidth(el.clientWidth);
    return () => watch.disconnect();
  }, []);
  const hasInferred = graph.edges.some((e) => e.inferred);

  const flash = (text) => {
    setNotice(text);
    setTimeout(() => setNotice(''), 3500);
  };
  const changed = async (text) => {
    setEditing(null);
    await onChanged?.();
    if (text) flash(text);
  };

  const types = useMemo(() => [...new Set(graph.nodes.map((n) => n.type))].sort(), [graph.nodes]);
  const active = filter === 'all' || types.includes(filter) ? filter : 'all';
  const nodes = useMemo(
    () => (active === 'all' ? graph.nodes : graph.nodes.filter((n) => n.type === active)),
    [graph.nodes, active],
  );
  const edges = useMemo(() => {
    const ids = new Set(nodes.map((n) => n.id));
    return graph.edges.filter((e) => ids.has(e.source) && ids.has(e.target) && (showInferred || !e.inferred));
  }, [graph.edges, nodes, showInferred]);
  const { positions, width, height } = useMemo(() => layout(nodes, edges), [nodes, edges]);

  useEffect(() => {
    setDetails(null);
    setError('');
    if (!selected) return undefined;
    if (readOnly) {
      // A shared snapshot has no server session, so details come from the snapshot itself.
      setDetails({
        incoming: graph.edges.filter((e) => e.target === selected.id),
        outgoing: graph.edges.filter((e) => e.source === selected.id),
        impacted_if_down: [],
        references: [],
      });
      return undefined;
    }
    let current = true;
    getComponent(selected.id)
      .then((data) => current && setDetails(data))
      .catch((e) => current && setError(e.message));
    return () => { current = false; };
    setEditing(null);
  }, [selected, graph]);

  // Shrink a wide map to fit, but never below a readable size.
  const scale = frameWidth ? Math.min(1, Math.max(0.72, (frameWidth - 8) / width)) : 1;

  const nameOf = (id) => graph.nodes.find((n) => n.id === id)?.name ?? 'Unknown';
  const select = (id) => onSelect(graph.nodes.find((n) => n.id === id) ?? null);
  const isActive = (e) => selected && (e.source === selected.id || e.target === selected.id);
  const neighbours = new Set(edges.filter(isActive).flatMap((e) => [e.source, e.target]));

  const shown = { nodes: graph.nodes, edges: graph.edges.filter((e) => showInferred || !e.inferred) };
  async function exportAs(kind) {
    setExportOpen(false);
    const base = 'quely-architecture';
    try {
      if (kind === 'svg') download(`${base}.svg`, mapToSVG(shown), 'image/svg+xml');
      if (kind === 'png') download(`${base}.png`, await svgToPng(mapToSVG(shown)));
      if (kind === 'mermaid') download(`${base}.mmd`, mapToMermaid(shown));
      if (kind === 'json') download(`${base}.json`, mapToJSON(shown), 'application/json');
    } catch (e) {
      flash(e.message);
    }
  }
  async function share() {
    try {
      const { id, expires_in_days: days } = await createShare({ kind: 'map', graph: shown });
      const link = `${location.origin}/?share=${id}`;
      try { await navigator.clipboard.writeText(link); flash(`Link copied. It works for ${days} days.`); }
      catch { flash(link); }
    } catch (e) {
      flash(e.message);
    }
  }
  async function removeEdge(edge) {
    try {
      await removeLink(edge.id);
      await changed('Link removed.');
    } catch (e) {
      flash(e.message);
    }
  }

  return (
    <section aria-label="Architecture map" className="rounded-[6px] border border-[#E8E8ED] bg-[#FFFFFF] overflow-hidden">
      <div className="flex flex-wrap items-center justify-between gap-x-4 gap-y-2 px-4 py-2.5 border-b border-[#E8E8ED]">
        <div className="flex items-center gap-3 min-w-0">
          <span className="text-[13px] font-semibold text-[#1D1D1F]">Architecture map</span>
          <span className="font-mono text-[11px] text-[#86868B]">
            {documentCount} docs · {graph.nodes.length} components · {graph.edges.length} relationships
          </span>
        </div>
        <div className="flex flex-wrap items-center gap-1.5">
        {hasInferred && (
          <button type="button" onClick={() => setShowInferred((v) => !v)} aria-pressed={showInferred}
            title="Links the documents imply but do not state outright"
            className={`px-2 py-1 rounded-[4px] border border-dashed font-mono text-[11px] uppercase ${showInferred ? 'border-[#F36C21] text-[#F36C21]' : 'border-[#E8E8ED] text-[#86868B]'}`}>
            Inferred
          </button>
        )}
        {!readOnly && <button type="button" onClick={() => { onSelect(null); setEditing('add'); }} className="px-2 py-1 rounded-[4px] border border-[#E8E8ED] text-[12px] text-[#1D1D1F] hover:bg-[#F5F5F7]">+ Component</button>}
        <div className="relative">
          <button type="button" onClick={() => setExportOpen((o) => !o)} aria-expanded={exportOpen} className="px-2 py-1 rounded-[4px] border border-[#E8E8ED] text-[12px] text-[#1D1D1F] hover:bg-[#F5F5F7]">Export</button>
          {exportOpen && (
            <div className="absolute right-0 mt-1 z-20 w-36 rounded-[4px] border border-[#E8E8ED] bg-white py-1 text-[12px]">
              {[['svg', 'SVG image'], ['png', 'PNG image'], ['mermaid', 'Mermaid diagram'], ['json', 'JSON data']].map(([k, t]) => (
                <button key={k} type="button" onClick={() => exportAs(k)} className="block w-full text-left px-3 py-1.5 hover:bg-[#F5F5F7]">{t}</button>
              ))}
            </div>
          )}
        </div>
        {!readOnly && <button type="button" onClick={share} className="px-2 py-1 rounded-[4px] border border-[#E8E8ED] text-[12px] text-[#0066cc] hover:bg-[#F5F5F7]">Share</button>}
        </div>
        <div className="basis-full flex flex-wrap items-center gap-1" role="group" aria-label="Filter by type">
          {['all', ...types].map((type) => (
            <button
              key={type}
              type="button"
              onClick={() => setFilter(type)}
              aria-pressed={active === type}
              className={`px-2 py-1 rounded-[4px] border font-mono text-[11px] uppercase transition-colors ${
                active === type
                  ? 'border-[#F36C21] text-[#F36C21] bg-[#FFFFFF]'
                  : 'border-[#E8E8ED] text-[#86868B] hover:text-[#1D1D1F] bg-[#FFFFFF]'
              }`}
            >
              {type}
            </button>
          ))}
        </div>
        {notice && <p role="status" className="basis-full text-[12px] text-[#86868B] break-all">{notice}</p>}
      </div>

      <div className="grid grid-cols-1 lg:grid-cols-12">
        <div className="lg:col-span-7 min-w-0 bg-[#FAFAFA]">
          <div ref={frame} className="overflow-auto max-h-[480px]">
            <svg width={width * scale} height={(height + 30) * scale} viewBox={`0 0 ${width} ${height + 30}`} className="block mx-auto">
              <defs>
                {[['arrow', '#C7C7CC'], ['arrow-active', ORANGE]].map(([id, color]) => (
                  <marker key={id} id={id} viewBox="0 0 10 10" refX="9" refY="5" markerWidth="7" markerHeight="7" orient="auto-start-reverse">
                    <path d="M0,0 L10,5 L0,10 z" fill={color} />
                  </marker>
                ))}
              </defs>
              {[...edges].sort((a, b) => Boolean(isActive(a)) - Boolean(isActive(b))).map((edge) => {
                const a = positions.get(edge.source);
                const b = positions.get(edge.target);
                if (!a || !b) return null;
                const path = route(a, b);
                const on = isActive(edge);
                return (
                  <g key={edge.id} opacity={selected && !on ? 0.3 : 1}>
                    <path d={path.d} fill="none" stroke={on ? ORANGE : '#C7C7CC'} strokeWidth={on ? 1.5 : 1} strokeDasharray={edge.inferred ? '5 4' : undefined} markerEnd={`url(#${on ? 'arrow-active' : 'arrow'})`}>
                      <title>{`${nameOf(edge.source)} ${label(edge.relationship)} ${nameOf(edge.target)}`}</title>
                    </path>
                    {(on || (!selected && edges.length <= 18)) && (
                      <text x={path.x} y={path.y - 5} textAnchor="middle" fontSize="10.5" fill={on ? ORANGE : '#86868B'} stroke="#FAFAFA" strokeWidth="4" paintOrder="stroke" className="font-mono">
                        {label(edge.relationship)}
                      </text>
                    )}
                  </g>
                );
              })}
              {nodes.map((node) => {
                const p = positions.get(node.id);
                const chosen = selected?.id === node.id;
                const near = neighbours.has(node.id);
                return (
                  <foreignObject key={node.id} x={p.x} y={p.y} width={W} height={H} opacity={selected && !chosen && !near ? 0.45 : 1}>
                    <button
                      type="button"
                      onClick={() => onSelect(chosen ? null : node)}
                      aria-pressed={chosen}
                      title={node.name}
                      className={`w-full h-full rounded-[6px] border bg-[#FFFFFF] px-3 text-left transition-colors ${
                        chosen ? 'border-[#F36C21]' : near ? 'border-[#F36C21]/60' : 'border-[#E8E8ED] hover:border-[#86868B]'
                      }`}
                    >
                      <span className="block truncate text-[13px] font-medium leading-5 text-[#1D1D1F]">{node.name}</span>
                      <span className="block font-mono text-[10px] uppercase text-[#86868B]">{node.type}</span>
                    </button>
                  </foreignObject>
                );
              })}
            </svg>
          </div>
          <div className="px-4 py-2 border-t border-[#E8E8ED] text-[12px] text-[#86868B]">
            Click any node to inspect what uses it and what it uses.
          </div>
        </div>

        <aside className="lg:col-span-5 min-w-0 border-t lg:border-t-0 lg:border-l border-[#E8E8ED] p-4 space-y-4">
          {!selected && editing === 'add' && (
            <ComponentForm
              onCancel={() => setEditing(null)}
              onSubmit={async (v) => { await addComponent(v); await changed('Component added.'); }}
            />
          )}
          {!selected && editing !== 'add' && (
            <p className="text-[13px] leading-relaxed text-[#86868B]">
              Select a component to see its dependencies, the evidence behind each link, and to ask questions scoped to it.
            </p>
          )}
          {selected && (
            <>
              <div>
                <div className="flex items-center gap-2">
                  <h2 className="text-[15px] font-semibold text-[#1D1D1F]">{selected.name}</h2>
                  <span className="font-mono text-[10px] uppercase rounded-[4px] border border-[#E8E8ED] px-1.5 py-0.5 text-[#86868B]">{selected.type}</span>
                </div>
                {selected.description && <p className="mt-1 text-[13px] leading-relaxed text-[#86868B]">{selected.description}</p>}
                {!readOnly && !editing && (
                  <div className="mt-2 flex gap-2">
                    <button type="button" onClick={() => setEditing('edit')} className="px-2 py-1 rounded-[4px] border border-[#E8E8ED] text-[12px] hover:bg-[#F5F5F7]">Edit</button>
                    <button type="button" onClick={() => setEditing('link')} className="px-2 py-1 rounded-[4px] border border-[#E8E8ED] text-[12px] hover:bg-[#F5F5F7]">Add link</button>
                  </div>
                )}
              </div>
              {editing === 'edit' && (
                <ComponentForm
                  initial={selected}
                  onCancel={() => setEditing(null)}
                  onSubmit={async (v) => { await editComponent(selected.id, v); await changed('Saved.'); }}
                  onDelete={async () => { await removeComponent(selected.id); onSelect(null); await changed('Component deleted.'); }}
                />
              )}
              {editing === 'link' && (
                <LinkForm
                  selected={selected}
                  nodes={graph.nodes}
                  onCancel={() => setEditing(null)}
                  onSubmit={async (v) => { await addLink(v); await changed('Link added.'); }}
                />
              )}
              {error && <p role="alert" className="text-[13px] text-[#B42318]">{error}</p>}
              {!details && !error && <p className="text-[13px] text-[#86868B]">Loading details…</p>}
              {details && (
                <>
                  {details.impacted_if_down.length > 0 && (
                    <div className="rounded-[4px] border border-[#E8E8ED] bg-[#FAFAFA] p-3">
                      <div className="text-[11px] font-medium uppercase tracking-wider text-[#F36C21] mb-1">Failure impact · inferred</div>
                      <p className="text-[13px] leading-snug text-[#1D1D1F]">
                        If {selected.name} fails, these may be affected: {details.impacted_if_down.map((c) => c.name).join(', ')}.
                      </p>
                    </div>
                  )}
                  <Dependencies title="Upstream · uses this" items={details.incoming} side="source" nameOf={nameOf} onSelect={select} onRemove={readOnly ? null : removeEdge} />
                  <Dependencies title="Downstream · this uses" items={details.outgoing} side="target" nameOf={nameOf} onSelect={select} onRemove={readOnly ? null : removeEdge} />
                  {details.references.length > 0 && (
                    <div>
                      <div className="text-[11px] font-medium uppercase tracking-wider text-[#86868B] mb-2">Source references</div>
                      <div className="space-y-1.5">
                        {details.references.map((r) => (
                          <details key={r.chunk_id} className="rounded-[4px] border border-[#E8E8ED] bg-[#FFFFFF] text-[12px]">
                            <summary className="cursor-pointer select-none px-2.5 py-2 font-mono text-[#1D1D1F] break-all">
                              {r.document} · {r.page ? `p. ${r.page}` : `L${r.line_start}–L${r.line_end}`}
                            </summary>
                            <pre className="m-0 mx-2.5 mb-2.5 p-2.5 whitespace-pre-wrap break-words rounded-[4px] bg-[#FAFAFA] border border-[#E8E8ED] font-mono text-[12px] leading-relaxed text-[#1D1D1F]">{r.snippet}</pre>
                          </details>
                        ))}
                      </div>
                    </div>
                  )}
                </>
              )}
            </>
          )}
        </aside>
      </div>
    </section>
  );
}
