import { ArrowRight, BookOpen, CheckCircle2, Cpu, Eye, ShieldAlert, X } from "lucide-react";
import { useState } from "react";

const STORAGE_KEY = "tachyonpulse_onboarding_dismissed_v1";

interface OnboardingBannerProps {
  onSelectTab: (tab: "overview" | "flamegraph" | "threads" | "async" | "incidents") => void;
  onNavigateView?: (view: "live" | "sessions" | "differential") => void;
}

function readDismissed(): boolean {
  try {
    return window.localStorage.getItem(STORAGE_KEY) === "1";
  } catch {
    return false;
  }
}

export function OnboardingBanner({ onSelectTab, onNavigateView }: OnboardingBannerProps) {
  const [dismissed, setDismissed] = useState<boolean>(readDismissed);

  const handleDismiss = () => {
    setDismissed(true);
    try {
      window.localStorage.setItem(STORAGE_KEY, "1");
    } catch {
      // Ignore storage failures in restricted browser contexts.
    }
  };

  const handleRestore = () => {
    setDismissed(false);
    try {
      window.localStorage.removeItem(STORAGE_KEY);
    } catch {
      // Ignore storage failures.
    }
  };

  if (dismissed) {
    return (
      <div className="flex justify-end">
        <button
          type="button"
          onClick={handleRestore}
          className="inline-flex items-center gap-1.5 rounded-lg border border-slate-800 bg-slate-900/70 px-2.5 py-1 text-[11px] text-slate-400 hover:border-slate-700 hover:text-slate-200"
        >
          <BookOpen className="h-3 w-3 text-cyan-400" />
          Show Quickstart Guide
        </button>
      </div>
    );
  }

  return (
    <section
      aria-label="TachyonPulse Quickstart Guide"
      className="rounded-xl border border-cyan-500/30 bg-gradient-to-br from-slate-900/95 via-slate-900/90 to-cyan-950/25 p-4 text-xs shadow-sm"
    >
      <div className="flex flex-wrap items-start justify-between gap-3">
        <div className="flex items-center gap-2">
          <BookOpen className="h-4 w-4 text-cyan-400" />
          <h2 className="text-sm font-semibold text-slate-100">
            Getting Started with TachyonPulse Profiling
          </h2>
          <span className="rounded bg-cyan-500/15 px-2 py-0.5 font-mono text-[10px] text-cyan-300">
            QUICKSTART
          </span>
        </div>
        <button
          type="button"
          onClick={handleDismiss}
          aria-label="Dismiss quickstart guide"
          className="inline-flex items-center gap-1 rounded-lg border border-slate-700 bg-slate-800/80 px-2 py-1 text-[11px] text-slate-300 hover:bg-slate-700"
        >
          <X className="h-3 w-3" />
          Dismiss
        </button>
      </div>

      <div className="mt-3 grid grid-cols-1 gap-3 md:grid-cols-2">
        <div className="rounded-lg border border-emerald-500/25 bg-slate-950/60 p-3">
          <div className="flex items-center gap-1.5 font-semibold text-emerald-300">
            <Cpu className="h-3.5 w-3.5" />
            Mode A: In-Process Runtime Profiling
          </div>
          <p className="mt-1 text-slate-300">
            Select the <span className="font-mono text-emerald-300">IN-PROCESS</span> FastAPI PID
            to inspect Python thread stack dumps, coroutine tasks, event-loop lag blockers, and
            on-demand <code className="font-mono text-cyan-300">cProfile</code> flamegraphs.
          </p>
        </div>

        <div className="rounded-lg border border-amber-500/25 bg-slate-950/60 p-3">
          <div className="flex items-center gap-1.5 font-semibold text-amber-300">
            <Eye className="h-3.5 w-3.5" />
            Mode B: External Python PID Monitoring
          </div>
          <p className="mt-1 text-slate-300">
            Select any <span className="font-mono text-slate-200">EXTERNAL</span> or{" "}
            <span className="font-mono text-sky-300">WORKER</span> PID for real OS CPU, RSS memory,
            thread counts, and Watchdog HTTP probes. External stack sampling requires{" "}
            <code className="font-mono text-amber-200">py-spy</code> or Python 3.15{" "}
            <code className="font-mono text-amber-200">profiling.sampling</code>.
          </p>
        </div>
      </div>

      <div className="mt-3 flex flex-wrap items-center gap-2">
        <span className="flex items-center gap-1 text-[11px] font-medium text-slate-400">
          <CheckCircle2 className="h-3.5 w-3.5 text-cyan-400" />
          Recommended workflow:
        </span>
        <button
          type="button"
          onClick={() => onSelectTab("flamegraph")}
          className="inline-flex items-center gap-1 rounded-md border border-slate-700 bg-slate-800/80 px-2.5 py-1 text-[11px] text-slate-200 hover:border-cyan-500/40"
        >
          1. Capture cProfile Flamegraph <ArrowRight className="h-3 w-3" />
        </button>
        <button
          type="button"
          onClick={() => onSelectTab("incidents")}
          className="inline-flex items-center gap-1 rounded-md border border-slate-700 bg-slate-800/80 px-2.5 py-1 text-[11px] text-slate-200 hover:border-cyan-500/40"
        >
          <ShieldAlert className="h-3 w-3 text-rose-400" />
          2. Configure Watchdog Target <ArrowRight className="h-3 w-3" />
        </button>
        {onNavigateView && (
          <>
            <button
              type="button"
              onClick={() => onNavigateView("sessions")}
              className="inline-flex items-center gap-1 rounded-md border border-slate-700 bg-slate-800/80 px-2.5 py-1 text-[11px] text-slate-200 hover:border-cyan-500/40"
            >
              3. Record Sessions &amp; Export <ArrowRight className="h-3 w-3" />
            </button>
            <button
              type="button"
              onClick={() => onNavigateView("differential")}
              className="inline-flex items-center gap-1 rounded-md border border-slate-700 bg-slate-800/80 px-2.5 py-1 text-[11px] text-slate-200 hover:border-cyan-500/40"
            >
              4. Compare Baseline vs. Fix <ArrowRight className="h-3 w-3" />
            </button>
          </>
        )}
      </div>
    </section>
  );
}
