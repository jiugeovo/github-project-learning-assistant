import { useEffect, useState } from 'react';
import { errorMessage } from '../../api';
import { reviewApi } from './api';
import type { Source, SourceLocation } from './types';

export type LineRange = {start_line: number; end_line: number};

export function useReviewSource(sid: string, rid: string | undefined, {path, side}: SourceLocation) {
  const [source, setSource] = useState<Omit<Source, 'start_line' | 'end_line'> | null>(null);
  const [error, setError] = useState('');
  useEffect(() => {
    let current = true;
    setSource(null);
    setError('');
    void reviewApi.source(sid, rid, {path, side}).then(result => {
      if (current) setSource(result);
    }).catch(cause => {
      if (current) setError(errorMessage(cause));
    });
    return () => {current = false;};
  }, [sid, rid, path, side]);
  return {source, error};
}

export function ReviewSourceLines({content, start, end, range, onPickLine}: {
  content: string; start: number; end: number; range: LineRange | null;
  onPickLine?: (line: number, extend: boolean) => void;
}) {
  return <pre>{content.split(/\r\n|\r|\n/).slice(start - 1, end).map((line, index) => {
    const number = start + index;
    const selected = !!range && number >= range.start_line && number <= range.end_line;
    return <span key={number} className={selected ? 'highlighted' : ''}>
      {onPickLine ? <button type="button" aria-label={`选择第 ${number} 行`} aria-pressed={selected}
        onClick={event => onPickLine(number, event.shiftKey)}>{number}</button> : <b>{number}</b>}
      <code>{line || ' '}</code>
    </span>;
  })}</pre>;
}
