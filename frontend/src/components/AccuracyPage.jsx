import { useEffect, useState } from 'react';
import { getEval } from '../api/client.js';

const LABEL = { factual: 'Facts', flow: 'How things flow', impact: 'What breaks', informal: 'Informal notes', negative: 'Not in the docs' };

export default function AccuracyPage({ onBack }) {
  const [data, setData] = useState(null);
  const [error, setError] = useState('');
  useEffect(() => {
    getEval().then(setData).catch((e) => setError(e.message));
  }, []);

  return (
    <div className="space-y-6">
      <button type="button" onClick={onBack} className="text-[13px] text-[#0066cc] hover:opacity-80">← Back to Quely</button>
      <div>
        <h1 className="text-[28px] font-bold tracking-tight">Accuracy</h1>
        <p className="mt-2 max-w-[640px] text-[15px] leading-relaxed text-[#86868B]">
          A fixed set of questions with known answers is run against the sample documents. An answer passes only when it
          contains the expected facts <em>and</em> cites the right document. Questions the documents cannot answer pass only
          when Quely says so instead of guessing. Scoring is plain keyword matching, so no model grades itself.
        </p>
      </div>
      {error && <p role="alert" className="text-[13px] text-[#B42318]">{error}</p>}
      {data && !data.ran && (
        <div className="rounded-[6px] border border-[#E8E8ED] bg-white p-5">
          <p className="text-[15px] font-medium">Not run yet.</p>
          <p className="mt-1 text-[13px] text-[#86868B]">
            {data.questions} questions are ready. Run <code className="font-mono">python -m eval.run_eval</code> in the backend to
            produce a real score; it will appear here. No number is shown until then.
          </p>
        </div>
      )}
      {data?.ran && (
        <>
          <div className="grid gap-4 sm:grid-cols-3">
            {[[`${data.score}%`, 'Answered correctly'], [`${data.right_source}%`, 'Cited the right source'], [`${data.passed}/${data.questions}`, 'Questions passed']].map(([big, small]) => (
              <div key={small} className="rounded-[6px] border border-[#E8E8ED] bg-white p-4">
                <div className="text-[28px] font-bold text-[#F36C21]">{big}</div>
                <div className="text-[13px] text-[#86868B]">{small}</div>
              </div>
            ))}
          </div>
          <p className="font-mono text-[11px] text-[#86868B]">
            Run {new Date(data.ran_at).toLocaleString()} · model {data.model} · {data.documents.length} sample documents
          </p>
          <div className="flex flex-wrap gap-2">
            {Object.entries(data.by_type).map(([k, v]) => (
              <span key={k} className="rounded-[4px] border border-[#E8E8ED] bg-white px-2 py-1 text-[12px]">{LABEL[k] ?? k}: {v.passed}/{v.total}</span>
            ))}
          </div>
          <ul className="rounded-[6px] border border-[#E8E8ED] bg-white divide-y divide-[#E8E8ED]">
            {data.results.map((r) => (
              <li key={r.id} className="px-4 py-3">
                <div className="flex items-start gap-3">
                  <span className={`mt-0.5 font-mono text-[11px] font-semibold ${r.passed ? 'text-[#1D1D1F]' : 'text-[#B42318]'}`}>{r.passed ? 'PASS' : 'FAIL'}</span>
                  <div className="min-w-0">
                    <p className="text-[14px] text-[#1D1D1F]">{r.question}</p>
                    {!r.passed && r.note && <p className="mt-0.5 text-[12px] text-[#B42318] break-words">{r.note}</p>}
                  </div>
                </div>
              </li>
            ))}
          </ul>
        </>
      )}
    </div>
  );
}
