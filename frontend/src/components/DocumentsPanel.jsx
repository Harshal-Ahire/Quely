import { useState } from 'react';

const STATUS = {
  ready: ['Ready', 'text-[#1D1D1F]'],
  processing: ['Processing', 'text-[#F36C21]'],
  queued: ['Queued', 'text-[#86868B]'],
  failed: ['Failed', 'text-[#B42318]'],
};

export default function DocumentsPanel({ documents, onRemove }) {
  const [open, setOpen] = useState(false);
  const [confirm, setConfirm] = useState(null);
  if (!documents.length) return null;
  const updated = documents.filter((d) => d.version > 1).length;

  return (
    <section aria-label="Documents" className="rounded-[6px] border border-[#E8E8ED] bg-white">
      <button
        type="button"
        onClick={() => setOpen((o) => !o)}
        aria-expanded={open}
        className="w-full flex items-center justify-between gap-3 px-4 py-2.5 text-left"
      >
        <span className="text-[13px] font-semibold text-[#1D1D1F]">
          Documents <span className="font-mono text-[11px] font-normal text-[#86868B]">{documents.length}{updated ? ` · ${updated} updated` : ''}</span>
        </span>
        <span className="text-[12px] text-[#86868B]">{open ? 'Hide' : 'Show'}</span>
      </button>
      {open && (
        <ul className="border-t border-[#E8E8ED] divide-y divide-[#E8E8ED]">
          {documents.map((d) => {
            const [text, color] = STATUS[d.status] ?? STATUS.queued;
            return (
              <li key={d.id} className="px-4 py-2.5 flex items-start justify-between gap-3">
                <div className="min-w-0">
                  <div className="flex items-center gap-2 min-w-0">
                    <span className="font-mono text-[12px] text-[#1D1D1F] truncate" title={d.name}>{d.name}</span>
                    {d.version > 1 && <span className="font-mono text-[10px] rounded-[4px] border border-[#E8E8ED] px-1 text-[#86868B]">v{d.version}</span>}
                    {d.origin && !['upload'].includes(d.origin) && <span className="font-mono text-[10px] uppercase text-[#86868B]">{d.origin}</span>}
                  </div>
                  {d.change_note && <p className="mt-0.5 text-[12px] text-[#86868B]">{d.change_note}</p>}
                  {d.error && <p className={`mt-0.5 text-[12px] break-words ${d.status === 'failed' ? 'text-[#B42318]' : 'text-[#86868B]'}`}>{d.error}</p>}
                </div>
                <div className="flex items-center gap-3 shrink-0">
                  <span className={`text-[12px] ${color}`}>{text}</span>
                  {confirm === d.id ? (
                    <span className="flex gap-2 text-[12px]">
                      <button type="button" onClick={() => { setConfirm(null); onRemove(d); }} className="text-[#B42318] hover:opacity-80">Remove</button>
                      <button type="button" onClick={() => setConfirm(null)} className="text-[#86868B] hover:text-[#1D1D1F]">Keep</button>
                    </span>
                  ) : (
                    <button type="button" onClick={() => setConfirm(d.id)} className="text-[12px] text-[#86868B] hover:text-[#B42318]" aria-label={`Remove ${d.name}`}>Remove</button>
                  )}
                </div>
              </li>
            );
          })}
        </ul>
      )}
    </section>
  );
}
