import { useEffect, useRef, useState } from 'react';
import { connectSource } from '../api/client.js';

const SOURCES = {
  github: {
    name: 'GitHub',
    hint: 'Reads the documentation and spec files in a repository. A token is only needed for private repositories.',
    url: ['Repository link', 'https://github.com/owner/repo'],
    token: ['Personal access token (optional)', 'ghp_…'],
  },
  notion: {
    name: 'Notion',
    hint: 'Create an internal integration, share the page with it, and paste its token.',
    url: ['Page link', 'https://www.notion.so/Your-page-…'],
    token: ['Integration token', 'ntn_…'],
  },
  confluence: {
    name: 'Confluence',
    hint: 'Reads a page and its child pages. Use your Atlassian email and an API token.',
    url: ['Page link', 'https://your-site.atlassian.net/wiki/spaces/ENG/pages/123456/…'],
    email: ['Atlassian email', 'you@company.com'],
    token: ['API token', ''],
  },
  gdrive: {
    name: 'Google Drive',
    hint: 'Works with a single file or Google Doc shared as “Anyone with the link”. Folders and private files need Google sign-in, which Quely does not ask for.',
    url: ['Share link', 'https://docs.google.com/document/d/…'],
  },
};

const field = 'w-full rounded-[4px] border border-[#E8E8ED] bg-white px-3 py-2 text-[14px] text-[#1D1D1F] placeholder:text-[#86868B] outline-none focus:border-[#F36C21]';

export default function ConnectModal({ onClose, onConnected }) {
  const [kind, setKind] = useState('github');
  const [values, setValues] = useState({});
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState('');
  const first = useRef(null);
  const source = SOURCES[kind];

  useEffect(() => {
    const onKey = (e) => e.key === 'Escape' && !busy && onClose();
    window.addEventListener('keydown', onKey);
    return () => window.removeEventListener('keydown', onKey);
  }, [busy, onClose]);
  useEffect(() => first.current?.focus(), [kind]);

  async function submit(e) {
    e.preventDefault();
    setBusy(true);
    setError('');
    try {
      const result = await connectSource(kind, { url: values.url ?? '', token: values.token ?? '', email: values.email ?? '' });
      onConnected(result, source.name);
    } catch (err) {
      setError(err.message);
      setBusy(false);
    }
  }

  const set = (k) => (e) => setValues((v) => ({ ...v, [k]: e.target.value }));

  return (
    <div className="fixed inset-0 z-50 flex items-center justify-center p-4 bg-black/30" onMouseDown={(e) => e.target === e.currentTarget && !busy && onClose()}>
      <form
        onSubmit={submit}
        role="dialog"
        aria-modal="true"
        aria-label="Connect a source"
        className="w-full max-w-[520px] rounded-[6px] border border-[#E8E8ED] bg-white"
      >
        <div className="flex items-center justify-between px-5 py-3 border-b border-[#E8E8ED]">
          <h2 className="text-[15px] font-semibold">Connect a source</h2>
          <button type="button" onClick={onClose} disabled={busy} className="text-[13px] text-[#86868B] hover:text-[#1D1D1F]">Close</button>
        </div>
        <div className="px-5 pt-4 flex flex-wrap gap-1" role="tablist">
          {Object.entries(SOURCES).map(([key, s]) => (
            <button
              key={key}
              type="button"
              role="tab"
              aria-selected={kind === key}
              onClick={() => { setKind(key); setError(''); }}
              className={`px-2.5 py-1 rounded-[4px] border text-[13px] transition-colors ${kind === key ? 'border-[#F36C21] text-[#F36C21]' : 'border-[#E8E8ED] text-[#86868B] hover:text-[#1D1D1F]'}`}
            >
              {s.name}
            </button>
          ))}
        </div>
        <div className="px-5 py-4 space-y-3">
          <p className="text-[13px] leading-relaxed text-[#86868B]">{source.hint}</p>
          {['url', 'email', 'token'].filter((k) => source[k]).map((k, i) => (
            <label key={`${kind}-${k}`} className="block">
              <span className="block text-[12px] font-medium text-[#1D1D1F] mb-1">{source[k][0]}</span>
              <input
                ref={i === 0 ? first : null}
                type={k === 'token' ? 'password' : 'text'}
                value={values[k] ?? ''}
                onChange={set(k)}
                placeholder={source[k][1]}
                autoComplete="off"
                spellCheck={false}
                required={k === 'url' || k === 'email' || (k === 'token' && kind !== 'github')}
                className={field}
              />
            </label>
          ))}
          <p className="text-[12px] text-[#86868B]">Credentials are used for this one request. Quely does not store or log them.</p>
          {error && <p role="alert" className="text-[13px] text-[#B42318] break-words">{error}</p>}
        </div>
        <div className="flex justify-end gap-2 px-5 py-3 border-t border-[#E8E8ED]">
          <button type="button" onClick={onClose} disabled={busy} className="px-3 py-1.5 rounded-[4px] border border-[#E8E8ED] text-[13px] text-[#1D1D1F] hover:bg-[#F5F5F7]">Cancel</button>
          <button type="submit" disabled={busy} className="px-3 py-1.5 rounded-[4px] bg-[#F36C21] text-white text-[13px] font-medium hover:opacity-90 disabled:opacity-60">
            {busy ? 'Fetching…' : `Import from ${source.name}`}
          </button>
        </div>
      </form>
    </div>
  );
}
