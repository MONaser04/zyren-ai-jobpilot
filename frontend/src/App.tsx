import React, { useEffect, useState } from 'react';
import {
  Briefcase,
  FileCheck2,
  Globe,
  Languages,
  LayoutDashboard,
  Moon,
  Settings,
  ShieldCheck,
  Sparkles,
  Sun,
  SlidersHorizontal,
} from 'lucide-react';
import type { LiveEvent, ScopeFilterState } from './api';
import { translations, type Lang } from './i18n/translations';
import { OverviewPage } from './pages/OverviewPage';
import { JobInboxPage } from './pages/JobInboxPage';
import { ApplicationsPage } from './pages/ApplicationsPage';
import { SourcesCompaniesPage } from './pages/SourcesCompaniesPage';
import { CareerVaultPage } from './pages/CareerVaultPage';
import { SettingsProvidersPage } from './pages/SettingsProvidersPage';
import { OnboardingWizard } from './pages/OnboardingWizard';

const DEFAULT_SCOPE: ScopeFilterState = {
  q: '',
  date_mode: 'all',
  relative_hours: 24,
  relative_days: 7,
  specific_dates: [],
  date_from: '',
  date_to: '',
  sources: [],
  company_mode: 'all_unmuted',
  companies: [],
  exclude_companies: [],
  work_modes: [],
  employment_types: [],
  triage_statuses: [],
  tiers: [],
  eligibility_verdicts: [],
  include_noise: true,
  sort: 'newest',
  page: 1,
  page_size: 30,
};

export function App() {
  const [page, setPage] = useState<string>('overview');
  const [lang, setLang] = useState<Lang>(() => (localStorage.getItem('zyren_lang') as Lang) || 'en');
  const [dark, setDark] = useState<boolean>(() => localStorage.getItem('zyren_theme') !== 'light');
  const [advanced, setAdvanced] = useState<boolean>(() => localStorage.getItem('zyren_mode') === 'advanced');
  const [scope, setScope] = useState<ScopeFilterState>(DEFAULT_SCOPE);
  const [liveEvent, setLiveEvent] = useState<LiveEvent | null>(null);
  const [toast, setToast] = useState<string | null>(null);
  const [refreshTick, setRefreshTick] = useState(0);

  const t = translations[lang];
  const isRtl = lang === 'ar';

  useEffect(() => {
    document.documentElement.lang = lang;
    document.documentElement.dir = isRtl ? 'rtl' : 'ltr';
    localStorage.setItem('zyren_lang', lang);
  }, [lang, isRtl]);

  useEffect(() => {
    document.documentElement.classList.toggle('dark', dark);
    localStorage.setItem('zyren_theme', dark ? 'dark' : 'light');
  }, [dark]);

  useEffect(() => {
    localStorage.setItem('zyren_mode', advanced ? 'advanced' : 'simple');
  }, [advanced]);

  // Real-time SSE stream for pipeline progress
  useEffect(() => {
    let es: EventSource | null = null;
    try {
      es = new EventSource('/api/events/stream');
      es.onmessage = (ev) => {
        try {
          const parsed = JSON.parse(ev.data) as LiveEvent;
          if (parsed.type === 'heartbeat') return;
          setLiveEvent(parsed);
          if (
            parsed.type === 'run_completed' ||
            parsed.type === 'draft_ready' ||
            parsed.type === 'run_failed'
          ) {
            setRefreshTick((n) => n + 1);
            setTimeout(() => setLiveEvent(null), 6000);
          }
        } catch {
          // ignore malformed event
        }
      };
    } catch {
      // ignore if SSE unavailable
    }
    return () => {
      es?.close();
    };
  }, []);

  const notify = (msg: string) => {
    setToast(msg);
    setTimeout(() => setToast((cur) => (cur === msg ? null : cur)), 4000);
  };

  const navItems = [
    { id: 'overview', label: t.nav.overview, icon: LayoutDashboard },
    { id: 'inbox', label: t.nav.inbox, icon: Briefcase },
    { id: 'applications', label: t.nav.applications, icon: FileCheck2 },
    { id: 'sources', label: t.nav.sources, icon: Globe },
    { id: 'vault', label: t.nav.vault, icon: ShieldCheck },
    { id: 'settings', label: t.nav.settings, icon: Settings },
  ];

  const handleOpenScopeInInbox = (patch: Partial<ScopeFilterState>) => {
    setScope({ ...DEFAULT_SCOPE, ...patch });
    setPage('inbox');
  };

  return (
    <div className="min-h-screen flex flex-col md:flex-row">
      {/* Sidebar */}
      <aside className="md:w-60 shrink-0 border-b md:border-b-0 md:border-e border-[var(--border-subtle)] bg-[var(--bg-surface)] flex flex-col justify-between">
        <div>
          <div className="px-5 py-5 border-b border-[var(--border-subtle)]">
            <button
              type="button"
              onClick={() => setPage('overview')}
              className="flex items-center gap-2.5 text-start"
            >
              <div className="w-8 h-8 rounded-xl bg-gradient-to-br from-[#d4af37] to-[#9b7815] text-[#090a0d] font-black text-sm flex items-center justify-center shadow">
                Ž
              </div>
              <div>
                <div className="text-sm font-bold tracking-tight leading-tight">{t.brand}</div>
                <div className="text-[10px] text-[var(--text-secondary)]">{t.brandSub}</div>
              </div>
            </button>
          </div>

          <nav className="p-3 space-y-1">
            {navItems.map((item) => {
              const Icon = item.icon;
              const active = page === item.id;
              return (
                <button
                  key={item.id}
                  type="button"
                  onClick={() => setPage(item.id)}
                  className={`w-full flex items-center gap-2.5 px-3 py-2.5 rounded-xl text-xs font-semibold transition ${
                    active
                      ? 'bg-[#d4af37]/15 text-[#d4af37]'
                      : 'text-[var(--text-secondary)] hover:bg-[var(--bg-elevated)] hover:text-[var(--text-primary)]'
                  }`}
                >
                  <Icon className="w-4 h-4 shrink-0" />
                  <span>{item.label}</span>
                </button>
              );
            })}
          </nav>
        </div>

        <div className="p-3 border-t border-[var(--border-subtle)]">
          <button
            type="button"
            onClick={() => setPage('onboarding')}
            className="w-full btn-ghost px-3 py-2 text-xs font-semibold inline-flex items-center justify-center gap-2"
          >
            <Sparkles className="w-3.5 h-3.5 text-[#d4af37]" />
            <span>{t.nav.onboarding}</span>
          </button>
        </div>
      </aside>

      {/* Main Content Area */}
      <div className="flex-1 flex flex-col min-w-0">
        {/* Top Utility Header */}
        <header className="h-14 px-5 border-b border-[var(--border-subtle)] bg-[var(--bg-surface)]/80 backdrop-blur flex items-center justify-between gap-3 sticky top-0 z-30">
          <div className="flex items-center gap-2 min-w-0">
            {liveEvent && (
              <div className="inline-flex items-center gap-2 px-3 py-1 rounded-full bg-[#d4af37]/15 text-[#d4af37] text-[11px] font-medium truncate">
                <span className="w-2 h-2 rounded-full bg-[#d4af37] animate-pulse shrink-0" />
                <span className="truncate">{liveEvent.message}</span>
              </div>
            )}
          </div>

          <div className="flex items-center gap-2 shrink-0">
            {/* Simple / Advanced Toggle */}
            <button
              type="button"
              onClick={() => setAdvanced((v) => !v)}
              className="btn-ghost px-2.5 py-1.5 text-[11px] font-semibold inline-flex items-center gap-1.5"
              title="Toggle Simple / Advanced UI"
            >
              <SlidersHorizontal className="w-3.5 h-3.5 text-[#d4af37]" />
              <span>{advanced ? t.modes.advanced : t.modes.simple}</span>
            </button>

            {/* EN / AR RTL Toggle */}
            <button
              type="button"
              onClick={() => setLang((l) => (l === 'en' ? 'ar' : 'en'))}
              className="btn-ghost px-2.5 py-1.5 text-[11px] font-semibold inline-flex items-center gap-1.5"
              title="Switch English / العربية"
            >
              <Languages className="w-3.5 h-3.5 text-[#d4af37]" />
              <span>{lang === 'en' ? 'العربية' : 'EN'}</span>
            </button>

            {/* Dark / Light Toggle */}
            <button
              type="button"
              onClick={() => setDark((d) => !d)}
              className="btn-ghost p-1.5"
              title="Toggle Dark / Light Theme"
            >
              {dark ? <Sun className="w-4 h-4 text-[#d4af37]" /> : <Moon className="w-4 h-4 text-[#d4af37]" />}
            </button>
          </div>
        </header>

        {/* Page Body */}
        <main className="flex-1 p-5 md:p-6 overflow-y-auto">
          {page === 'overview' && (
            <OverviewPage
              t={t}
              advanced={advanced}
              onNavigate={setPage}
              onOpenScopeInInbox={handleOpenScopeInInbox}
              onNotify={notify}
              refreshTick={refreshTick}
            />
          )}
          {page === 'inbox' && (
            <JobInboxPage
              t={t}
              isRtl={isRtl}
              advanced={advanced}
              scope={scope}
              onScopeChange={(patch) => setScope((prev) => ({ ...prev, ...patch }))}
              onResetScope={() => setScope(DEFAULT_SCOPE)}
              onNavigate={setPage}
              onNotify={notify}
              refreshTick={refreshTick}
            />
          )}
          {page === 'applications' && (
            <ApplicationsPage t={t} onNotify={notify} refreshTick={refreshTick} />
          )}
          {page === 'sources' && (
            <SourcesCompaniesPage t={t} onNotify={notify} refreshTick={refreshTick} />
          )}
          {page === 'vault' && <CareerVaultPage t={t} onNotify={notify} />}
          {page === 'settings' && (
            <SettingsProvidersPage t={t} advanced={advanced} onNotify={notify} />
          )}
          {page === 'onboarding' && (
            <OnboardingWizard
              t={t}
              onComplete={() => {
                setRefreshTick((n) => n + 1);
                setPage('overview');
              }}
              onNotify={notify}
            />
          )}
        </main>
      </div>

      {/* Subtle Floating Toast */}
      {toast && (
        <div
          className={`fixed bottom-5 z-50 px-4 py-2.5 rounded-xl bg-[#111318] border border-[#d4af37]/60 text-[#f3f5f8] text-xs font-medium shadow-2xl ${
            isRtl ? 'left-5' : 'right-5'
          }`}
        >
          {toast}
        </div>
      )}
    </div>
  );
}

export default App;
