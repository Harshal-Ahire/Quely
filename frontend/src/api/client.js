import { parseSSE } from '../lib/sse.js';

// crypto.randomUUID only exists on secure origins (https or localhost).
export function uuid() {
  if (globalThis.crypto?.randomUUID) return crypto.randomUUID();
  const b = crypto.getRandomValues(new Uint8Array(16));
  b[6] = (b[6] & 0x0f) | 0x40;
  b[8] = (b[8] & 0x3f) | 0x80;
  const h = [...b].map((x) => x.toString(16).padStart(2, '0')).join('');
  return `${h.slice(0, 8)}-${h.slice(8, 12)}-${h.slice(12, 16)}-${h.slice(16, 20)}-${h.slice(20)}`;
}

// The session lives only in memory: reloading or reopening the link starts fresh.
const SESSION = uuid();
const workspaceId = () => SESSION;

export function endSession() {
  try {
    navigator.sendBeacon(`/api/workspace/end?workspace_id=${SESSION}`);
  } catch {
    /* best effort */
  }
}

function friendlyStatus(status, detail) {
  if (detail) return detail;
  if (status === 413) return 'That upload is too large. Try fewer or smaller files.';
  if (status === 422) return "Quely couldn't understand that request. Please check the input and try again.";
  if ([502, 503, 504].includes(status)) return 'The server is starting up or busy. Wait a few seconds and try again.';
  if (status === 429) return 'Too many requests. Please wait a moment and try again.';
  return `Something went wrong (${status}). Please try again.`;
}

async function request(path, options = {}, timeoutMs = 30000) {
  if (navigator.onLine === false) throw new Error("You're offline. Check your internet connection and try again.");
  const controller = new AbortController();
  const timer = setTimeout(() => controller.abort(), timeoutMs);
  let response;
  try {
    response = await fetch(`/api${path}`, {
      ...options,
      signal: controller.signal,
      headers: { 'X-Workspace-Id': workspaceId(), ...options.headers },
    });
  } catch (error) {
    if (error.name === 'AbortError') {
      throw new Error('This is taking too long. The server may be waking up, so please try again in a moment.');
    }
    throw new Error("Can't reach Quely. Check your internet connection and try again.");
  } finally {
    clearTimeout(timer);
  }
  const body = response.status === 204 ? null : await response.json().catch(() => null);
  if (!response.ok) {
    throw new Error(friendlyStatus(response.status, typeof body?.detail === 'string' ? body.detail : null));
  }
  return body;
}

export const listDocuments = () => request('/documents');

export function uploadDocuments(files) {
  const form = new FormData();
  files.forEach((file) => form.append('files', file));
  return request('/documents/upload', { method: 'POST', body: form }, 120000);
}

export const deleteDocument = (id) => request(`/documents/${id}`, { method: 'DELETE' });
export const loadSample = () => request('/samples/load', { method: 'POST' }, 60000);
export const connectSource = (kind, body) =>
  request(`/connectors/${kind}`, {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify(body),
  }, 120000);

const send = (method, path, body) =>
  request(path, {
    method,
    headers: body ? { 'Content-Type': 'application/json' } : {},
    body: body ? JSON.stringify(body) : undefined,
  });
export const addComponent = (body) => send('POST', '/architecture/components', body);
export const editComponent = (id, body) => send('PATCH', `/architecture/components/${id}`, body);
export const removeComponent = (id) => send('DELETE', `/architecture/components/${id}`);
export const addLink = (body) => send('POST', '/architecture/relationships', body);
export const removeLink = (id) => send('DELETE', `/architecture/relationships/${id}`);

export const createShare = (payload) => send('POST', '/share', payload);
export const getShare = (id) => request(`/share/${encodeURIComponent(id)}`);
export const getEval = () => request('/eval/latest');

export const getArchitecture = () => request('/architecture');
export const getComponent = (id) => request(`/architecture/components/${id}`);

export function askQuely({ query, selectedComponentId, history }) {
  return request('/chat/query', {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify({ query, selected_component_id: selectedComponentId, history }),
  }, 120000);
}

// Streams the answer. Falls back to the plain endpoint if streaming is unavailable.
export async function streamAnswer(payload, { onPhase, onPartial }) {
  let response;
  try {
    response = await fetch('/api/chat/stream', {
      method: 'POST',
      headers: { 'Content-Type': 'application/json', 'X-Workspace-Id': workspaceId() },
      body: JSON.stringify(payload),
    });
  } catch {
    throw new Error("Can't reach Quely. Check your internet connection and try again.");
  }
  if (!response.ok || !response.body) {
    if (response.status === 429) {
      const body = await response.json().catch(() => null);
      throw new Error(friendlyStatus(429, body?.detail));
    }
    return askQuely({ query: payload.query, selectedComponentId: payload.selected_component_id, history: payload.history });
  }
  const reader = response.body.getReader();
  const decoder = new TextDecoder();
  let buffer = '';
  let result = null;
  for (;;) {
    const { value, done } = await reader.read();
    buffer += decoder.decode(value ?? new Uint8Array(), { stream: !done });
    const parsed = parseSSE(buffer);
    buffer = parsed.rest;
    for (const { name, data } of parsed.events) {
      if (name === 'phase') onPhase?.(data.phase);
      else if (name === 'partial') onPartial?.(data);
      else if (name === 'done') result = data;
      else if (name === 'error') throw new Error(data.message);
    }
    if (done) break;
  }
  if (!result) throw new Error('The answer was cut off. Please try again.');
  return result;
}

export async function waitForDocuments(ids, onProgress) {
  const deadline = Date.now() + 10 * 60 * 1000;
  let failures = 0;
  while (Date.now() < deadline) {
    let documents;
    try {
      ({ documents } = await listDocuments());
      failures = 0;
    } catch (error) {
      if (++failures >= 5) throw error;
      await new Promise((resolve) => setTimeout(resolve, 3000));
      continue;
    }
    const mine = documents.filter((d) => ids.includes(d.id));
    // A replaced older version disappears, so only ids still listed can be pending.
    const pending = mine.filter((d) => d.status === 'queued' || d.status === 'processing');
    onProgress?.(ids.length - pending.length, ids.length);
    if (pending.length === 0) return mine;
    await new Promise((resolve) => setTimeout(resolve, 2000));
  }
  throw new Error('Processing is taking too long. Check back in a few minutes.');
}
