import assert from 'node:assert/strict';
import { test } from 'node:test';
import { answerToMarkdown, mapToJSON, mapToMermaid, mapToSVG, slug } from './exporters.js';
import { layout } from './layout.js';
import { parseSSE, partialToResponse } from './sse.js';

const graph = {
  nodes: [
    { id: 'a', name: 'API Gateway', type: 'api', description: '', origin: 'extracted' },
    { id: 'b', name: 'Orders "DB"', type: 'database', description: '', origin: 'user' },
    { id: 'c', name: '<script>', type: 'service', description: '', origin: 'extracted' },
  ],
  edges: [
    { id: 'e1', source: 'a', target: 'b', relationship: 'reads_from', inferred: false },
    { id: 'e2', source: 'c', target: 'a', relationship: 'calls', inferred: true, rationale: 'because' },
  ],
};

test('parseSSE returns whole events and keeps the unfinished tail', () => {
  const { events, rest } = parseSSE('event: phase\ndata: {"phase":"searching"}\n\nevent: partial\ndata: {"summ');
  assert.equal(events.length, 1);
  assert.deepEqual(events[0], { name: 'phase', data: { phase: 'searching' } });
  assert.equal(rest, 'event: partial\ndata: {"summ');
  const next = parseSSE(`${rest}ary":"x"}\n\n`);
  assert.equal(next.events[0].data.summary, 'x');
});

test('parseSSE ignores malformed events', () => {
  assert.deepEqual(parseSSE('event: x\ndata: {nope\n\n').events, []);
});

test('partialToResponse is renderable by the answer view', () => {
  const r = partialToResponse({ summary: 'Hi', sections: [{ title: 'T', style: 'weird', items: ['a'] }] });
  assert.equal(r.sections[0].style, 'bullets');
  assert.deepEqual(r.sections[0].items[0], { text: 'a', cites: [] });
});

test('mermaid marks inferred links dashed and keeps every node', () => {
  const m = mapToMermaid(graph);
  assert.match(m, /^flowchart LR/);
  assert.match(m, /-\.->\|calls\|/);
  assert.match(m, /n2\[\("Orders 'DB'"\)\]/);
});

test('json export keeps inferred flag and rationale', () => {
  const j = JSON.parse(mapToJSON(graph));
  assert.equal(j.relationships[1].inferred, true);
  assert.equal(j.relationships[1].rationale, 'because');
});

test('svg export escapes names and dashes inferred links', () => {
  const svg = mapToSVG(graph);
  assert.ok(!svg.includes('<script>'));
  assert.ok(svg.includes('&lt;script&gt;'));
  assert.ok(svg.includes('stroke-dasharray'));
  assert.ok(!svg.includes('foreignObject'));
});

test('layout puts callers left of what they call', () => {
  const { positions } = layout(graph.nodes, graph.edges);
  assert.ok(positions.get('c').x < positions.get('a').x && positions.get('a').x < positions.get('b').x);
});

test('answer markdown has summary, steps, table and sources', () => {
  const md = answerToMarkdown('How?', {
    summary: { text: 'Answer', cites: [1] },
    sections: [{ title: 'Flow', style: 'steps', items: [{ text: 'one', cites: [1] }, { text: 'two', cites: [] }] }],
    tables: [{ title: '', columns: ['A', 'B'], rows: [['x|y', 'z']], cites: [] }],
    code_block: null,
    sources: [{ id: 1, file: 'a.md', lines: 'L1–L2' }],
  });
  assert.match(md, /^# How\?/);
  assert.match(md, /1\. one \[1\]/);
  assert.match(md, /x\\\|y/);
  assert.match(md, /1\. `a\.md` · L1–L2/);
});

test('slug', () => assert.equal(slug('What happens if X?'), 'what-happens-if-x'));
