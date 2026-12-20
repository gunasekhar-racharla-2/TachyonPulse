import { Activity, Database, GitCompare, KeyRound, LogOut, ShieldCheck } from "lucide-react";
import { Suspense, lazy, useCallback, useEffect, useState } from "react";
import { AuthProvider, useAuth } from "./auth/AuthContext";
import { LoginView } from "./components/LoginView";
import { DashboardPage } from "./pages/DashboardPage";
import type { TokenResponse } from "./types/auth";

const DifferentialProfilingPage = lazy(() =>
  import("./pages/DifferentialProfilingPage").then((m) => ({
    default: m.DifferentialProfilingPage,
  })),
);

const SessionsSnapshotsPage = lazy(() =>
  import("./pages/SessionsSnapshotsPage").then((m) => ({
    default: m.SessionsSnapshotsPage,
  })),
);

const AccessSecurityPage = lazy(() =>
  import("./pages/AccessSecurityPage").then((m) => ({
    default: m.AccessSecurityPage,
  })),
);

type AppView = "live" | "sessions" | "differential" | "access";

function readInitialView(): AppView {
  try {
    const param = new URLSearchParams(window.location.search).get("view");
    if (
      param === "live" ||
      param === "sessions" ||
      param === "differential" ||
      param === "access"
    ) {
      return param;
    }
  } catch {
    // Ignore invalid location access in restricted runtimes.
  }
  return "live";
}

function writeViewQuery(nextView: AppView): void {
  try {
    const url = new URL(window.location.href);
    url.searchParams.set("view", nextView);
    window.history.replaceState(null, "", `${url.pathname}${url.search}${url.hash}`);
  } catch {
    // Ignore history errors in restricted runtimes.
  }
}

function AuthenticatedApp() {
  const { isAuthenticated, user, logout, isAdmin } = useAuth();
  const [view, setView] = useState<AppView>(readInitialView);
  const [preselectedSessionId, setPreselectedSessionId] = useState<string | null>(null);

  const selectView = useCallback((nextView: AppView) => {
    setView(nextView);
    writeViewQuery(nextView);
  }, []);

  useEffect(() => {
    const handlePopState = () => {
      setView(readInitialView());
    };
    window.addEventListener("popstate", handlePopState);
    return () => window.removeEventListener("popstate", handlePopState);
  }, []);

  const handleCompareSession = useCallback(
    (sessionId: string) => {
      setPreselectedSessionId(sessionId);
      selectView("differential");
    },
    [selectView],
  );

  if (!isAuthenticated || !user) {
    return <LoginView />;
  }

  return (
    <div className="min-h-screen bg-slate-950 text-slate-100">
      <nav className="border-b border-slate-800/80 bg-slate-950/95 px-3 py-2 sm:px-6">
        <div className="mx-auto flex max-w-[1600px] flex-wrap items-center justify-between gap-2 sm:gap-4">
          <span className="font-mono text-xs text-slate-400">
            TachyonPulse Observability Suite
          </span>
          <div className="flex max-w-full flex-wrap items-center gap-2">
            <div className="flex max-w-full flex-wrap rounded-lg border border-slate-800 bg-slate-900 p-0.5 text-xs">
              <button
                type="button"
                onClick={() => selectView("live")}
                className={`inline-flex items-center gap-1.5 rounded-md px-2.5 py-1 font-medium transition sm:px-3 ${
                  view === "live"
                    ? "bg-cyan-500/20 text-cyan-300"
                    : "text-slate-400 hover:text-slate-200"
                }`}
              >
                <Activity className="h-3.5 w-3.5 shrink-0" />
                Live Monitoring
              </button>
              <button
                type="button"
                onClick={() => selectView("sessions")}
                className={`inline-flex items-center gap-1.5 rounded-md px-2.5 py-1 font-medium transition sm:px-3 ${
                  view === "sessions"
                    ? "bg-cyan-500/20 text-cyan-300"
                    : "text-slate-400 hover:text-slate-200"
                }`}
              >
                <Database className="h-3.5 w-3.5 shrink-0" />
                Sessions & Snapshots
              </button>
              <button
                type="button"
                onClick={() => selectView("differential")}
                className={`inline-flex items-center gap-1.5 rounded-md px-2.5 py-1 font-medium transition sm:px-3 ${
                  view === "differential"
                    ? "bg-cyan-500/20 text-cyan-300"
                    : "text-slate-400 hover:text-slate-200"
                }`}
              >
                <GitCompare className="h-3.5 w-3.5 shrink-0" />
                Differential Profiling
              </button>
              <button
                type="button"
                onClick={() => selectView("access")}
                className={`inline-flex items-center gap-1.5 rounded-md px-2.5 py-1 font-medium transition sm:px-3 ${
                  view === "access"
                    ? "bg-cyan-500/20 text-cyan-300"
                    : "text-slate-400 hover:text-slate-200"
                }`}
              >
                <KeyRound className="h-3.5 w-3.5 shrink-0" />
                {isAdmin ? "Access & Admin" : "API Keys"}
              </button>
            </div>

            <div className="flex items-center gap-2 rounded-lg border border-slate-800 bg-slate-900/90 px-2.5 py-1 text-xs">
              <ShieldCheck className="h-3.5 w-3.5 text-emerald-400" />
              <span className="font-mono text-slate-200" data-testid="auth-username">
                {user.username}
              </span>
              <span
                className={`rounded border px-1.5 py-0.5 font-mono text-[10px] uppercase ${
                  user.role === "admin"
                    ? "border-amber-500/40 bg-amber-500/15 text-amber-200"
                    : user.role === "operator"
                      ? "border-cyan-500/40 bg-cyan-500/15 text-cyan-200"
                      : "border-slate-700 bg-slate-800 text-slate-300"
                }`}
                data-testid="auth-role"
              >
                {user.role}
              </span>
              <button
                type="button"
                onClick={() => void logout()}
                aria-label="Sign Out"
                className="inline-flex items-center gap-1 rounded border border-slate-700 bg-slate-800 px-2 py-0.5 text-[11px] text-slate-300 transition hover:border-rose-500/40 hover:text-rose-200"
              >
                <LogOut className="h-3 w-3" />
                Sign Out
              </button>
            </div>
          </div>
        </div>
      </nav>

      {/* Keep DashboardPage mounted so live WebSocket telemetry continues uninterrupted. */}
      <div className={view === "live" ? "block" : "hidden"}>
        <DashboardPage onNavigateView={selectView} />
      </div>
      <Suspense
        fallback={
          <div className="mx-auto max-w-[1600px] px-4 py-8 text-xs text-slate-400 sm:px-6">
            Loading observability module...
          </div>
        }
      >
        {view === "sessions" && (
          <SessionsSnapshotsPage onCompareSession={handleCompareSession} />
        )}
        {view === "differential" && (
          <DifferentialProfilingPage
            preselectedSessionId={preselectedSessionId}
            onConsumePreselectedSession={() => setPreselectedSessionId(null)}
          />
        )}
        {view === "access" && <AccessSecurityPage />}
      </Suspense>
    </div>
  );
}

export function App({
  initialTokenResponse = null,
}: {
  initialTokenResponse?: TokenResponse | null;
} = {}) {
  return (
    <AuthProvider initialTokenResponse={initialTokenResponse}>
      <AuthenticatedApp />
    </AuthProvider>
  );
}

export default App;
