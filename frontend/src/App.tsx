import { Activity, Database, GitCompare } from "lucide-react";
import { Suspense, lazy, useCallback, useEffect, useState } from "react";
import { DashboardPage } from "./pages/DashboardPage";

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

type AppView = "live" | "sessions" | "differential";

function readInitialView(): AppView {
  try {
    const param = new URLSearchParams(window.location.search).get("view");
    if (param === "live" || param === "sessions" || param === "differential") {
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

export function App() {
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

  return (
    <div className="min-h-screen bg-slate-950 text-slate-100">
      <nav className="border-b border-slate-800/80 bg-slate-950/95 px-3 py-2 sm:px-6">
        <div className="mx-auto flex max-w-[1600px] flex-wrap items-center justify-between gap-2 sm:gap-4">
          <span className="font-mono text-xs text-slate-400">
            TachyonPulse Observability Suite
          </span>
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
      </Suspense>
    </div>
  );
}

export default App;
