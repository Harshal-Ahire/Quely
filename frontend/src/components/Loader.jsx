import { useEffect } from 'react';
import { ensureLoaderStyles } from './loaderAnimation.js';

// The stage is a fixed box: the squares are positioned from its bottom centre.
export default function Loader({ size = 7 }) {
  useEffect(() => ensureLoaderStyles(), []);
  return (
    <div
      className="qload"
      role="status"
      aria-label="Loading"
      style={{ '--size': `${size}px`, width: `${size * 5.4}px`, height: `${size * 4.8}px` }}
    >
      <span />
      <span />
      <span />
    </div>
  );
}
