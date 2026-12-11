import { useEffect, useRef, useState } from 'react';
import { createShare } from '../api/client.js';
import { answerToMarkdown, download, slug } from '../lib/exporters.js';
import { partialToResponse } from '../lib/sse.js';
import CodeBlock from './CodeBlock.jsx';
import { Paperclip } from './Icons.jsx';
import AnswerView from './AnswerView.jsx';
import Loader from './Loader.jsx';
import Markdown from './Markdown.jsx';
import SourceCards from './SourceCards.jsx';
import Wordmark from './Wordmark.jsx';
import { useRotating, wordsFor } from './statusWords.js';

function Progress({ turn }) {
  const word = useRotating(wordsFor(turn.phase, turn.query));
  const { done, total } = turn.progress || {};
  return (
    <p key={word} className="status-fade text-[13px] text-[#86868B]">
      {word}…{turn.phase === 'processing' && total ? ` ${done}/${total}` : ''}
    </p>
  );
}

// A thin vertical caret sits right after the last character written so far.
function StreamingAnswer({ partial, onCite }) {
  const box = useRef(null);
  useEffect(() => {
    const root = box.current;
    if (!root) return undefined;
    const caret = document.createElement('span');
    caret.className = 'stream-caret';
    caret.setAttribute('aria-hidden', 'true');
    const walker = document.createTreeWalker(root, NodeFilter.SHOW_TEXT);
    let last = null;
    while (walker.nextNode()) if (walker.currentNode.nodeValue.trim()) last = walker.currentNode;
    if (last) last.parentNode.insertBefore(caret, last.nextSibling);
    else root.append(caret);
    return () => caret.remove();
  });
  return (
    <div ref={box} className="space-y-6" data-streaming>
      <AnswerView response={partialToResponse(partial)} onCite={onCite} />
    </div>
  );
}

function AnswerActions({ turn }) {
  const [note, setNote] = useState('');
  const say = (text) => { setNote(text); setTimeout(() => setNote(''), 3500); };
  const markdown = () => answerToMarkdown(turn.query, turn.response);
  async function copy() {
    try { await navigator.clipboard.writeText(markdown()); say('Copied as Markdown'); } catch { say('Copy is not available here'); }
  }
  async function share() {
    try {
      const { id, expires_in_days: days } = await createShare({ kind: 'answer', query: turn.query, response: turn.response });
      const link = `${location.origin}/?share=${id}`;
      try { await navigator.clipboard.writeText(link); say(`Link copied. It works for ${days} days.`); } catch { say(link); }
    } catch (e) { say(e.message); }
  }
  const btn = 'text-[12px] font-medium text-[#86868B] hover:text-[#1D1D1F] transition-colors';
  return (
    <div className="flex flex-wrap items-center gap-x-4 gap-y-1">
      <button type="button" className={btn} onClick={copy}>Copy</button>
      <button type="button" className={btn} onClick={() => download(`${slug(turn.query)}.md`, markdown(), 'text/markdown')}>Download .md</button>
      <button type="button" className={`${btn} !text-[#0066cc]`} onClick={share}>Share</button>
      {note && <span role="status" className="text-[12px] text-[#86868B] break-all">{note}</span>}
    </div>
  );
}

function AnswerTurn({ turn, onSelectComponent, onRetry }) {
  const [highlighted, setHighlighted] = useState(null);
  const { response } = turn;

  function cite(number) {
    document.getElementById(`source-${turn.id}-${number}`)?.scrollIntoView({ behavior: 'smooth', block: 'nearest' });
    setHighlighted(number);
    setTimeout(() => setHighlighted((current) => (current === number ? null : current)), 1600);
  }

  return (
    <div className="w-full space-y-6" aria-live="polite">
      {turn.phase && !turn.partial ? (
        <div className="flex flex-col items-start gap-2">
          <Loader size={7} />
          <Progress turn={turn} />
        </div>
      ) : (
        <Wordmark text="Q" size={18} />
      )}
      {turn.notes?.length > 0 && (
        <ul className="text-[15px] text-[#86868B] space-y-1">
          {turn.notes.map((note) => <li key={note}>{note}</li>)}
        </ul>
      )}
      {turn.error && (
        <div role="alert" className="rounded-[6px] border border-[#E8E8ED] bg-white px-4 py-3 flex items-start justify-between gap-4">
          <p className="text-[14px] leading-relaxed text-[#B42318] break-words">{turn.error}</p>
          {turn.canRetry && (
            <button
              type="button"
              onClick={() => onRetry(turn)}
              className="shrink-0 text-[13px] font-medium text-[#0066cc] hover:opacity-80"
            >
              Try again
            </button>
          )}
        </div>
      )}
      {turn.message && <Markdown text={turn.message} onCite={cite} />}
      {turn.partial && !response && (
        <StreamingAnswer partial={turn.partial} onCite={cite} />
      )}
      {response && (
        <>
          <AnswerView response={response} onCite={cite} />
          <AnswerActions turn={turn} />
          {response.code_block && <CodeBlock {...response.code_block} />}
          {response.related_components.length > 0 && (
            <div className="flex flex-wrap items-center gap-2">
              <span className="text-[12px] font-medium text-[#86868B]">Related</span>
              {response.related_components.map((c) => (
                <button
                  key={c.id}
                  type="button"
                  onClick={() => onSelectComponent(c.id)}
                  className="rounded-[4px] border border-[#E8E8ED] bg-[#FFFFFF] hover:border-[#F36C21] px-2 py-1 font-mono text-[12px] text-[#1D1D1F] transition-colors"
                >
                  {c.name}
                </button>
              ))}
            </div>
          )}
          <SourceCards sources={response.sources} turnId={turn.id} highlighted={highlighted} />
        </>
      )}
    </div>
  );
}

export default function ConversationStream({ turns, onSelectComponent, onRetry }) {
  if (!turns.length) return null;
  return (
    <div className="flex flex-col gap-10" id="conversation-stream">
      {turns.map((turn) => (
        <div key={turn.id} className="flex flex-col gap-10">
          <div className="flex flex-col items-end w-full">
            {turn.fileCount > 0 && (
              <div className="mb-1.5 inline-flex items-center gap-1.5 text-[12px] font-medium text-[#86868B]">
                <Paperclip className="text-[14px]" />
                <span>{turn.fileCount === 1 ? '1 file' : `${turn.fileCount} files`} · Attached</span>
              </div>
            )}
            <div className="max-w-[78%] bg-[#F5F5F7] rounded-[6px] px-4 py-3 border border-[#E8E8ED]/70">
              <p className="text-[14px] leading-relaxed text-[#1D1D1F] break-words">{turn.query || 'Analyze attached files.'}</p>
            </div>
          </div>
          <AnswerTurn turn={turn} onSelectComponent={onSelectComponent} onRetry={onRetry} />
        </div>
      ))}
    </div>
  );
}
