import { useState } from 'react';

export const TYPES = ['service', 'api', 'database', 'queue', 'external', 'component'];
export const KINDS = ['calls', 'reads_from', 'writes_to', 'authenticates_with', 'publishes_to', 'subscribes_to', 'depends_on'];
const input = 'w-full rounded-[4px] border border-[#E8E8ED] bg-white px-2.5 py-1.5 text-[13px] text-[#1D1D1F] outline-none focus:border-[#F36C21]';
const btn = 'px-2.5 py-1 rounded-[4px] border border-[#E8E8ED] text-[12px] text-[#1D1D1F] hover:bg-[#F5F5F7]';
const primary = 'px-2.5 py-1 rounded-[4px] bg-[#F36C21] text-white text-[12px] font-medium hover:opacity-90 disabled:opacity-60';

export function ComponentForm({ initial, onSubmit, onCancel, onDelete }) {
  const [name, setName] = useState(initial?.name ?? '');
  const [type, setType] = useState(initial?.type ?? 'service');
  const [note, setNote] = useState(initial?.description ?? '');
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState('');
  const [sure, setSure] = useState(false);

  async function run(fn) {
    setBusy(true);
    setError('');
    try {
      await fn();
    } catch (e) {
      setError(e.message);
      setBusy(false);
    }
  }

  return (
    <form
      onSubmit={(e) => { e.preventDefault(); run(() => onSubmit({ name, type, note })); }}
      className="rounded-[4px] border border-[#E8E8ED] bg-[#FAFAFA] p-3 space-y-2"
    >
      <label className="block text-[12px] font-medium">Name
        <input className={`${input} mt-1`} value={name} onChange={(e) => setName(e.target.value)} maxLength={80} required autoFocus />
      </label>
      <label className="block text-[12px] font-medium">Type
        <select className={`${input} mt-1`} value={type} onChange={(e) => setType(e.target.value)}>
          {TYPES.map((t) => <option key={t}>{t}</option>)}
        </select>
      </label>
      <label className="block text-[12px] font-medium">Note
        <textarea className={`${input} mt-1 resize-none`} rows={2} maxLength={400} value={note} onChange={(e) => setNote(e.target.value)} />
      </label>
      {error && <p role="alert" className="text-[12px] text-[#B42318]">{error}</p>}
      <div className="flex items-center justify-between gap-2">
        <div className="flex gap-2">
          <button type="submit" disabled={busy} className={primary}>{initial ? 'Save' : 'Add component'}</button>
          <button type="button" onClick={onCancel} className={btn}>Cancel</button>
        </div>
        {initial && onDelete && (sure ? (
          <span className="flex gap-2 text-[12px]">
            <button type="button" disabled={busy} onClick={() => run(onDelete)} className="text-[#B42318]">Delete it</button>
            <button type="button" onClick={() => setSure(false)} className="text-[#86868B]">Keep</button>
          </span>
        ) : (
          <button type="button" onClick={() => setSure(true)} className="text-[12px] text-[#86868B] hover:text-[#B42318]">Delete</button>
        ))}
      </div>
    </form>
  );
}

export function LinkForm({ selected, nodes, onSubmit, onCancel }) {
  const others = nodes.filter((n) => n.id !== selected.id);
  const [other, setOther] = useState(others[0]?.id ?? '');
  const [kind, setKind] = useState('calls');
  const [outgoing, setOutgoing] = useState(true);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState('');

  async function submit(e) {
    e.preventDefault();
    setBusy(true);
    setError('');
    try {
      await onSubmit({ source: outgoing ? selected.id : other, target: outgoing ? other : selected.id, relationship: kind });
    } catch (err) {
      setError(err.message);
      setBusy(false);
    }
  }

  return (
    <form onSubmit={submit} className="rounded-[4px] border border-[#E8E8ED] bg-[#FAFAFA] p-3 space-y-2">
      <div className="flex gap-1" role="group" aria-label="Direction">
        {[[true, `${selected.name} →`], [false, `→ ${selected.name}`]].map(([value, text]) => (
          <button key={String(value)} type="button" aria-pressed={outgoing === value} onClick={() => setOutgoing(value)}
            className={`${btn} flex-1 truncate ${outgoing === value ? '!border-[#F36C21] text-[#F36C21]' : ''}`}>{text}</button>
        ))}
      </div>
      <select className={input} value={kind} onChange={(e) => setKind(e.target.value)} aria-label="Relationship">
        {KINDS.map((k) => <option key={k} value={k}>{k.replaceAll('_', ' ')}</option>)}
      </select>
      <select className={input} value={other} onChange={(e) => setOther(e.target.value)} aria-label="Other component">
        {others.map((n) => <option key={n.id} value={n.id}>{n.name}</option>)}
      </select>
      {error && <p role="alert" className="text-[12px] text-[#B42318]">{error}</p>}
      <div className="flex gap-2">
        <button type="submit" disabled={busy || !other} className={primary}>Add link</button>
        <button type="button" onClick={onCancel} className={btn}>Cancel</button>
      </div>
    </form>
  );
}
