import React, { useEffect, useState } from 'react';
import {
  ArrowRight,
  Briefcase,
  CheckCircle2,
  Clock,
  FileCheck2,
  Play,
  RefreshCw,
  Sparkles,
  Zap,
} from 'lucide-react';
import { api, type OverviewResponse, type ScopeFilterState, type ScopePreset } from '../api';

interface OverviewPageProps {
  t: any;
  advanced: boolean;
  onNavigate: (page: string) => void;
  onOpenScopeInInbox: (scopePatch: Partial<ScopeFilterState>) => void;
  onNotify: (msg: string) => void;
  refreshTick: number;
}

export const OverviewPage: React.FC<OverviewPageProps> = ({
  t,
  advanced,
  onNavigate,
  onOpenScopeInInbox,
  onNotify,
  refreshTick,
}) => {
  const [data, setData] = useState<OverviewResponse | null>(null);
  const [presets, setPresets] = useState<ScopePreset[]>([]);
  const [busyAction, setBusyAction] = useState<string | null>(null);

  const load = async () => {
    try {
      const [ov, pr] = await Promise.all([api.getOverview(), api.listPresets()]);
      setData(ov);
      setPresets(pr.items || []);
    } catch {
      // handled gracefully
    }
  };

  useEffect(() => {
    load();
  }, [refreshTick]);

  const handleHarvest = async () => {
    setBusyAction('harvest');
    try {
      await api.triggerHarvest();
      onNotify(t.overview.pullFresh + ' ✓');
    } catch (e: any) {
      onNotify(e.message || 'Harvest failed');
    } finally {
      setBusyAction(null);
    }
  };

  const handleScopedAuto = async (presetId?: number) => {
    setBusyAction(`auto-${presetId || 'default'}`);
    try {
      await api.triggerScopedAuto(presetId);
      onNotify(t.overview.runScopedAuto + ' ✓');
    } catch (e: any) {
      onNotify(e.message || 'Scoped Auto failed');
    } finally {
      setBusyAction(null);
    }
  };

  return (
    <div className="space-y-6 max-w-6xl mx-auto">
      {/* Header + Primary Actions */}
      <div className="flex flex-col md:flex-row md:items-end md:justify-between gap-4">
        <div>
          <p className="zyren-kicker mb-1">ŽYREN FRAME // COMMAND CENTER</p>
          <h1 className="font-display text-2xl sm:text-3xl font-bold tracking-tight">{t.overview.title}</h1>
          <p className="text-xs text-[var(--text-secondary)] mt-1">{t.overview.subtitle}</p>
        </div>
        <div className="flex flex-wrap items-center gap-2.5">
          <button
            type="button"
            disabled={!!busyAction}
            onClick={handleHarvest}
            className="btn-ghost px-4 py-2 text-xs font-semibold inline-flex items-center gap-2"
          >
            <RefreshCw className={`w-3.5 h-3.5 text-indigo-400 ${busyAction === 'harvest' ? 'animate-spin' : ''}`} />
            <span>{t.overview.pullFresh}</span>
          </button>
          <button
            type="button"
            disabled={!!busyAction}
            onClick={() => handleScopedAuto()}
            className="btn-zyren px-4 py-2 text-xs inline-flex items-center gap-2"
          >
            <Zap className="w-3.5 h-3.5" />
            <span>{t.overview.runScopedAuto}</span>
          </button>
        </div>
      </div>

      {/* Onboarding CTA Banner if CV not yet uploaded */}
      {data && !data.onboarding_completed && (
        <div className="frame-card frame-card-interactive p-5 border-indigo-500/45 bg-gradient-to-r from-indigo-500/12 via-violet-500/8 to-transparent flex flex-col sm:flex-row sm:items-center justify-between gap-4">
          <div className="flex items-start gap-3">
            <div className="w-10 h-10 rounded-xl bg-indigo-500/15 border border-indigo-500/30 text-indigo-400 flex items-center justify-center shrink-0">
              <Sparkles className="w-5 h-5" />
            </div>
            <div>
              <h2 className="font-display text-sm font-bold">{t.overview.needsOnboardingTitle}</h2>
              <p className="text-xs text-[var(--text-secondary)] mt-0.5 max-w-xl">
                {t.overview.needsOnboardingBody}
              </p>
            </div>
          </div>
          <button
            type="button"
            onClick={() => onNavigate('onboarding')}
            className="btn-zyren px-5 py-2.5 text-xs shrink-0 inline-flex items-center gap-2"
          >
            <span>{t.overview.startOnboarding}</span>
            <ArrowRight className="w-4 h-4" />
          </button>
        </div>
      )}

      {/* Calm 4-KPI Grid */}
      <div className="grid grid-cols-2 lg:grid-cols-4 gap-4">
        {[
          {
            label: t.overview.kpiFresh,
            val: data?.fresh_24h ?? 0,
            icon: Clock,
            accent: 'text-indigo-400',
            onClick: () => onOpenScopeInInbox({ date_mode: 'relative_hours', relative_hours: 24, page: 1 }),
          },
          {
            label: t.overview.kpiInbox,
            val: data?.totals?.inbox_new ?? 0,
            icon: Briefcase,
            accent: 'text-violet-400',
            onClick: () => onOpenScopeInInbox({ triage_statuses: ['new'], page: 1 }),
          },
          {
            label: t.overview.kpiActiveApps,
            val: data?.totals?.active_apps ?? 0,
            icon: FileCheck2,
            accent: 'text-amber-400',
            onClick: () => onNavigate('applications'),
          },
          {
            label: t.overview.kpiApplied,
            val: data?.totals?.applied ?? 0,
            icon: CheckCircle2,
            accent: 'text-emerald-400',
            onClick: () => onNavigate('applications'),
          },
        ].map((kpi) => {
          const Icon = kpi.icon;
          return (
            <button
              key={kpi.label}
              type="button"
              onClick={kpi.onClick}
              className="frame-card frame-card-interactive p-5 text-start"
            >
              <div className="flex items-center justify-between mb-3">
                <span className="text-xs text-[var(--text-secondary)] font-medium">{kpi.label}</span>
                <Icon className={`w-4 h-4 ${kpi.accent}`} />
              </div>
              <div className="font-display text-3xl font-bold tracking-tight">{kpi.val}</div>
            </button>
          );
        })}
      </div>

      {/* Saved Scope Presets */}
      <div className="card p-5">
        <div className="flex items-center justify-between mb-4">
          <div>
            <h2 className="font-display text-sm font-bold">{t.overview.presetsTitle}</h2>
            <p className="text-xs text-[var(--text-secondary)] mt-0.5">{t.overview.presetsSubtitle}</p>
          </div>
          <button
            type="button"
            onClick={() => onNavigate('inbox')}
            className="font-mono text-xs text-indigo-400 hover:text-indigo-300 hover:underline font-medium"
          >
            {t.overview.openInbox} →
          </button>
        </div>

        <div className="grid md:grid-cols-3 gap-3">
          {presets.map((p) => (
            <div key={p.id} className="frame-card frame-card-interactive p-4 flex flex-col justify-between gap-3">
              <div>
                <div className="flex items-center justify-between gap-2 mb-1">
                  <span className="font-display text-xs font-bold">{p.name}</span>
                  {p.is_auto_default && (
                    <span className="px-2 py-0.5 rounded border border-indigo-500/35 bg-indigo-500/12 font-mono text-[10px] text-indigo-400 font-semibold">
                      AUTO
                    </span>
                  )}
                </div>
                <p className="text-[11px] text-[var(--text-secondary)] line-clamp-2">{p.description}</p>
              </div>
              <div className="flex items-center gap-2 pt-1">
                <button
                  type="button"
                  onClick={() => onOpenScopeInInbox({ ...p.scope, page: 1 })}
                  className="btn-ghost flex-1 py-1.5 text-[11px] font-medium"
                >
                  {t.overview.viewInInbox}
                </button>
                <button
                  type="button"
                  disabled={!!busyAction}
                  onClick={() => handleScopedAuto(p.id)}
                  className="btn-zyren px-3 py-1.5 text-[11px] inline-flex items-center gap-1"
                >
                  <Play className="w-3 h-3" />
                  <span>{t.overview.runWithPreset}</span>
                </button>
              </div>
            </div>
          ))}
        </div>
      </div>

      {/* Bottom Row: Today Activity + Recent Runs */}
      <div className="grid lg:grid-cols-3 gap-4">
        <div className="card p-5 space-y-3">
          <h3 className="font-mono text-[11px] font-semibold uppercase tracking-widest text-indigo-400">
            {t.overview.aiSpendToday}
          </h3>
          <div className="grid grid-cols-2 gap-3 text-xs">
            <div className="card-elevated p-3">
              <div className="text-[var(--text-secondary)] text-[11px]">{t.overview.llmCalls}</div>
              <div className="font-mono text-lg font-bold mt-0.5">{data?.today_spend?.llm_calls ?? 0}</div>
            </div>
            <div className="card-elevated p-3">
              <div className="text-[var(--text-secondary)] text-[11px]">{t.overview.draftsCreated}</div>
              <div className="font-mono text-lg font-bold mt-0.5">{data?.today_spend?.drafts_created ?? 0}</div>
            </div>
            <div className="card-elevated p-3">
              <div className="text-[var(--text-secondary)] text-[11px]">{t.overview.verifiedFacts}</div>
              <div className="font-mono text-lg font-bold mt-0.5">{data?.confirmed_facts ?? 0}</div>
            </div>
            <div className="card-elevated p-3">
              <div className="text-[var(--text-secondary)] text-[11px]">{t.overview.activeSources}</div>
              <div className="font-mono text-lg font-bold mt-0.5">{data?.sources_enabled ?? 0}</div>
            </div>
          </div>
          {advanced && data?.tiers && (
            <div className="pt-2 border-t border-[var(--border-subtle)] flex items-center justify-between font-mono text-[11px] text-[var(--text-secondary)]">
              <span>Tier A: <strong className="text-emerald-400">{data.tiers.tier_a}</strong></span>
              <span>Tier B: <strong className="text-amber-400">{data.tiers.tier_b}</strong></span>
              <span>Tier C: <strong>{data.tiers.tier_c}</strong></span>
            </div>
          )}
        </div>

        <div className="card p-5 lg:col-span-2">
          <h3 className="font-mono text-[11px] font-semibold uppercase tracking-widest text-indigo-400 mb-3">
            {t.overview.recentRuns}
          </h3>
          {!data?.recent_runs?.length ? (
            <p className="text-xs text-[var(--text-secondary)] py-6 text-center">{t.overview.noRuns}</p>
          ) : (
            <div className="divide-y divide-[var(--border-subtle)] text-xs">
              {data.recent_runs.map((r) => (
                <div key={r.id} className="py-2.5 flex items-center justify-between gap-3">
                  <div className="flex items-center gap-2.5 min-w-0">
                    <span
                      className={`w-2 h-2 rounded-full shrink-0 ${
                        r.status === 'ok'
                          ? 'bg-emerald-400'
                          : r.status === 'running'
                            ? 'bg-indigo-400 animate-pulse'
                            : 'bg-rose-400'
                      }`}
                    />
                    <span className="font-mono font-semibold">{r.run_type}</span>
                    <span className="font-mono text-[11px] text-[var(--text-secondary)]">({r.trigger_src})</span>
                  </div>
                  <span className="text-[11px] text-[var(--text-secondary)] font-mono shrink-0">
                    {r.started_at?.slice(0, 16).replace('T', ' ')}
                  </span>
                </div>
              ))}
            </div>
          )}
        </div>
      </div>
    </div>
  );
};
