import { AlertCircle, KeyRound, Lock, ShieldCheck, UserPlus } from "lucide-react";
import { useState, type FormEvent } from "react";
import { useAuth } from "../auth/AuthContext";
import { ApiError } from "../services/apiClient";

type AuthScreenMode = "login" | "bootstrap";

export function LoginView() {
  const { login, bootstrapAndLogin, isLoading, sessionNotice, clearNotice } = useAuth();
  const [mode, setMode] = useState<AuthScreenMode>("login");
  const [username, setUsername] = useState("");
  const [password, setPassword] = useState("");
  const [confirmPassword, setConfirmPassword] = useState("");
  const [errorMessage, setErrorMessage] = useState<string | null>(null);
  const [conflictSuggestsLogin, setConflictSuggestsLogin] = useState(false);

  const switchMode = (nextMode: AuthScreenMode) => {
    setMode(nextMode);
    setErrorMessage(null);
    setConflictSuggestsLogin(false);
    setConfirmPassword("");
    clearNotice();
  };

  const handleSubmit = async (e: FormEvent) => {
    e.preventDefault();
    setErrorMessage(null);
    setConflictSuggestsLogin(false);
    clearNotice();

    const cleanUser = username.trim();
    if (!cleanUser) {
      setErrorMessage("Username is required.");
      return;
    }
    if (!password) {
      setErrorMessage("Password is required.");
      return;
    }

    if (mode === "bootstrap") {
      if (cleanUser.length < 3) {
        setErrorMessage("Administrator username must be at least 3 characters.");
        return;
      }
      if (password.length < 8) {
        setErrorMessage("Administrator password must be at least 8 characters.");
        return;
      }
      if (password !== confirmPassword) {
        setErrorMessage("Password confirmation does not match.");
        return;
      }
    }

    try {
      if (mode === "bootstrap") {
        await bootstrapAndLogin(cleanUser, password);
      } else {
        await login(cleanUser, password);
      }
      setPassword("");
      setConfirmPassword("");
    } catch (err) {
      if (err instanceof ApiError) {
        if (mode === "bootstrap" && err.status === 409) {
          setConflictSuggestsLogin(true);
        }
        setErrorMessage(err.message);
      } else {
        setErrorMessage("Unable to reach TachyonPulse authentication service.");
      }
    }
  };

  return (
    <div className="flex min-h-screen items-center justify-center bg-slate-950 px-4 py-8 text-slate-100">
      <div className="w-full max-w-md space-y-5 rounded-2xl border border-slate-800/90 bg-slate-900/90 p-6 shadow-2xl">
        <div className="flex items-start gap-3">
          <div className="rounded-xl border border-cyan-500/30 bg-cyan-500/10 p-2.5 text-cyan-300">
            <ShieldCheck className="h-6 w-6" />
          </div>
          <div>
            <h1 className="text-lg font-semibold text-slate-100">TachyonPulse</h1>
            <p className="text-xs text-slate-400">
              {mode === "login"
                ? "Sign in to access live profiling, sessions, and diagnostics"
                : "Initialize the first administrator account (fresh deployment only)"}
            </p>
          </div>
        </div>

        <div className="grid grid-cols-2 rounded-lg border border-slate-800 bg-slate-950 p-1 text-xs">
          <button
            type="button"
            disabled={isLoading}
            onClick={() => switchMode("login")}
            className={`inline-flex items-center justify-center gap-1.5 rounded-md px-3 py-1.5 font-medium transition ${
              mode === "login"
                ? "bg-cyan-500/20 text-cyan-300"
                : "text-slate-400 hover:text-slate-200"
            }`}
          >
            <KeyRound className="h-3.5 w-3.5" />
            Sign In
          </button>
          <button
            type="button"
            disabled={isLoading}
            onClick={() => switchMode("bootstrap")}
            className={`inline-flex items-center justify-center gap-1.5 rounded-md px-3 py-1.5 font-medium transition ${
              mode === "bootstrap"
                ? "bg-cyan-500/20 text-cyan-300"
                : "text-slate-400 hover:text-slate-200"
            }`}
          >
            <UserPlus className="h-3.5 w-3.5" />
            Admin Bootstrap
          </button>
        </div>

        {sessionNotice && (
          <div
            role="status"
            className="flex items-start gap-2 rounded-lg border border-amber-500/40 bg-amber-950/30 px-3 py-2.5 text-xs text-amber-200"
          >
            <AlertCircle className="mt-0.5 h-4 w-4 shrink-0 text-amber-400" />
            <span>{sessionNotice}</span>
          </div>
        )}

        {errorMessage && (
          <div
            role="alert"
            className="space-y-2 rounded-lg border border-rose-500/40 bg-rose-950/30 px-3 py-2.5 text-xs text-rose-200"
          >
            <div className="flex items-start gap-2">
              <AlertCircle className="mt-0.5 h-4 w-4 shrink-0 text-rose-400" />
              <span>{errorMessage}</span>
            </div>
            {conflictSuggestsLogin && (
              <button
                type="button"
                onClick={() => switchMode("login")}
                className="rounded border border-cyan-500/40 bg-cyan-500/20 px-2.5 py-1 text-[11px] font-medium text-cyan-200 hover:bg-cyan-500/30"
              >
                Switch to Sign In
              </button>
            )}
          </div>
        )}

        <form onSubmit={(e) => void handleSubmit(e)} className="space-y-4">
          <div>
            <label
              htmlFor="auth-username"
              className="mb-1 block text-xs font-medium text-slate-300"
            >
              Username
            </label>
            <input
              id="auth-username"
              type="text"
              autoComplete="username"
              value={username}
              disabled={isLoading}
              onChange={(e) => setUsername(e.target.value)}
              placeholder={mode === "bootstrap" ? "admin (3-64 chars)" : "Enter username"}
              className="w-full rounded-lg border border-slate-700 bg-slate-950 px-3 py-2 text-sm text-slate-100 placeholder:text-slate-500 focus:border-cyan-500/60 focus:outline-none disabled:opacity-60"
            />
          </div>

          <div>
            <label
              htmlFor="auth-password"
              className="mb-1 block text-xs font-medium text-slate-300"
            >
              Password
            </label>
            <input
              id="auth-password"
              type="password"
              autoComplete={mode === "bootstrap" ? "new-password" : "current-password"}
              value={password}
              disabled={isLoading}
              onChange={(e) => setPassword(e.target.value)}
              placeholder={mode === "bootstrap" ? "Minimum 8 characters" : "Enter password"}
              className="w-full rounded-lg border border-slate-700 bg-slate-950 px-3 py-2 text-sm text-slate-100 placeholder:text-slate-500 focus:border-cyan-500/60 focus:outline-none disabled:opacity-60"
            />
          </div>

          {mode === "bootstrap" && (
            <div>
              <label
                htmlFor="auth-confirm-password"
                className="mb-1 block text-xs font-medium text-slate-300"
              >
                Confirm Administrator Password
              </label>
              <input
                id="auth-confirm-password"
                type="password"
                autoComplete="new-password"
                value={confirmPassword}
                disabled={isLoading}
                onChange={(e) => setConfirmPassword(e.target.value)}
                placeholder="Re-enter password"
                className="w-full rounded-lg border border-slate-700 bg-slate-950 px-3 py-2 text-sm text-slate-100 placeholder:text-slate-500 focus:border-cyan-500/60 focus:outline-none disabled:opacity-60"
              />
            </div>
          )}

          <button
            type="submit"
            disabled={isLoading}
            className="inline-flex w-full items-center justify-center gap-2 rounded-lg bg-cyan-600 px-4 py-2 text-sm font-semibold text-white transition hover:bg-cyan-500 disabled:cursor-not-allowed disabled:opacity-60"
          >
            <Lock className="h-4 w-4" />
            {isLoading
              ? mode === "bootstrap"
                ? "Initializing Admin..."
                : "Signing In..."
              : mode === "bootstrap"
                ? "Initialize Admin Account"
                : "Sign In"}
          </button>
        </form>

        <div className="border-t border-slate-800/80 pt-3 text-[11px] leading-relaxed text-slate-500">
          Tokens are kept strictly in browser memory (never persisted in storage or URLs).
          Self-registration is disabled; team accounts are provisioned by administrators.
        </div>
      </div>
    </div>
  );
}
