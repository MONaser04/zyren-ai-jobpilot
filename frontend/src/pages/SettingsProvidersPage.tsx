import React, { useEffect, useState } from 'react';
import {
  AlertTriangle,
  CheckCircle2,
  Cpu,
  Database,
  KeyRound,
  Loader2,
  Mail,
  Plus,
  RefreshCw,
  RotateCcw,
  Sliders,
  Terminal,
  Trash2,
  Zap,
} from 'lucide-react';
import { api, type ScopePreset } from '../api';
import { SearchableModelSelect } from '../components/SearchableModelSelect';

interface SettingsProvidersPageProps {
  t: any;
  advanced: boolean;
  onNotify: (msg: string) => void;
}

const STAGES = [
  'onboarding',
  'decision_gate',
  'embed',
  'rerank',
  'analyzer',
  'drafter',
  'critic',
] as const;

export const SettingsProvidersPage: React.FC<SettingsProvidersPageProps> = ({ t, advanced, onNotify }) => {
  const [settings, setSettings] = useState<any>(null);
  const [providersData, setProvidersData] = useState<{ providers: Record<string, any>; routing: Record<string, any> } | null>(null);
  const [presets, setPresets] = useState<ScopePreset[]>([]);
  const [keyDrafts, setKeyDrafts] = useState<Record<string, string>>({});
  const [testResults, setTestResults] = useState<Record<string, { ok?: boolean; msg: string; testing?: boolean }>>({});
  const [stageTests, setStageTests] = useState<Record<string, { ok?: boolean; msg: string; testing?: boolean }>>({});
  const [liveModels, setLiveModels] = useState<Record<string, { models: string[]; live: boolean; loading: boolean }>>({});
  const [confirmAction, setConfirmAction] = useState<string | null>(null);

  // Add Custom Provider form
  const [showCustomForm, setShowCustomForm] = useState(false);
  const [customProv, setCustomProv] = useState({
    label: '',
    base_url: '',
    protocol: 'openai_compatible',
    api_key: '',
  });
  const [busyCustom, setBusyCustom] = useState(false);

  const [newPreset, setNewPreset] = useState({
    name: '',
    description: '',
    date_mode: 'relative_hours',
    relative_hours: 24,
    relative_days: 7,
    company_mode: 'all_unmuted',
    auto_draft: false,
    is_auto_default: false,
    daily_ai_cap: 25,
    daily_draft_cap: 5,
  });

  const fetchModelsForProvider = async (pid: string, refresh = false) => {
    setLiveModels((prev) => ({
      ...prev,
      [pid]: { models: prev[pid]?.models || [], live: prev[pid]?.live || false, loading: true },
    }));
    try {
      const res = await api.listProviderModels(pid, refresh);
      setLiveModels((prev) => ({
        ...prev,
        [pid]: { models: res.models || [], live: !!res.live, loading: false },
      }));
    } catch {
      setLiveModels((prev) => ({
        ...prev,
        [pid]: { models: prev[pid]?.models || [], live: false, loading: false },
      }));
    }
  };

  const load = async () => {
    const [st, pr, ps] = await Promise.all([api.getSettings(), api.getProviders(), api.listPresets()]);
    setSettings(st);
    setProvidersData(pr);
    setPresets(ps.items || []);

    // Auto-fetch live model catalogs for all configured or local providers
    Object.entries(pr.providers || {}).forEach(([pid, meta]: [string, any]) => {
      if (meta.key_configured || !meta.api_key_env) {
        fetchModelsForProvider(pid, false);
      } else {
        const staticList = (meta.models || []).map((m: any) => (typeof m === 'string' ? m : m.id));
        setLiveModels((prev) => (prev[pid] ? prev : { ...prev, [pid]: { models: staticList, live: false, loading: false } }));
      }
    });
  };

  useEffect(() => {
    load().catch(() => {});
  }, []);

  const updateSettingsPatch = async (patch: any) => {
    const updated = await api.putSettings(patch);
    setSettings(updated);
    onNotify(t.common.saved);
  };

  const handleSaveKey = async (pid: string, envVar: string) => {
    const val = (keyDrafts[envVar] || '').trim();
    if (!val) return;
    await api.saveSecret(envVar, val);
    setKeyDrafts((prev) => ({ ...prev, [envVar]: '' }));
    onNotify(`${envVar} ✓ — loading live models...`);
    await load();
    await fetchModelsForProvider(pid, true);
  };

  const handleTestProvider = async (providerId: string) => {
    setTestResults((prev) => ({ ...prev, [providerId]: { testing: true, msg: t.common.working } }));
    const res = await api.testProvider(providerId);
    setTestResults((prev) => ({
      ...prev,
      [providerId]: {
        ok: res.ok,
        testing: false,
        msg: res.ok ? `OK (${res.latency_ms}ms)` : `ERR: ${res.error || res.detail || 'failed'}`,
      },
    }));
  };

  const handleTestStage = async (stage: string, providerId: string, modelId: string) => {
    setStageTests((prev) => ({ ...prev, [stage]: { testing: true, msg: t.common.working } }));
    const res = await api.testProvider(providerId, modelId, stage);
    setStageTests((prev) => ({
      ...prev,
      [stage]: {
        ok: res.ok,
        testing: false,
        msg: res.ok
          ? `✓ OK (${res.latency_ms}ms)`
          : `✗ ${(res.error || res.detail || 'failed').slice(0, 140)}`,
      },
    }));
  };

  const handleAddCustomProvider = async (e: React.FormEvent) => {
    e.preventDefault();
    if (!customProv.label.trim() || !customProv.base_url.trim()) return;
    setBusyCustom(true);
    try {
      const res = await api.createCustomProvider(customProv);
      const count = res.live_models?.count ?? 0;
      onNotify(`Added ${customProv.label} (${count} models loaded)`);
      setCustomProv({ label: '', base_url: '', protocol: 'openai_compatible', api_key: '' });
      setShowCustomForm(false);
      await load();
      await fetchModelsForProvider(res.provider_id, true);
    } catch (err: any) {
      onNotify(err.message || 'Could not add custom provider');
    } finally {
      setBusyCustom(false);
    }
  };

  const handleDeleteCustomProvider = async (pid: string) => {
    await api.deleteCustomProvider(pid);
    onNotify(`Removed ${pid}`);
    await load();
  };

  const handleUpdateRouting = async (stage: string, patch: { enabled?: boolean; provider?: string; model?: string }) => {
    if (!providersData) return;
    const cur = providersData.routing[stage] || {};
    const curPrimary = cur.primary || { provider: 'nvidia_nim', model: '' };
    const nextPrimary = {
      provider: patch.provider ?? curPrimary.provider,
      model: patch.model ?? curPrimary.model,
    };
    const nextStage = {
      ...cur,
      enabled: patch.enabled ?? cur.enabled,
      primary: nextPrimary,
    };
    await api.putProviders({ routing: { [stage]: nextStage } });
    setStageTests((prev) => {
      const copy = { ...prev };
      delete copy[stage];
      return copy;
    });
    onNotify(`${stage} → ${nextPrimary.provider} / ${nextPrimary.model}`);
    await load();
  };

  const handleCreatePreset = async (e: React.FormEvent) => {
    e.preventDefault();
    if (!newPreset.name.trim()) return;
    const scope: any = {
      date_mode: newPreset.date_mode,
      company_mode: newPreset.company_mode,
    };
    if (newPreset.date_mode === 'relative_hours') scope.relative_hours = Number(newPreset.relative_hours);
    if (newPreset.date_mode === 'relative_days') scope.relative_days = Number(newPreset.relative_days);

    await api.createPreset({
      name: newPreset.name.trim(),
      description: newPreset.description.trim(),
      is_auto_default: newPreset.is_auto_default,
      scope,
      auto_draft: newPreset.auto_draft,
      auto_draft_tiers: ['A'],
      daily_ai_cap: Number(newPreset.daily_ai_cap),
      daily_draft_cap: Number(newPreset.daily_draft_cap),
    });
    setNewPreset({
      name: '',
      description: '',
      date_mode: 'relative_hours',
      relative_hours: 24,
      relative_days: 7,
      company_mode: 'all_unmuted',
      auto_draft: false,
      is_auto_default: false,
      daily_ai_cap: 25,
      daily_draft_cap: 5,
    });
    onNotify(t.common.saved);
    await load();
  };

  const notif = settings?.notifications || {};
  const connectors = settings?.connectors || {};

  const mcpSnippet = JSON.stringify(
    {
      mcpServers: {
        'zyren-jobpilot': {
          command: 'python',
          args: ['-m', 'backend.mcp_server'],
          cwd: '/path/to/zyren-ai-jobpilot',
        },
      },
    },
    null,
    2,
  );

  return (
    <div className="space-y-6 max-w-6xl mx-auto">
      <div>
        <p className="zyren-kicker mb-1">ŽYREN FRAME // SYSTEM &amp; AI ROUTER</p>
        <h1 className="font-display text-2xl font-bold tracking-tight">{t.settings.title}</h1>
        <p className="text-xs text-[var(--text-secondary)] mt-1">{t.settings.subtitle}</p>
      </div>

      {/* 1. BYO AI Providers & Per-Stage Model Router (Promoted First for Instant Access!) */}
      <div className="card p-5 space-y-5">
        <div className="flex flex-wrap items-center justify-between gap-3">
          <div className="flex items-center gap-2">
            <Cpu className="w-4 h-4 text-indigo-400" />
            <div>
              <h2 className="font-display text-sm font-bold">{t.settings.providersSection}</h2>
              <p className="text-xs text-[var(--text-secondary)]">{t.settings.providersSub}</p>
            </div>
          </div>
          <button
            type="button"
            onClick={() => setShowCustomForm((v) => !v)}
            className="btn-zyren px-3.5 py-1.5 text-xs inline-flex items-center gap-1.5"
          >
            <Plus className="w-3.5 h-3.5" />
            <span>Add Custom Provider</span>
          </button>
        </div>

        {/* Add Custom Provider Form (Groq, DeepSeek, Together, vLLM, Any OpenAI-Compatible API) */}
        {showCustomForm && (
          <form onSubmit={handleAddCustomProvider} className="card-elevated p-4 border-indigo-500/40 space-y-3 text-xs">
            <div className="font-mono text-[11px] uppercase tracking-wider text-indigo-400 font-semibold">
              Add Custom AI Provider (auto-fetches all live /models)
            </div>
            <div className="grid sm:grid-cols-2 lg:grid-cols-4 gap-2.5">
              <div>
                <label className="block text-[10px] text-[var(--text-secondary)] mb-1">Provider Name</label>
                <input
                  required
                  value={customProv.label}
                  onChange={(e) => setCustomProv({ ...customProv, label: e.target.value })}
                  placeholder="Groq / DeepSeek / LM Studio"
                  className="input-clean w-full px-3 py-1.5"
                />
              </div>
              <div>
                <label className="block text-[10px] text-[var(--text-secondary)] mb-1">Base URL (e.g. .../v1)</label>
                <input
                  required
                  value={customProv.base_url}
                  onChange={(e) => setCustomProv({ ...customProv, base_url: e.target.value })}
                  placeholder="https://api.groq.com/openai/v1"
                  className="input-clean w-full px-3 py-1.5 font-mono"
                />
              </div>
              <div>
                <label className="block text-[10px] text-[var(--text-secondary)] mb-1">Protocol</label>
                <select
                  value={customProv.protocol}
                  onChange={(e) => setCustomProv({ ...customProv, protocol: e.target.value })}
                  className="input-clean w-full px-2.5 py-1.5"
                >
                  <option value="openai_compatible">OpenAI-Compatible (/v1)</option>
                  <option value="google_gemini">Google Gemini</option>
                  <option value="anthropic">Anthropic</option>
                </select>
              </div>
              <div>
                <label className="block text-[10px] text-[var(--text-secondary)] mb-1">API Key (optional for local)</label>
                <input
                  type="password"
                  value={customProv.api_key}
                  onChange={(e) => setCustomProv({ ...customProv, api_key: e.target.value })}
                  placeholder="sk-..."
                  className="input-clean w-full px-3 py-1.5"
                />
              </div>
            </div>
            <div className="flex justify-end gap-2">
              <button type="button" onClick={() => setShowCustomForm(false)} className="btn-ghost px-3 py-1.5 text-xs">
                {t.common.cancel}
              </button>
              <button type="submit" disabled={busyCustom} className="btn-zyren px-4 py-1.5 text-xs inline-flex items-center gap-1.5">
                {busyCustom ? <Loader2 className="w-3.5 h-3.5 animate-spin" /> : <Plus className="w-3.5 h-3.5" />}
                <span>Save &amp; Fetch Models</span>
              </button>
            </div>
          </form>
        )}

        <div className="grid md:grid-cols-2 lg:grid-cols-3 gap-3">
          {Object.entries(providersData?.providers || {}).map(([pid, meta]: [string, any]) => {
            const envVar = meta.api_key_env || '';
            const lm = liveModels[pid];
            const tr = testResults[pid];
            return (
              <div key={pid} className="card-elevated p-4 space-y-3 text-xs">
                <div className="flex items-start justify-between gap-2">
                  <div className="min-w-0">
                    <div className="font-bold truncate">{meta.label || pid}</div>
                    <div className="text-[10px] font-mono text-[var(--text-secondary)] flex items-center gap-2">
                      <span>{meta.protocol || meta.kind}</span>
                      {lm && (
                        <span className="text-indigo-400">
                          • {lm.loading ? '...' : `${lm.models.length} ${lm.live ? 'live' : ''} models`}
                        </span>
                      )}
                    </div>
                  </div>
                  <div className="flex items-center gap-1 shrink-0">
                    <span
                      className={`px-2 py-0.5 rounded text-[10px] font-semibold ${
                        !envVar
                          ? 'bg-sky-500/15 text-sky-400'
                          : meta.key_configured
                            ? 'bg-emerald-500/15 text-emerald-400'
                            : 'bg-amber-500/15 text-amber-400'
                      }`}
                    >
                      {!envVar
                        ? t.settings.localNoKey
                        : meta.key_configured
                          ? t.settings.configured
                          : t.settings.missingKey}
                    </span>
                    {meta.is_custom && (
                      <button
                        type="button"
                        onClick={() => handleDeleteCustomProvider(pid)}
                        className="p-1 text-[var(--text-secondary)] hover:text-rose-400"
                        title={t.common.delete}
                      >
                        <Trash2 className="w-3.5 h-3.5" />
                      </button>
                    )}
                  </div>
                </div>

                {envVar && (
                  <div className="flex gap-1.5">
                    <input
                      type="password"
                      value={keyDrafts[envVar] || ''}
                      onChange={(e) => setKeyDrafts({ ...keyDrafts, [envVar]: e.target.value })}
                      placeholder={t.settings.enterKey}
                      className="input-clean flex-1 px-2.5 py-1.5 text-[11px]"
                    />
                    <button
                      type="button"
                      onClick={() => handleSaveKey(pid, envVar)}
                      className="btn-zyren px-2.5 py-1.5 text-[11px] inline-flex items-center gap-1"
                    >
                      <KeyRound className="w-3 h-3" />
                      <span>{t.common.save}</span>
                    </button>
                  </div>
                )}

                <div className="flex items-center justify-between gap-2 pt-1">
                  <div className="flex items-center gap-1.5">
                    <button
                      type="button"
                      disabled={tr?.testing}
                      onClick={() => handleTestProvider(pid)}
                      className="btn-ghost px-2.5 py-1 text-[11px] inline-flex items-center gap-1"
                    >
                      {tr?.testing ? <Loader2 className="w-3 h-3 animate-spin" /> : <Zap className="w-3 h-3 text-indigo-400" />}
                      <span>{t.common.test}</span>
                    </button>
                    <button
                      type="button"
                      onClick={() => fetchModelsForProvider(pid, true)}
                      className="btn-ghost p-1.5 text-[11px]"
                      title="Refresh live models list"
                    >
                      <RefreshCw className={`w-3 h-3 text-indigo-400 ${lm?.loading ? 'animate-spin' : ''}`} />
                    </button>
                  </div>
                  {tr && (
                    <span
                      className={`text-[10px] font-mono truncate ${
                        tr.ok ? 'text-emerald-400' : tr.testing ? 'text-indigo-400' : 'text-rose-400'
                      }`}
                    >
                      {tr.msg}
                    </span>
                  )}
                </div>
              </div>
            );
          })}
        </div>

        {/* Per-Stage Routing Matrix with Searchable Live Model Picker & Per-Stage Live Test Button! */}
        <div className="pt-2 space-y-2.5">
          <div className="flex items-center justify-between">
            <h3 className="font-mono text-xs font-bold uppercase tracking-wider text-indigo-400">
              {t.settings.routingSection}
            </h3>
            <span className="text-[11px] text-[var(--text-secondary)]">
              Pick any live model from any provider &amp; click Test right beside each stage.
            </span>
          </div>

          <div className="space-y-2">
            {STAGES.map((stage) => {
              const cfg = providersData?.routing?.[stage] || { enabled: false, primary: { provider: 'nvidia_nim', model: '' } };
              const primProvider = cfg.primary?.provider || 'nvidia_nim';
              const primModel = cfg.primary?.model || '';
              const providerIds = Object.keys(providersData?.providers || {});
              const selectedProv = providersData?.providers?.[primProvider];
              const fallbackStatic: string[] = (selectedProv?.models || []).map((m: any) =>
                typeof m === 'string' ? m : m.id,
              );
              const lm = liveModels[primProvider];
              const availableModels = lm?.models?.length ? lm.models : fallbackStatic;
              const stTest = stageTests[stage];

              return (
                <div key={stage} className="card-elevated px-3.5 py-2.5 space-y-1.5 text-xs">
                  <div className="grid sm:grid-cols-12 gap-2 items-center">
                    <div className="sm:col-span-2 flex items-center gap-2">
                      <input
                        type="checkbox"
                        checked={!!cfg.enabled}
                        onChange={(e) => handleUpdateRouting(stage, { enabled: e.target.checked })}
                        className="accent-indigo-500"
                      />
                      <span className="font-mono font-semibold">{stage}</span>
                    </div>

                    <div className="sm:col-span-3">
                      <select
                        value={primProvider}
                        onChange={async (e) => {
                          const np = e.target.value;
                          let npModels = liveModels[np]?.models || [];
                          if (!npModels.length) {
                            await fetchModelsForProvider(np, false);
                            const staticM = providersData?.providers?.[np]?.models || [];
                            npModels = staticM.map((m: any) => (typeof m === 'string' ? m : m.id));
                          }
                          handleUpdateRouting(stage, { provider: np, model: npModels[0] || primModel });
                        }}
                        className="input-clean w-full px-2.5 py-1.5 text-xs"
                      >
                        {providerIds.map((pid) => (
                          <option key={pid} value={pid}>
                            {providersData?.providers?.[pid]?.label || pid}
                          </option>
                        ))}
                      </select>
                    </div>

                    <div className="sm:col-span-5 flex items-center gap-1.5">
                      <SearchableModelSelect
                        value={primModel}
                        models={availableModels}
                        loading={!!lm?.loading}
                        live={!!lm?.live}
                        onSelect={(m) => handleUpdateRouting(stage, { model: m })}
                        onRefresh={() => fetchModelsForProvider(primProvider, true)}
                      />
                    </div>

                    <div className="sm:col-span-2 flex items-center justify-end gap-1.5">
                      <button
                        type="button"
                        disabled={stTest?.testing || !primModel}
                        onClick={() => handleTestStage(stage, primProvider, primModel)}
                        className="btn-ghost px-3 py-1.5 text-[11px] font-semibold inline-flex items-center gap-1.5 w-full sm:w-auto justify-center"
                      >
                        {stTest?.testing ? (
                          <Loader2 className="w-3.5 h-3.5 animate-spin text-indigo-400" />
                        ) : (
                          <Zap className="w-3.5 h-3.5 text-indigo-400" />
                        )}
                        <span>{t.common.test}</span>
                      </button>
                    </div>
                  </div>

                  {stTest && (
                    <div
                      className={`px-2.5 py-1 rounded-lg font-mono text-[11px] ${
                        stTest.ok
                          ? 'bg-emerald-500/12 text-emerald-400'
                          : stTest.testing
                            ? 'bg-indigo-500/10 text-indigo-300'
                            : 'bg-rose-500/12 text-rose-400'
                      }`}
                    >
                      {stTest.msg}
                    </div>
                  )}
                </div>
              );
            })}
          </div>
        </div>
      </div>

      {/* 2. Scoped Auto & Saved Presets */}
      <div className="card p-5 space-y-4">
        <div className="flex items-center gap-2">
          <Sliders className="w-4 h-4 text-indigo-400" />
          <div>
            <h2 className="font-display text-sm font-bold">{t.settings.autoSection}</h2>
            <p className="text-xs text-[var(--text-secondary)]">{t.settings.autoSub}</p>
          </div>
        </div>

        <div className="grid md:grid-cols-2 gap-3">
          {presets.map((p) => (
            <div key={p.id} className="card-elevated p-3.5 flex items-start justify-between gap-3 text-xs">
              <div className="space-y-1">
                <div className="flex items-center gap-2">
                  <span className="font-bold">{p.name}</span>
                  {p.is_auto_default && (
                    <span className="px-2 py-0.5 rounded-full text-[10px] bg-indigo-500/15 text-indigo-400 font-semibold">
                      {t.settings.autoDefault}
                    </span>
                  )}
                </div>
                <p className="text-[11px] text-[var(--text-secondary)]">{p.description}</p>
                <div className="text-[10px] font-mono text-[var(--text-secondary)]">
                  AI Cap: {p.daily_ai_cap} • Auto-Draft: {p.auto_draft ? `ON (${p.daily_draft_cap})` : 'OFF (Approve-First)'}
                </div>
              </div>
              <div className="flex items-center gap-1 shrink-0">
                {!p.is_auto_default && (
                  <button
                    type="button"
                    onClick={async () => {
                      await api.updatePreset(p.id, { ...p, is_auto_default: true });
                      onNotify(`${p.name} → Default Auto`);
                      await load();
                    }}
                    className="btn-ghost px-2 py-1 text-[10px]"
                  >
                    Set Default
                  </button>
                )}
                <button
                  type="button"
                  onClick={async () => {
                    await api.deletePreset(p.id);
                    await load();
                  }}
                  className="p-1 text-[var(--text-secondary)] hover:text-rose-400"
                >
                  <Trash2 className="w-3.5 h-3.5" />
                </button>
              </div>
            </div>
          ))}
        </div>

        <form onSubmit={handleCreatePreset} className="card-elevated p-4 grid sm:grid-cols-6 gap-2.5 items-end text-xs">
          <div className="sm:col-span-2">
            <label className="block text-[10px] text-[var(--text-secondary)] mb-1">{t.settings.presetName}</label>
            <input
              required
              value={newPreset.name}
              onChange={(e) => setNewPreset({ ...newPreset, name: e.target.value })}
              placeholder="Last 48h Watchlist"
              className="input-clean w-full px-3 py-1.5"
            />
          </div>
          <div>
            <label className="block text-[10px] text-[var(--text-secondary)] mb-1">Time Window</label>
            <select
              value={newPreset.date_mode}
              onChange={(e) => setNewPreset({ ...newPreset, date_mode: e.target.value })}
              className="input-clean w-full px-2 py-1.5"
            >
              <option value="relative_hours">Hours</option>
              <option value="relative_days">Days</option>
              <option value="all">All Dates</option>
            </select>
          </div>
          <div>
            <label className="block text-[10px] text-[var(--text-secondary)] mb-1">
              {newPreset.date_mode === 'relative_days' ? 'Days' : 'Hours'}
            </label>
            <input
              type="number"
              min={1}
              value={newPreset.date_mode === 'relative_days' ? newPreset.relative_days : newPreset.relative_hours}
              onChange={(e) =>
                newPreset.date_mode === 'relative_days'
                  ? setNewPreset({ ...newPreset, relative_days: Number(e.target.value) })
                  : setNewPreset({ ...newPreset, relative_hours: Number(e.target.value) })
              }
              className="input-clean w-full px-2 py-1.5"
            />
          </div>
          <div>
            <label className="block text-[10px] text-[var(--text-secondary)] mb-1">{t.settings.dailyAiCap}</label>
            <input
              type="number"
              min={1}
              value={newPreset.daily_ai_cap}
              onChange={(e) => setNewPreset({ ...newPreset, daily_ai_cap: Number(e.target.value) })}
              className="input-clean w-full px-2 py-1.5"
            />
          </div>
          <button type="submit" className="btn-zyren py-1.5 px-3 inline-flex items-center justify-center gap-1">
            <Plus className="w-3.5 h-3.5" />
            <span>{t.common.add}</span>
          </button>

          <div className="sm:col-span-6 flex flex-wrap items-center gap-4 pt-1 text-[11px] text-[var(--text-secondary)]">
            <label className="inline-flex items-center gap-1.5 cursor-pointer">
              <input
                type="checkbox"
                checked={newPreset.is_auto_default}
                onChange={(e) => setNewPreset({ ...newPreset, is_auto_default: e.target.checked })}
                className="accent-indigo-500"
              />
              <span>{t.settings.autoDefault}</span>
            </label>
            <label className="inline-flex items-center gap-1.5 cursor-pointer">
              <input
                type="checkbox"
                checked={newPreset.auto_draft}
                onChange={(e) => setNewPreset({ ...newPreset, auto_draft: e.target.checked })}
                className="accent-indigo-500"
              />
              <span>{t.settings.autoDraftToggle}</span>
            </label>
          </div>
        </form>
      </div>

      {/* 3. Optional Notifications & Connectors */}
      <div className="card p-5 space-y-4">
        <div className="flex items-center gap-2">
          <Mail className="w-4 h-4 text-indigo-400" />
          <div>
            <h2 className="font-display text-sm font-bold">{t.settings.notificationsSection}</h2>
            <p className="text-xs text-[var(--text-secondary)]">{t.settings.notificationsSub}</p>
          </div>
        </div>

        <div className="grid md:grid-cols-2 gap-3 text-xs">
          <label className="card-elevated p-3.5 flex items-center justify-between gap-3 cursor-pointer">
            <span>{t.settings.gmailDigest}</span>
            <input
              type="checkbox"
              checked={!!notif.gmail_digest_enabled}
              onChange={(e) => updateSettingsPatch({ notifications: { gmail_digest_enabled: e.target.checked } })}
              className="accent-indigo-500 w-4 h-4"
            />
          </label>
          <label className="card-elevated p-3.5 flex items-center justify-between gap-3 cursor-pointer">
            <span>{t.settings.gmailRemote}</span>
            <input
              type="checkbox"
              checked={!!notif.gmail_remote_approval_enabled}
              onChange={(e) =>
                updateSettingsPatch({ notifications: { gmail_remote_approval_enabled: e.target.checked } })
              }
              className="accent-indigo-500 w-4 h-4"
            />
          </label>
          <label className="card-elevated p-3.5 flex items-center justify-between gap-3 cursor-pointer">
            <span>{t.settings.telegramToggle}</span>
            <input
              type="checkbox"
              checked={!!notif.telegram_enabled}
              onChange={(e) => updateSettingsPatch({ notifications: { telegram_enabled: e.target.checked } })}
              className="accent-indigo-500 w-4 h-4"
            />
          </label>
          <label className="card-elevated p-3.5 flex items-center justify-between gap-3 cursor-pointer">
            <span>{t.settings.jobspyToggle}</span>
            <input
              type="checkbox"
              checked={!!connectors.jobspy_guest_enabled}
              onChange={(e) => updateSettingsPatch({ connectors: { jobspy_guest_enabled: e.target.checked } })}
              className="accent-indigo-500 w-4 h-4"
            />
          </label>
        </div>
      </div>

      {/* 4. Data Management & Clean-Slate Reset */}
      <div className="card p-5 space-y-4 border-rose-500/25">
        <div className="flex items-center gap-2">
          <AlertTriangle className="w-4 h-4 text-rose-400" />
          <div>
            <h2 className="font-display text-sm font-bold">{t.settings.dataResetSection}</h2>
            <p className="text-xs text-[var(--text-secondary)]">{t.settings.dataResetSub}</p>
          </div>
        </div>

        <div className="grid sm:grid-cols-3 gap-3">
          {[
            {
              key: 'vault',
              label: t.settings.resetVaultBtn,
              run: async () => {
                await api.resetVault();
                onNotify(t.vault.vaultResetDone);
              },
            },
            {
              key: 'jobs',
              label: t.settings.resetJobsBtn,
              run: async () => {
                await api.resetJobs();
                onNotify('All jobs & applications cleared.');
              },
            },
            {
              key: 'factory',
              label: t.settings.factoryResetBtn,
              run: async () => {
                await api.factoryReset();
                onNotify('Full clean-slate reset completed.');
              },
            },
          ].map((act) => {
            const armed = confirmAction === act.key;
            return (
              <button
                key={act.key}
                type="button"
                onClick={async () => {
                  if (!armed) {
                    setConfirmAction(act.key);
                    setTimeout(() => setConfirmAction((cur) => (cur === act.key ? null : cur)), 5000);
                    return;
                  }
                  setConfirmAction(null);
                  await act.run();
                }}
                className={`px-4 py-2.5 rounded-xl border text-xs font-semibold inline-flex items-center justify-center gap-2 transition ${
                  armed
                    ? 'border-rose-500 bg-rose-500/25 text-rose-200'
                    : 'border-rose-500/30 bg-rose-500/8 text-rose-300 hover:border-rose-400'
                }`}
              >
                <RotateCcw className="w-3.5 h-3.5" />
                <span>{armed ? t.settings.confirmClickAgain : act.label}</span>
              </button>
            );
          })}
        </div>
      </div>

      {/* 5. Advanced: MCP Server & DB Maintenance */}
      {advanced && (
        <div className="grid md:grid-cols-2 gap-4">
          <div className="card p-5 space-y-3">
            <div className="flex items-center gap-2 text-xs font-bold">
              <Terminal className="w-4 h-4 text-indigo-400" />
              <span>{t.settings.mcpSection}</span>
            </div>
            <p className="text-xs text-[var(--text-secondary)]">{t.settings.mcpSub}</p>
            <pre className="card-elevated p-3 text-[11px] font-mono overflow-x-auto">{mcpSnippet}</pre>
          </div>

          <div className="card p-5 flex flex-col justify-between gap-4">
            <div className="space-y-2">
              <div className="flex items-center gap-2 text-xs font-bold">
                <Database className="w-4 h-4 text-indigo-400" />
                <span>Database Health &amp; Atomic Backup</span>
              </div>
              <p className="text-xs text-[var(--text-secondary)]">
                SQLite WAL + FTS5 full-text search index with atomic online backups and stale job pruning.
              </p>
            </div>
            <button
              type="button"
              onClick={async () => {
                const res = await api.triggerMaintenance();
                onNotify(`Maintenance OK (backup: ${res.backup || 'done'})`);
              }}
              className="btn-ghost px-4 py-2.5 text-xs font-semibold inline-flex items-center justify-center gap-2"
            >
              <CheckCircle2 className="w-4 h-4 text-emerald-400" />
              <span>{t.settings.maintenanceBtn}</span>
            </button>
          </div>
        </div>
      )}
    </div>
  );
};
