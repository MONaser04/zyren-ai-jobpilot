import React, { useEffect, useState } from 'react';
import {
  AlertTriangle,
  CheckCircle2,
  Cpu,
  Database,
  KeyRound,
  Mail,
  Plus,
  RotateCcw,
  Sliders,
  Terminal,
  Trash2,
  Zap,
} from 'lucide-react';
import { api, type ScopePreset } from '../api';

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
  const [testResults, setTestResults] = useState<Record<string, string>>({});
  const [confirmAction, setConfirmAction] = useState<string | null>(null);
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

  const load = async () => {
    const [st, pr, ps] = await Promise.all([api.getSettings(), api.getProviders(), api.listPresets()]);
    setSettings(st);
    setProvidersData(pr);
    setPresets(ps.items || []);
  };

  useEffect(() => {
    load().catch(() => {});
  }, []);

  const updateSettingsPatch = async (patch: any) => {
    const updated = await api.putSettings(patch);
    setSettings(updated);
    onNotify(t.common.saved);
  };

  const handleSaveKey = async (envVar: string) => {
    const val = (keyDrafts[envVar] || '').trim();
    if (!val) return;
    await api.saveSecret(envVar, val);
    setKeyDrafts((prev) => ({ ...prev, [envVar]: '' }));
    onNotify(`${envVar} ✓`);
    await load();
  };

  const handleTestProvider = async (providerId: string) => {
    setTestResults((prev) => ({ ...prev, [providerId]: t.common.working }));
    const res = await api.testProvider(providerId);
    setTestResults((prev) => ({
      ...prev,
      [providerId]: res.ok ? `OK (${res.latency_ms}ms)` : `ERR: ${res.detail || 'failed'}`,
    }));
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

      {/* 1. Scoped Auto & Saved Presets */}
      <div className="card p-5 space-y-4">
        <div className="flex items-center gap-2">
          <Sliders className="w-4 h-4 text-indigo-400" />
          <div>
            <h2 className="text-sm font-bold">{t.settings.autoSection}</h2>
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
                  className="p-1 text-[var(--text-secondary)] hover:text-red-400"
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

      {/* 2. Optional Notifications & Connectors */}
      <div className="card p-5 space-y-4">
        <div className="flex items-center gap-2">
          <Mail className="w-4 h-4 text-indigo-400" />
          <div>
            <h2 className="text-sm font-bold">{t.settings.notificationsSection}</h2>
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

      {/* 3. BYO AI Providers & Per-Stage Model Router */}
      <div className="card p-5 space-y-5">
        <div className="flex items-center gap-2">
          <Cpu className="w-4 h-4 text-indigo-400" />
          <div>
            <h2 className="text-sm font-bold">{t.settings.providersSection}</h2>
            <p className="text-xs text-[var(--text-secondary)]">{t.settings.providersSub}</p>
          </div>
        </div>

        <div className="grid md:grid-cols-2 lg:grid-cols-3 gap-3">
          {Object.entries(providersData?.providers || {}).map(([pid, meta]: [string, any]) => {
            const envVar = meta.api_key_env || '';
            return (
              <div key={pid} className="card-elevated p-4 space-y-3 text-xs">
                <div className="flex items-center justify-between gap-2">
                  <div>
                    <div className="font-bold">{meta.label || pid}</div>
                    <div className="text-[10px] font-mono text-[var(--text-secondary)]">{meta.protocol || meta.kind}</div>
                  </div>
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
                      onClick={() => handleSaveKey(envVar)}
                      className="btn-zyren px-2.5 py-1.5 text-[11px] inline-flex items-center gap-1"
                    >
                      <KeyRound className="w-3 h-3" />
                      <span>{t.common.save}</span>
                    </button>
                  </div>
                )}

                <div className="flex items-center justify-between gap-2 pt-1">
                  <button
                    type="button"
                    onClick={() => handleTestProvider(pid)}
                    className="btn-ghost px-3 py-1 text-[11px] inline-flex items-center gap-1"
                  >
                    <Zap className="w-3 h-3 text-indigo-400" />
                    <span>{t.common.test}</span>
                  </button>
                  {testResults[pid] && (
                    <span
                      className={`text-[10px] font-mono truncate ${
                        testResults[pid].startsWith('OK') ? 'text-emerald-400' : 'text-red-400'
                      }`}
                    >
                      {testResults[pid]}
                    </span>
                  )}
                </div>
              </div>
            );
          })}
        </div>

        {/* Per-Stage Routing Matrix */}
        <div className="pt-2 space-y-2.5">
          <h3 className="text-xs font-bold uppercase tracking-wider text-[var(--text-secondary)]">
            {t.settings.routingSection}
          </h3>
          <div className="space-y-2">
            {STAGES.map((stage) => {
              const cfg = providersData?.routing?.[stage] || { enabled: false, primary: { provider: 'nvidia_nim', model: '' } };
              const primProvider = cfg.primary?.provider || 'nvidia_nim';
              const primModel = cfg.primary?.model || '';
              const providerIds = Object.keys(providersData?.providers || {});
              const selectedProv = providersData?.providers?.[primProvider];
              const suggestedModels: string[] = (selectedProv?.models || []).map((m: any) =>
                typeof m === 'string' ? m : m.id,
              );
              return (
                <div
                  key={`${stage}-${primProvider}-${primModel}`}
                  className="card-elevated px-3.5 py-2.5 grid sm:grid-cols-12 gap-2 items-center text-xs"
                >
                  <div className="sm:col-span-3 flex items-center gap-2">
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
                      onChange={(e) => {
                        const np = e.target.value;
                        const models = providersData?.providers?.[np]?.models || [];
                        const firstModel = models[0] ? (typeof models[0] === 'string' ? models[0] : models[0].id) : primModel;
                        handleUpdateRouting(stage, { provider: np, model: firstModel });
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
                  <div className="sm:col-span-6 flex gap-1.5">
                    <input
                      list={`models-${stage}`}
                      defaultValue={primModel}
                      onBlur={(e) => {
                        if (e.target.value && e.target.value !== primModel) {
                          handleUpdateRouting(stage, { model: e.target.value });
                        }
                      }}
                      className="input-clean flex-1 px-2.5 py-1.5 text-xs font-mono"
                    />
                    <datalist id={`models-${stage}`}>
                      {suggestedModels.map((m) => (
                        <option key={m} value={m} />
                      ))}
                    </datalist>
                  </div>
                </div>
              );
            })}
          </div>
        </div>
      </div>

      {/* 4. Data Management & Clean-Slate Reset (Always visible) */}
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
                <span>Database Health & Atomic Backup</span>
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
