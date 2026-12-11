import { useCallback, useEffect, useRef, useState } from 'react';
import { deleteDocument, endSession, getArchitecture, listDocuments, loadSample, streamAnswer, uploadDocuments, uuid, waitForDocuments } from './api/client.js';
import AccuracyPage from './components/AccuracyPage.jsx';
import ArchitectureMap from './components/ArchitectureMap.jsx';
import Composer from './components/Composer.jsx';
import ConnectModal from './components/ConnectModal.jsx';
import ConversationStream from './components/ConversationStream.jsx';
import DocumentsPanel from './components/DocumentsPanel.jsx';
import SharedView from './components/SharedView.jsx';
import Wordmark from './components/Wordmark.jsx';

const SUGGESTIONS = [
  'What happens when a customer places an order?',
  'What breaks if the Payment Service goes down?',
  'How does ShopFlow avoid charging a customer twice?',
];
const shareId = () => new URLSearchParams(location.search).get('share');

const STEPS = [
  ['Add documents', 'Upload PDFs, Markdown, API specs or a .zip of your technical docs.'],
  ['Explore the map', 'Quely extracts services, APIs and databases, and how they depend on each other.'],
  ['Ask questions', 'Select a component or ask about the whole system. Every answer links to its sources.'],
];

export default function App() {
  const sharing = shareId();
  const [turns, setTurns] = useState([]);
  const [graph, setGraph] = useState({ nodes: [], edges: [] });
  const [documentCount, setDocumentCount] = useState(0);
  const [selected, setSelected] = useState(null);
  const [busy, setBusy] = useState(false);
  const [loadError, setLoadError] = useState('');
  const [documents, setDocuments] = useState([]);
  const [view, setView] = useState(location.hash === '#accuracy' ? 'accuracy' : 'home');
  const [connecting, setConnecting] = useState(false);
  const [sampleLoaded, setSampleLoaded] = useState(false);
  const endRef = useRef(null);

  const refresh = useCallback(async () => {
    const [architecture, { documents }] = await Promise.all([getArchitecture(), listDocuments()]);
    setGraph(architecture);
    setDocuments(documents);
    setDocumentCount(documents.filter((d) => d.status === 'ready').length);
    setSelected((current) => architecture.nodes.find((n) => n.id === current?.id) ?? null);
    setLoadError('');
  }, []);

  // Tell the server to forget this session when the tab closes.
  useEffect(() => {
    window.addEventListener('pagehide', endSession);
    return () => window.removeEventListener('pagehide', endSession);
  }, []);

  useEffect(() => {
    if (turns.length) endRef.current?.scrollIntoView({ behavior: 'smooth', block: 'end' });
  }, [turns.length]);

  useEffect(() => {
    const onHash = () => setView(location.hash === '#accuracy' ? 'accuracy' : 'home');
    window.addEventListener('hashchange', onHash);
    return () => window.removeEventListener('hashchange', onHash);
  }, []);
  const go = (next) => { location.hash = next === 'accuracy' ? 'accuracy' : ''; setView(next); window.scrollTo(0, 0); };

  const updateTurn = (id, patch) =>
    setTurns((all) => all.map((t) => (t.id === id ? { ...t, ...patch } : t)));

  // Returns false when the upload itself fails, so the composer keeps the draft.
  async function handleSubmit(text, files, retryOf) {
    setBusy(true);
    if (retryOf) setTurns((all) => all.filter((t) => t.id !== retryOf));
    const history = turns
      .filter((t) => t.response)
      .flatMap((t) => [
        { role: 'user', content: t.query.slice(0, 4000) },
        { role: 'assistant', content: (t.response.plain || t.response.summary.text).slice(0, 4000) },
      ])
      .slice(-8);
    const id = uuid();
    const scope = selected;
    setTurns((all) => [
      ...all,
      { id, query: text, fileCount: files.length, phase: files.length ? 'uploading' : 'asking' },
    ]);

    let uploaded = false;
    try {
      let notes = [];
      if (files.length) {
        const result = await uploadDocuments(files);
        uploaded = true;
        const ids = result.documents.map((d) => d.id);
        updateTurn(id, { phase: 'processing', progress: { done: 0, total: ids.length } });
        const finished = await waitForDocuments(ids, (done, total) =>
          updateTurn(id, { phase: 'processing', progress: { done, total } }),
        );
        await refresh();
        notes = [
          ...result.rejected,
          ...(result.unchanged ?? []),
          ...finished.filter((d) => d.error).map((d) => `${d.name}: ${d.error}`),
        ];
        const ready = finished.filter((d) => d.status === 'ready').length;
        if (!ready) throw new Error(notes.join(' ') || 'No document could be processed.');
        if (!text) {
          const answer = `Indexed ${ready} ${ready === 1 ? 'document' : 'documents'}. Explore the architecture map above, or ask a question about your system.`;
          updateTurn(id, { phase: null, notes, message: answer });
          return true;
        }
        updateTurn(id, { phase: 'asking', notes });
      }
      const response = await streamAnswer(
        { query: text, selected_component_id: scope?.id ?? null, history },
        {
          onPhase: (phase) => updateTurn(id, { phase }),
          onPartial: (partial) => updateTurn(id, { partial }),
        },
      );
      updateTurn(id, { phase: null, partial: null, response });
      return true;
    } catch (error) {
      updateTurn(id, { phase: null, partial: null, error: error.message, canRetry: Boolean(text) && (!files.length || uploaded) });
      // Keep the draft only if nothing reached the server (upload or question).
      return files.length > 0 && uploaded;
    } finally {
      setBusy(false);
    }
  }

  // Shared by sample loading and connectors: a quick note in the conversation, then wait for processing.
  async function trackImport(label, result) {
    const id = uuid();
    const ids = result.documents.map((d) => d.id);
    const base = { id, query: label, fileCount: 0 };
    if (!ids.length) {
      setTurns((all) => [...all, { ...base, message: ['Nothing new to import.', ...(result.unchanged ?? [])].join(' ') }]);
      return;
    }
    setTurns((all) => [...all, { ...base, phase: 'processing', progress: { done: 0, total: ids.length } }]);
    try {
      const finished = await waitForDocuments(ids, (done, total) => updateTurn(id, { phase: 'processing', progress: { done, total } }));
      await refresh();
      const ready = finished.filter((d) => d.status === 'ready').length;
      const notes = [...(result.rejected ?? []), ...(result.unchanged ?? []), ...finished.filter((d) => d.error).map((d) => `${d.name}: ${d.error}`)];
      if (!ready) throw new Error(notes.join(' ') || 'No document could be processed.');
      updateTurn(id, { phase: null, notes, message: `Indexed ${ready} ${ready === 1 ? 'document' : 'documents'} from ${label.replace(/^Import from /, '')}. Explore the map above, or ask a question.` });
    } catch (error) {
      updateTurn(id, { phase: null, error: error.message });
    }
  }

  async function handleSample() {
    if (busy) return;
    setBusy(true);
    setLoadError('');
    try {
      await loadSample();
      await refresh();
      setSampleLoaded(true);
    } catch (error) {
      setLoadError(error.message);
    } finally {
      setBusy(false);
    }
  }

  async function handleConnected(result, source) {
    setConnecting(false);
    setBusy(true);
    try {
      await trackImport(`Import from ${source}`, result);
    } finally {
      setBusy(false);
    }
  }

  async function handleRemove(doc) {
    try {
      await deleteDocument(doc.id);
      await refresh();
    } catch (error) {
      setLoadError(error.message);
    }
  }

  const empty = turns.length === 0 && graph.nodes.length === 0;

  return (
    <div className="min-h-screen flex flex-col bg-[#F5F5F7] text-[#1D1D1F]">
      <header
        className="sticky top-0 z-40 border-b border-[#E8E8ED]"
        style={{ backgroundColor: 'rgba(245, 245, 247, 0.8)', backdropFilter: 'blur(16px)', borderBottom: '1px solid rgba(0, 0, 0, 0.08)' }}
      >
        <div className="max-w-[1160px] mx-auto px-6 flex items-center justify-between py-2.5">
          <Wordmark href="/" />
          <span className="flex items-center gap-5 text-[13px] font-medium text-[#1D1D1F]">
            {!sharing && (
              <button type="button" onClick={() => go(view === 'accuracy' ? 'home' : 'accuracy')} className="text-[#1D1D1F] hover:text-[#F36C21] transition-colors">
                Accuracy
              </button>
            )}
            <span>Made By{' '}
            <a
              href="https://www.linkedin.com/in/harsha-ahire/"
              target="_blank"
              rel="noopener noreferrer"
              className="text-[#0066cc] hover:opacity-80 transition-opacity"
            >
              Harshal
            </a></span>
          </span>
        </div>
      </header>

      <main className="flex-1 w-full max-w-[1160px] mx-auto px-6 pt-10 pb-44 flex flex-col gap-10">
        {sharing && <SharedView id={sharing} />}
        {!sharing && view === 'accuracy' && <AccuracyPage onBack={() => go('home')} />}
        {!sharing && view === 'home' && (<>
        {loadError && <p role="alert" className="text-[13px] text-[#B42318]">{loadError}</p>}

        {empty && (
          <div className="flex-1 flex flex-col items-center justify-center text-center gap-10">
            <div>
              <h1 className="text-[28px] md:text-[36px] font-bold tracking-tight text-[#1D1D1F]">
                Understand how your software works.
              </h1>
              <p className="mt-2 text-[17px] font-medium text-[#1D1D1F]">
                Beyond documentation. Into your architecture.
              </p>
              <p className="mt-3 mx-auto max-w-[600px] text-[15px] leading-relaxed text-[#86868B]">
                Quely turns your technical documents into an interactive guide to your software. Explore connections,
                understand dependencies and get answers backed by your original documents.
              </p>
            </div>
            <section className="grid gap-4 md:grid-cols-3 w-full text-left">
              {STEPS.map(([title, body], i) => (
                <div key={title} className="rounded-[6px] border border-[#E8E8ED] bg-[#FFFFFF] p-4">
                  <div className="font-mono text-[11px] text-[#F36C21] mb-2">0{i + 1}</div>
                  <div className="text-[14px] font-semibold mb-1">{title}</div>
                  <p className="text-[13px] leading-relaxed text-[#86868B]">{body}</p>
                </div>
              ))}
            </section>
            <div className="flex flex-wrap items-center justify-center gap-3">
              <button
                type="button"
                onClick={handleSample}
                disabled={busy}
                className="px-4 py-2 rounded-[6px] bg-[#F36C21] text-white text-[14px] font-medium hover:opacity-90 disabled:opacity-60 transition-opacity"
              >
                Try with sample docs
              </button>
              <button
                type="button"
                onClick={() => setConnecting(true)}
                disabled={busy}
                className="px-4 py-2 rounded-[6px] border border-[#E8E8ED] bg-white text-[#1D1D1F] text-[14px] font-medium hover:border-[#86868B] transition-colors"
              >
                Connect a source
              </button>
            </div>
            <p className="-mt-6 text-[12px] text-[#86868B]">
              The sample is a made-up shop called ShopFlow. It loads in a few seconds and needs no upload.
            </p>
          </div>
        )}

        {graph.nodes.length > 0 && (
          <ArchitectureMap graph={graph} selected={selected} onSelect={setSelected} documentCount={documentCount} onChanged={refresh} />
        )}
        <DocumentsPanel documents={documents} onRemove={handleRemove} />
        {sampleLoaded && turns.length === 0 && (
          <div className="flex flex-wrap items-center gap-2">
            <span className="text-[12px] font-medium text-[#86868B]">Try asking</span>
            {SUGGESTIONS.map((q) => (
              <button
                key={q}
                type="button"
                disabled={busy}
                onClick={() => handleSubmit(q, [])}
                className="rounded-[4px] border border-[#E8E8ED] bg-white hover:border-[#F36C21] px-2.5 py-1.5 text-[13px] text-[#1D1D1F] text-left transition-colors"
              >
                {q}
              </button>
            ))}
          </div>
        )}

        <ConversationStream
          turns={turns}
          onRetry={(turn) => !busy && handleSubmit(turn.query, [], turn.id)}
          onSelectComponent={(id) => setSelected(graph.nodes.find((n) => n.id === id) ?? null)}
        />
        <div ref={endRef} />
        </>)}
      </main>

      {!sharing && view === 'home' && (
        <Composer busy={busy} onSubmit={handleSubmit} selected={selected} onClearSelected={() => setSelected(null)} />
      )}
      {connecting && <ConnectModal onClose={() => setConnecting(false)} onConnected={handleConnected} />}
    </div>
  );
}
