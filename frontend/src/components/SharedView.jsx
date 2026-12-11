import { useEffect, useState } from 'react';
import { getShare } from '../api/client.js';
import AnswerView from './AnswerView.jsx';
import ArchitectureMap from './ArchitectureMap.jsx';
import CodeBlock from './CodeBlock.jsx';
import SourceCards from './SourceCards.jsx';

export default function SharedView({ id }) {
  const [data, setData] = useState(null);
  const [error, setError] = useState('');
  const [selected, setSelected] = useState(null);
  const [highlighted, setHighlighted] = useState(null);
  useEffect(() => {
    getShare(id).then(setData).catch((e) => setError(e.message));
  }, [id]);

  const cite = (n) => {
    document.getElementById(`source-shared-${n}`)?.scrollIntoView({ behavior: 'smooth', block: 'nearest' });
    setHighlighted(n);
  };

  return (
    <div className="space-y-6">
      <p className="text-[13px] text-[#86868B]">A read-only snapshot shared from Quely.</p>
      {error && <p role="alert" className="text-[14px] text-[#B42318]">{error}</p>}
      {!data && !error && <p className="text-[13px] text-[#86868B]">Loading…</p>}
      {data?.kind === 'map' && (
        <ArchitectureMap graph={data.graph} selected={selected} onSelect={setSelected} documentCount={data.documentCount ?? 0} readOnly />
      )}
      {data?.kind === 'answer' && (
        <div className="space-y-6">
          {data.query && <h1 className="text-[22px] font-semibold tracking-tight">{data.query}</h1>}
          <AnswerView response={data.response} onCite={cite} />
          {data.response.code_block && <CodeBlock {...data.response.code_block} />}
          <SourceCards sources={data.response.sources} turnId="shared" highlighted={highlighted} />
        </div>
      )}
      <a href="/" className="inline-block text-[13px] text-[#0066cc] hover:opacity-80">Open Quely and try it on your own documents →</a>
    </div>
  );
}
