import React, { useEffect, useState } from 'react';
import {
  Building2,
  Compass,
  EyeOff,
  Globe,
  Plus,
  RefreshCw,
  Star,
  Trash2,
  Check,
  X,
} from 'lucide-react';
import { api } from '../api';

interface SourcesCompaniesPageProps {
  t: any;
  onNotify: (msg: string) => void;
  refreshTick: number;
}

export const SourcesCompaniesPage: React.FC<SourcesCompaniesPageProps> = ({ t, onNotify, refreshTick }) => {
  const [tab, setTab] = useState<'sources' | 'companies' | 'discovery'>('sources');
  const [sources, setSources] = useState<any[]>([]);
  const [companies, setCompanies] = useState<any[]>([]);
  const [discovered, setDiscovered] = useState<any[]>([]);
  const [companySearch, setCompanySearch] = useState('');
  const [companyFilter, setCompanyFilter] = useState('');

  const [newSource, setNewSource] = useState({ name: '', type: 'greenhouse', url: '', company: '' });
  const [discKeyword, setDiscKeyword] = useState('');
  const [busy, setBusy] = useState(false);

  const loadAll = async () => {
    const [s, c, d] = await Promise.all([
      api.listSources(),
      api.listCompanies(companySearch, companyFilter),
      api.listDiscovery('discovered'),
    ]);
    setSources(s.items || []);
    setCompanies(c.items || []);
    setDiscovered(d.items || []);
  };

  useEffect(() => {
    loadAll().catch(() => {});
  }, [refreshTick, companySearch, companyFilter]);

  const handleAddSource = async (e: React.FormEvent) => {
    e.preventDefault();
    if (!newSource.name.trim() || !newSource.url.trim()) return;
    setBusy(true);
    try {
      await api.createSource(newSource);
      setNewSource({ name: '', type: 'greenhouse', url: '', company: '' });
      onNotify(t.common.saved);
      await loadAll();
    } catch (err: any) {
      onNotify(err.message || 'Failed');
    } finally {
      setBusy(false);
    }
  };

  const handleToggleSource = async (id: string, enabled: boolean) => {
    await api.patchSource(id, { enabled });
    await loadAll();
  };

  const handlePullSingle = async (id: string) => {
    await api.triggerHarvest([id]);
    onNotify(`${t.sources.pullSource}: ${id}`);
  };

  const handleDeleteSource = async (id: string) => {
    await api.deleteSource(id);
    await loadAll();
  };

  const handleCompanyStatus = async (norm: string, name: string, status: 'neutral' | 'watchlist' | 'muted') => {
    await api.setCompanyRule(norm, name, status);
    onNotify(`${name} → ${status}`);
    await loadAll();
  };

  const handleRunDiscovery = async () => {
    setBusy(true);
    try {
      const r = await api.runDiscovery(['personio', 'greenhouse', 'ashby', 'lever'], discKeyword);
      onNotify(`CDX Discovery: +${r.added} new (${r.found} scanned)`);
      await loadAll();
    } catch (err: any) {
      onNotify(err.message || 'Discovery failed');
    } finally {
      setBusy(false);
    }
  };

  const handleDiscAction = async (id: number, action: 'add' | 'ignore') => {
    await api.actOnDiscovery(id, action);
    onNotify(action === 'add' ? t.sources.addAsSource + ' ✓' : t.sources.ignore);
    await loadAll();
  };

  return (
    <div className="space-y-5 max-w-6xl mx-auto">
      <div className="flex flex-wrap items-end justify-between gap-3">
        <div>
          <p className="zyren-kicker mb-1">ŽYREN FRAME // CONNECTORS &amp; DIRECTORY</p>
          <h1 className="font-display text-2xl font-bold tracking-tight">{t.sources.title}</h1>
        </div>
        <div className="flex items-center gap-1.5 card p-1">
          {[
            { id: 'sources', label: t.sources.tabSources, icon: Globe },
            { id: 'companies', label: t.sources.tabCompanies, icon: Building2 },
            { id: 'discovery', label: t.sources.tabDiscovery, icon: Compass },
          ].map((tb) => {
            const Icon = tb.icon;
            return (
              <button
                key={tb.id}
                type="button"
                onClick={() => setTab(tb.id as any)}
                className={`px-3 py-1.5 rounded-lg text-xs font-semibold inline-flex items-center gap-1.5 transition ${
                  tab === tb.id
                    ? 'bg-indigo-600 text-white'
                    : 'text-[var(--text-secondary)] hover:text-[var(--text-primary)]'
                }`}
              >
                <Icon className="w-3.5 h-3.5" />
                <span>{tb.label}</span>
              </button>
            );
          })}
        </div>
      </div>

      {tab === 'sources' && (
        <div className="space-y-4">
          <form onSubmit={handleAddSource} className="card p-4 grid sm:grid-cols-5 gap-2.5 items-end">
            <div>
              <label className="block text-[11px] text-[var(--text-secondary)] mb-1">{t.sources.sourceName}</label>
              <input
                required
                value={newSource.name}
                onChange={(e) => setNewSource({ ...newSource, name: e.target.value })}
                placeholder="Acme Careers"
                className="input-clean w-full px-3 py-2 text-xs"
              />
            </div>
            <div>
              <label className="block text-[11px] text-[var(--text-secondary)] mb-1">{t.sources.sourceType}</label>
              <select
                value={newSource.type}
                onChange={(e) => setNewSource({ ...newSource, type: e.target.value })}
                className="input-clean w-full px-3 py-2 text-xs"
              >
                <option value="arbeitsagentur">Arbeitsagentur (DE API)</option>
                <option value="greenhouse">Greenhouse ATS</option>
                <option value="lever">Lever ATS</option>
                <option value="ashby">Ashby ATS</option>
                <option value="personio">Personio XML</option>
                <option value="smartrecruiters">SmartRecruiters</option>
                <option value="workable">Workable</option>
                <option value="recruitee">Recruitee</option>
                <option value="arbeitnow">Arbeitnow</option>
                <option value="himalayas">Himalayas</option>
                <option value="jobicy">Jobicy</option>
                <option value="remoteok">RemoteOK</option>
                <option value="remotive">Remotive</option>
                <option value="4dayweek">4DayWeek</option>
                <option value="rss">RSS / Atom Feed</option>
              </select>
            </div>
            <div className="sm:col-span-2">
              <label className="block text-[11px] text-[var(--text-secondary)] mb-1">{t.sources.sourceUrl}</label>
              <input
                required
                value={newSource.url}
                onChange={(e) => setNewSource({ ...newSource, url: e.target.value })}
                placeholder="https://boards-api.greenhouse.io/v1/boards/acme/jobs?content=true"
                className="input-clean w-full px-3 py-2 text-xs"
              />
            </div>
            <button type="submit" disabled={busy} className="btn-zyren py-2 px-3 text-xs inline-flex items-center justify-center gap-1.5">
              <Plus className="w-3.5 h-3.5" />
              <span>{t.sources.addSource}</span>
            </button>
          </form>

          <div className="grid md:grid-cols-2 gap-3">
            {sources.map((s) => (
              <div key={s.id} className="card p-4 flex items-center justify-between gap-3">
                <div className="min-w-0">
                  <div className="flex items-center gap-2">
                    <span className="text-xs font-bold truncate">{s.name}</span>
                    <span className="px-2 py-0.5 rounded bg-[var(--bg-elevated)] text-[10px] font-mono text-indigo-400">
                      {s.type}
                    </span>
                  </div>
                  <div className="text-[11px] text-[var(--text-secondary)] truncate mt-0.5">{s.url}</div>
                  {s.last_run_at && (
                    <div className="text-[10px] text-[var(--text-secondary)] mt-1">
                      Last pull: {s.last_run_at.slice(0, 16).replace('T', ' ')} ({s.last_job_count} jobs)
                    </div>
                  )}
                </div>
                <div className="flex items-center gap-1.5 shrink-0">
                  <button
                    type="button"
                    onClick={() => handlePullSingle(s.id)}
                    className="btn-ghost p-2 text-xs"
                    title={t.sources.pullSource}
                  >
                    <RefreshCw className="w-3.5 h-3.5" />
                  </button>
                  <button
                    type="button"
                    onClick={() => handleToggleSource(s.id, !s.enabled)}
                    className={`px-2.5 py-1.5 rounded-lg text-[11px] font-semibold border ${
                      s.enabled
                        ? 'border-emerald-500/40 bg-emerald-500/15 text-emerald-400'
                        : 'border-[var(--border-subtle)] text-[var(--text-secondary)]'
                    }`}
                  >
                    {s.enabled ? t.common.enabled : t.common.disabled}
                  </button>
                  <button
                    type="button"
                    onClick={() => handleDeleteSource(s.id)}
                    className="btn-ghost p-2 text-red-400"
                    title={t.common.delete}
                  >
                    <Trash2 className="w-3.5 h-3.5" />
                  </button>
                </div>
              </div>
            ))}
          </div>
        </div>
      )}

      {tab === 'companies' && (
        <div className="space-y-4">
          <div className="card p-4 flex flex-wrap items-center gap-3">
            <input
              type="text"
              value={companySearch}
              onChange={(e) => setCompanySearch(e.target.value)}
              placeholder={t.sources.companySearch}
              className="input-clean flex-1 min-w-[200px] px-3 py-2 text-xs"
            />
            <div className="flex items-center gap-1.5">
              {[
                { val: '', label: t.sources.companyStatusAll },
                { val: 'watchlist', label: t.sources.companyStatusWatchlist },
                { val: 'muted', label: t.sources.companyStatusMuted },
              ].map((opt) => (
                <button
                  key={opt.val}
                  type="button"
                  onClick={() => setCompanyFilter(opt.val)}
                  className={`px-3 py-1.5 rounded-lg text-xs border ${
                    companyFilter === opt.val
                      ? 'border-indigo-500 bg-indigo-500/15 text-indigo-400 font-semibold'
                      : 'border-[var(--border-subtle)] text-[var(--text-secondary)]'
                  }`}
                >
                  {opt.label}
                </button>
              ))}
            </div>
          </div>

          <div className="grid md:grid-cols-2 lg:grid-cols-3 gap-3">
            {companies.map((c) => (
              <div key={c.company_norm} className="card p-4 flex items-center justify-between gap-2">
                <div className="min-w-0">
                  <div className="text-xs font-bold truncate">{c.company}</div>
                  <div className="text-[11px] text-[var(--text-secondary)] mt-0.5">
                    {c.total_jobs} jobs • {c.latest_day || '—'}
                  </div>
                </div>
                <div className="flex items-center gap-1 shrink-0">
                  <button
                    type="button"
                    onClick={() =>
                      handleCompanyStatus(
                        c.company_norm,
                        c.company,
                        c.status === 'watchlist' ? 'neutral' : 'watchlist',
                      )
                    }
                    className={`p-1.5 rounded-lg border ${
                      c.status === 'watchlist'
                        ? 'border-amber-500/60 bg-amber-500/15 text-indigo-400'
                        : 'border-[var(--border-subtle)] text-[var(--text-secondary)]'
                    }`}
                  >
                    <Star className="w-3.5 h-3.5" />
                  </button>
                  <button
                    type="button"
                    onClick={() =>
                      handleCompanyStatus(c.company_norm, c.company, c.status === 'muted' ? 'neutral' : 'muted')
                    }
                    className={`p-1.5 rounded-lg border ${
                      c.status === 'muted'
                        ? 'border-red-500/40 bg-red-500/15 text-red-400'
                        : 'border-[var(--border-subtle)] text-[var(--text-secondary)]'
                    }`}
                  >
                    <EyeOff className="w-3.5 h-3.5" />
                  </button>
                </div>
              </div>
            ))}
          </div>
        </div>
      )}

      {tab === 'discovery' && (
        <div className="space-y-4">
          <div className="card p-5 space-y-3">
            <div>
              <h2 className="text-sm font-bold">{t.sources.discoveryTitle}</h2>
              <p className="text-xs text-[var(--text-secondary)] mt-0.5">{t.sources.discoverySubtitle}</p>
            </div>
            <div className="flex flex-wrap gap-2">
              <input
                type="text"
                value={discKeyword}
                onChange={(e) => setDiscKeyword(e.target.value)}
                placeholder={t.sources.discoveryKeyword}
                className="input-clean flex-1 min-w-[220px] px-3 py-2 text-xs"
              />
              <button
                type="button"
                disabled={busy}
                onClick={handleRunDiscovery}
                className="btn-zyren px-4 py-2 text-xs inline-flex items-center gap-1.5"
              >
                <Compass className="w-3.5 h-3.5" />
                <span>{busy ? t.common.working : t.sources.runDiscovery}</span>
              </button>
            </div>
          </div>

          <div className="grid md:grid-cols-2 lg:grid-cols-3 gap-3">
            {discovered.map((d) => (
              <div key={d.id} className="card p-4 flex items-center justify-between gap-2">
                <div className="min-w-0">
                  <div className="text-xs font-bold truncate">{d.company_name}</div>
                  <div className="text-[11px] text-indigo-400 font-mono">{d.provider}</div>
                </div>
                <div className="flex items-center gap-1 shrink-0">
                  <button
                    type="button"
                    onClick={() => handleDiscAction(d.id, 'add')}
                    className="btn-zyren px-2.5 py-1 text-[11px] inline-flex items-center gap-1"
                  >
                    <Check className="w-3 h-3" />
                    <span>{t.common.add}</span>
                  </button>
                  <button
                    type="button"
                    onClick={() => handleDiscAction(d.id, 'ignore')}
                    className="btn-ghost p-1.5 text-[var(--text-secondary)]"
                  >
                    <X className="w-3.5 h-3.5" />
                  </button>
                </div>
              </div>
            ))}
          </div>
        </div>
      )}
    </div>
  );
};
