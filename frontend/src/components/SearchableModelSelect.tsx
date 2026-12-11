import React, { useEffect, useMemo, useRef, useState } from 'react';
import { Check, ChevronDown, RefreshCw, Search } from 'lucide-react';

interface SearchableModelSelectProps {
  value: string;
  models: string[];
  loading?: boolean;
  live?: boolean;
  onSelect: (modelId: string) => void;
  onRefresh: () => void;
}

export const SearchableModelSelect: React.FC<SearchableModelSelectProps> = ({
  value,
  models,
  loading = false,
  live = false,
  onSelect,
  onRefresh,
}) => {
  const [open, setOpen] = useState(false);
  const [query, setQuery] = useState('');
  const wrapRef = useRef<HTMLDivElement>(null);

  useEffect(() => {
    const onDown = (e: MouseEvent) => {
      if (wrapRef.current && !wrapRef.current.contains(e.target as Node)) {
        setOpen(false);
      }
    };
    document.addEventListener('mousedown', onDown);
    return () => document.removeEventListener('mousedown', onDown);
  }, []);

  const filtered = useMemo(() => {
    const q = query.trim().toLowerCase();
    if (!q) return models;
    return models.filter((m) => m.toLowerCase().includes(q));
  }, [models, query]);

  const exactMatch = useMemo(
    () => models.some((m) => m.toLowerCase() === query.trim().toLowerCase()),
    [models, query],
  );

  return (
    <div ref={wrapRef} className="relative flex-1 min-w-0">
      <button
        type="button"
        onClick={() => {
          setOpen((v) => !v);
          setQuery('');
        }}
        className="input-clean w-full px-2.5 py-1.5 text-xs font-mono flex items-center justify-between gap-2 text-start hover:border-indigo-500/60"
      >
        <span className="truncate">{value || 'Select model...'}</span>
        <div className="flex items-center gap-1.5 shrink-0">
          {models.length > 0 && (
            <span className="px-1.5 py-0.5 rounded bg-indigo-500/12 text-indigo-400 text-[9px] font-mono">
              {models.length}
            </span>
          )}
          <ChevronDown className={`w-3.5 h-3.5 text-[var(--text-secondary)] transition ${open ? 'rotate-180' : ''}`} />
        </div>
      </button>

      {open && (
        <div
          className="absolute left-0 right-0 z-50 mt-1.5 card p-2 backdrop-blur-xl"
          style={{ boxShadow: '0 20px 55px rgba(7, 11, 20, 0.65)' }}
        >
          <div className="flex items-center gap-1.5 mb-2">
            <div className="relative flex-1">
              <Search className="w-3.5 h-3.5 absolute left-2.5 top-1/2 -translate-y-1/2 text-[var(--text-secondary)]" />
              <input
                type="text"
                value={query}
                onChange={(e) => setQuery(e.target.value)}
                placeholder={loading ? 'Loading live models...' : `Search ${models.length} ${live ? 'live ' : ''}models...`}
                className="input-clean w-full pl-8 pr-2.5 py-1.5 text-xs font-mono"
                autoFocus
              />
            </div>
            <button
              type="button"
              onClick={onRefresh}
              className="btn-ghost p-1.5"
              title="Refresh live models from provider API"
            >
              <RefreshCw className={`w-3.5 h-3.5 text-indigo-400 ${loading ? 'animate-spin' : ''}`} />
            </button>
          </div>

          <div className="max-h-60 overflow-y-auto space-y-0.5 pr-1">
            {filtered.map((m) => {
              const selected = m === value;
              return (
                <button
                  key={m}
                  type="button"
                  onClick={() => {
                    onSelect(m);
                    setOpen(false);
                    setQuery('');
                  }}
                  className={`w-full text-start px-2.5 py-1.5 rounded-lg text-[11px] font-mono flex items-center justify-between gap-2 transition ${
                    selected
                      ? 'bg-indigo-600 text-white font-semibold'
                      : 'hover:bg-indigo-500/15 text-[var(--text-primary)]'
                  }`}
                >
                  <span className="truncate">{m}</span>
                  {selected && <Check className="w-3.5 h-3.5 shrink-0" />}
                </button>
              );
            })}

            {query.trim() && !exactMatch && (
              <button
                type="button"
                onClick={() => {
                  onSelect(query.trim());
                  setOpen(false);
                  setQuery('');
                }}
                className="w-full text-start px-2.5 py-1.5 rounded-lg text-[11px] font-mono text-indigo-400 hover:bg-indigo-500/15 border border-dashed border-indigo-500/40"
              >
                Use custom model ID: &quot;{query.trim()}&quot;
              </button>
            )}

            {filtered.length === 0 && !query.trim() && (
              <div className="px-3 py-4 text-center text-[11px] text-[var(--text-secondary)]">
                {loading ? 'Fetching live models from provider...' : 'No models returned yet. Add API key or click Refresh.'}
              </div>
            )}
          </div>
        </div>
      )}
    </div>
  );
};
