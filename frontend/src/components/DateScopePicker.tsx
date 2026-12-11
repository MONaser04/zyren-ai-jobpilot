import React, { useMemo, useState } from 'react';
import { Calendar, ChevronLeft, ChevronRight, Clock, X } from 'lucide-react';
import type { ScopeFilterState } from '../api';

interface DateScopePickerProps {
  scope: ScopeFilterState;
  dateFacets: Array<{ date: string; count: number }>;
  onChange: (patch: Partial<ScopeFilterState>) => void;
  t: any;
  isRtl: boolean;
}

const RELATIVE_OPTIONS = [
  { key: '6h', mode: 'relative_hours' as const, val: 6, labelKey: 'last6h' },
  { key: '12h', mode: 'relative_hours' as const, val: 12, labelKey: 'last12h' },
  { key: '24h', mode: 'relative_hours' as const, val: 24, labelKey: 'last24h' },
  { key: '48h', mode: 'relative_hours' as const, val: 48, labelKey: 'last48h' },
  { key: '3d', mode: 'relative_days' as const, val: 3, labelKey: 'last3d' },
  { key: '7d', mode: 'relative_days' as const, val: 7, labelKey: 'last7d' },
  { key: '30d', mode: 'relative_days' as const, val: 30, labelKey: 'last30d' },
];

function pad2(n: number) {
  return n < 10 ? `0${n}` : `${n}`;
}

export const DateScopePicker: React.FC<DateScopePickerProps> = ({
  scope,
  dateFacets,
  onChange,
  t,
  isRtl,
}) => {
  const [open, setOpen] = useState(false);
  const [viewDate, setViewDate] = useState(() => {
    const d = new Date();
    return new Date(d.getFullYear(), d.getMonth(), 1);
  });

  const facetMap = useMemo(() => {
    const m = new Map<string, number>();
    for (const f of dateFacets) m.set(f.date, f.count);
    return m;
  }, [dateFacets]);

  const calendarDays = useMemo(() => {
    const y = viewDate.getFullYear();
    const m = viewDate.getMonth();
    const firstDow = new Date(y, m, 1).getDay();
    const daysInMonth = new Date(y, m + 1, 0).getDate();
    const cells: Array<{ iso: string | null; day: number | null }> = [];
    for (let i = 0; i < firstDow; i++) cells.push({ iso: null, day: null });
    for (let d = 1; d <= daysInMonth; d++) {
      cells.push({ iso: `${y}-${pad2(m + 1)}-${pad2(d)}`, day: d });
    }
    return cells;
  }, [viewDate]);

  const toggleDate = (iso: string) => {
    const cur = new Set(scope.specific_dates || []);
    if (cur.has(iso)) cur.delete(iso);
    else cur.add(iso);
    const next = Array.from(cur).sort();
    onChange({
      date_mode: next.length ? 'specific_dates' : 'all',
      specific_dates: next,
      page: 1,
    });
  };

  const activeSummary = useMemo(() => {
    if (scope.date_mode === 'all') return t.inbox.allDates;
    if (scope.date_mode === 'relative_hours') return `${scope.relative_hours}h`;
    if (scope.date_mode === 'relative_days') return `${scope.relative_days}d`;
    if (scope.date_mode === 'specific_dates') {
      const n = scope.specific_dates.length;
      if (n === 1) return scope.specific_dates[0];
      return `${n} ${t.inbox.selectedDaysCount}`;
    }
    if (scope.date_mode === 'range') {
      return `${scope.date_from || '…'} → ${scope.date_to || '…'}`;
    }
    return t.inbox.allDates;
  }, [scope, t]);

  const monthLabel = viewDate.toLocaleDateString(isRtl ? 'ar-EG' : 'en-US', {
    month: 'long',
    year: 'numeric',
  });

  return (
    <div className="relative">
      <div className="flex flex-wrap items-center gap-1.5">
        <button
          type="button"
          onClick={() => onChange({ date_mode: 'all', specific_dates: [], date_from: '', date_to: '', page: 1 })}
          className={`px-2.5 py-1.5 text-xs rounded-lg border transition ${
            scope.date_mode === 'all'
              ? 'border-indigo-500 bg-indigo-500/15 text-indigo-400 font-semibold'
              : 'border-[var(--border-subtle)] text-[var(--text-secondary)] hover:text-[var(--text-primary)] hover:border-indigo-500/40'
          }`}
        >
          {t.inbox.allDates}
        </button>

        {RELATIVE_OPTIONS.map((opt) => {
          const active =
            (opt.mode === 'relative_hours' && scope.date_mode === 'relative_hours' && scope.relative_hours === opt.val) ||
            (opt.mode === 'relative_days' && scope.date_mode === 'relative_days' && scope.relative_days === opt.val);
          return (
            <button
              key={opt.key}
              type="button"
              onClick={() =>
                onChange({
                  date_mode: opt.mode,
                  relative_hours: opt.mode === 'relative_hours' ? opt.val : undefined,
                  relative_days: opt.mode === 'relative_days' ? opt.val : undefined,
                  specific_dates: [],
                  page: 1,
                })
              }
              className={`px-2.5 py-1.5 text-xs font-mono rounded-lg border transition ${
                active
                  ? 'border-indigo-500 bg-indigo-500/15 text-indigo-400 font-semibold'
                  : 'border-[var(--border-subtle)] text-[var(--text-secondary)] hover:text-[var(--text-primary)] hover:border-indigo-500/40'
              }`}
            >
              {t.inbox[opt.labelKey]}
            </button>
          );
        })}

        <button
          type="button"
          onClick={() => setOpen((v) => !v)}
          className={`inline-flex items-center gap-1.5 px-3 py-1.5 text-xs rounded-lg border transition ${
            scope.date_mode === 'specific_dates' || scope.date_mode === 'range'
              ? 'border-indigo-500 bg-indigo-500/15 text-indigo-400 font-semibold'
              : 'border-[var(--border-subtle)] text-[var(--text-secondary)] hover:text-[var(--text-primary)] hover:border-indigo-500/40'
          }`}
        >
          <Calendar className="w-3.5 h-3.5 text-violet-400" />
          <span>{scope.date_mode === 'specific_dates' || scope.date_mode === 'range' ? activeSummary : t.inbox.specificDates}</span>
        </button>
      </div>

      {open && (
        <div
          className={`absolute z-40 mt-2 w-80 card p-4 backdrop-blur-xl ${isRtl ? 'right-0' : 'left-0'}`}
          style={{ boxShadow: '0 20px 55px rgba(7, 11, 20, 0.55)' }}
        >
          <div className="flex items-center justify-between mb-3">
            <div className="flex items-center gap-2 text-xs font-semibold">
              <Calendar className="w-4 h-4 text-indigo-400" />
              <span>{t.inbox.specificDates}</span>
            </div>
            <button
              type="button"
              onClick={() => setOpen(false)}
              className="p-1 rounded-md hover:bg-[var(--bg-elevated)] text-[var(--text-secondary)]"
            >
              <X className="w-4 h-4" />
            </button>
          </div>

          <p className="text-[11px] text-[var(--text-secondary)] mb-3 leading-relaxed">{t.inbox.pickDaysHint}</p>

          <div className="flex items-center justify-between mb-2">
            <button
              type="button"
              onClick={() => setViewDate(new Date(viewDate.getFullYear(), viewDate.getMonth() - 1, 1))}
              className="p-1 rounded-md hover:bg-[var(--bg-elevated)]"
            >
              <ChevronLeft className="w-4 h-4" />
            </button>
            <span className="font-display text-xs font-semibold">{monthLabel}</span>
            <button
              type="button"
              onClick={() => setViewDate(new Date(viewDate.getFullYear(), viewDate.getMonth() + 1, 1))}
              className="p-1 rounded-md hover:bg-[var(--bg-elevated)]"
            >
              <ChevronRight className="w-4 h-4" />
            </button>
          </div>

          <div className="grid grid-cols-7 gap-1 text-center font-mono text-[10px] text-[var(--text-secondary)] mb-1">
            {['Su', 'Mo', 'Tu', 'We', 'Th', 'Fr', 'Sa'].map((d) => (
              <div key={d} className="py-1 font-medium">
                {d}
              </div>
            ))}
          </div>

          <div className="grid grid-cols-7 gap-1 mb-4">
            {calendarDays.map((cell, idx) => {
              if (!cell.iso) return <div key={idx} />;
              const count = facetMap.get(cell.iso) || 0;
              const selected = scope.specific_dates.includes(cell.iso);
              return (
                <button
                  key={cell.iso}
                  type="button"
                  onClick={() => toggleDate(cell.iso!)}
                  className={`relative flex flex-col items-center justify-center h-9 rounded-lg text-xs transition border ${
                    selected
                      ? 'bg-indigo-600 text-white font-bold border-indigo-400'
                      : count > 0
                        ? 'border-indigo-500/30 bg-indigo-500/10 hover:border-indigo-400'
                        : 'border-transparent text-[var(--text-secondary)] hover:bg-[var(--bg-elevated)]'
                  }`}
                >
                  <span>{cell.day}</span>
                  {count > 0 && (
                    <span
                      className={`font-mono text-[9px] leading-none mt-0.5 ${
                        selected ? 'text-indigo-100 font-bold' : 'text-indigo-400 font-semibold'
                      }`}
                    >
                      {count}
                    </span>
                  )}
                </button>
              );
            })}
          </div>

          <div className="border-t border-[var(--border-subtle)] pt-3">
            <div className="flex items-center gap-1.5 font-mono text-[11px] font-semibold mb-2 text-[var(--text-secondary)]">
              <Clock className="w-3.5 h-3.5 text-indigo-400" />
              <span>{t.inbox.dateRange}</span>
            </div>
            <div className="grid grid-cols-2 gap-2">
              <div>
                <label className="block text-[10px] text-[var(--text-secondary)] mb-1">{t.inbox.from}</label>
                <input
                  type="date"
                  value={scope.date_from}
                  onChange={(e) =>
                    onChange({
                      date_mode: 'range',
                      date_from: e.target.value,
                      specific_dates: [],
                      page: 1,
                    })
                  }
                  className="input-clean w-full px-2 py-1 text-xs font-mono"
                />
              </div>
              <div>
                <label className="block text-[10px] text-[var(--text-secondary)] mb-1">{t.inbox.to}</label>
                <input
                  type="date"
                  value={scope.date_to}
                  onChange={(e) =>
                    onChange({
                      date_mode: 'range',
                      date_to: e.target.value,
                      specific_dates: [],
                      page: 1,
                    })
                  }
                  className="input-clean w-full px-2 py-1 text-xs font-mono"
                />
              </div>
            </div>
          </div>
        </div>
      )}
    </div>
  );
};
