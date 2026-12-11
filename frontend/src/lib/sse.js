// Incremental Server-Sent Events parser. Feed it text; it returns whole events and the unfinished rest.
export function parseSSE(buffer) {
  const events = [];
  const blocks = buffer.split('\n\n');
  const rest = blocks.pop() ?? '';
  for (const block of blocks) {
    let name = 'message';
    const data = [];
    for (const line of block.split('\n')) {
      if (line.startsWith('event:')) name = line.slice(6).trim();
      else if (line.startsWith('data:')) data.push(line.slice(5).trimStart());
    }
    if (!data.length) continue;
    try {
      events.push({ name, data: JSON.parse(data.join('\n')) });
    } catch {
      /* ignore a malformed event */
    }
  }
  return { events, rest };
}

// What can be drawn while an answer is still being written.
export function partialToResponse(partial) {
  return {
    summary: { text: partial.summary ?? '', cites: [] },
    sections: (partial.sections ?? []).map((s) => ({
      title: s.title,
      style: s.style === 'steps' || s.style === 'text' ? s.style : 'bullets',
      items: s.items.map((text) => ({ text, cites: [] })),
    })),
    tables: [],
    sources: [],
  };
}
