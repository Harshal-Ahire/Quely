import { useEffect, useState } from 'react';

const UPLOADING = ['Uploading', 'Sending your files', 'Packing things up'];
const PROCESSING = [
  'Reading', 'Understanding', 'Scanning', 'Finding the components',
  'Architecting', 'Mapping connections', 'Tracing dependencies', 'Connecting the dots',
];
const GENERIC = ['Searching', 'Looking', 'Thinking', 'Connecting the dots', 'Putting it together'];

// Words follow the kind of question, so the wait feels like it is about *their* question.
const BY_QUESTION = [
  [/step|flow|happen|process|journey|sequence|when a/i, ['Searching', 'Following the flow', 'Tracing each step', 'Putting it in order']],
  [/fail|down|break|outage|impact|if .* (is|goes)|risk/i, ['Searching', 'Checking dependencies', 'Tracing the impact', 'Thinking it through']],
  [/database|table|store|data|schema|sql/i, ['Searching', 'Looking at the data layer', 'Following the data', 'Thinking']],
  [/api|endpoint|route|request|auth|token/i, ['Searching', 'Reading the API details', 'Checking the endpoints', 'Thinking']],
  [/compare|difference|versus|vs\b/i, ['Searching', 'Comparing', 'Weighing it up', 'Thinking']],
  [/who|which|list|what are/i, ['Searching', 'Looking through your documents', 'Gathering the pieces', 'Thinking']],
  [/summar|overview|about|explain|tell me/i, ['Searching', 'Reading closely', 'Understanding', 'Putting it together']],
];

export function wordsFor(phase, query = '') {
  if (phase === 'uploading') return UPLOADING;
  if (phase === 'processing') return PROCESSING;
  const match = BY_QUESTION.find(([pattern]) => pattern.test(query));
  return match ? match[1] : GENERIC;
}

export function useRotating(words, interval = 1900) {
  const [index, setIndex] = useState(0);
  const key = words.join('|');
  useEffect(() => {
    setIndex(0);
    const timer = setInterval(() => setIndex((n) => (n + 1) % words.length), interval);
    return () => clearInterval(timer);
  }, [key, interval]); // eslint-disable-line react-hooks/exhaustive-deps
  return words[index % words.length];
}
