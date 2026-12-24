import { Info } from "lucide-react";
import type { CapabilitiesResponse } from "../types/telemetry";

interface CapabilitiesNoticeProps {
  capabilities: CapabilitiesResponse | null;
}

export function CapabilitiesNotice({ capabilities }: CapabilitiesNoticeProps) {
  if (!capabilities) {
    return null;
  }

  return (
    <section className="rounded-xl border border-slate-800/90 bg-slate-900/75 p-4 text-xs">
      <div className="mb-2 flex items-center gap-2 font-semibold text-slate-200">
        <Info className="h-4 w-4 text-cyan-400" />
        <span>Runtime Capabilities</span>
      </div>

      <div className="space-y-1.5 font-mono text-[11px] text-slate-300">
        <div className="flex justify-between gap-2">
          <span className="text-slate-400">Runtime</span>
          <span>
            {capabilities.python_implementation} {capabilities.python_version}
          </span>
        </div>
        <div className="flex justify-between gap-2">
          <span className="text-slate-400">SQLite</span>
          <span>{capabilities.sqlite_version}</span>
        </div>
        <div className="flex justify-between gap-2">
          <span className="text-slate-400">psutil</span>
          <span className={capabilities.psutil_available ? "text-emerald-300" : "text-rose-300"}>
            {capabilities.psutil_available ? "available" : "unavailable"}
          </span>
        </div>
        <div className="flex justify-between gap-2">
          <span className="text-slate-400">Tachyon 3.15 API</span>
          <span
            className={
              capabilities.tachyon_sampling_available && capabilities.tachyon_sampling_implemented
                ? "text-emerald-300"
                : "text-amber-300"
            }
          >
            {capabilities.tachyon_sampling_available
              ? capabilities.tachyon_sampling_implemented
                ? "available"
                : "detected (adapter pending)"
              : "unavailable"}
          </span>
        </div>
        <div className="flex justify-between gap-2">
          <span className="text-slate-400">py-spy</span>
          <span className={capabilities.py_spy_available ? "text-emerald-300" : "text-amber-300"}>
            {capabilities.py_spy_available
              ? capabilities.py_spy_version || "available"
              : "not installed"}
          </span>
        </div>
        {typeof capabilities.is_elevated === "boolean" && (
          <div className="flex justify-between gap-2">
            <span className="text-slate-400">Privilege</span>
            <span className={capabilities.is_elevated ? "text-emerald-300" : "text-slate-300"}>
              {capabilities.is_elevated ? "elevated (admin/root)" : "standard user"}
            </span>
          </div>
        )}
      </div>

      {capabilities.limitations && capabilities.limitations.length > 0 && (
        <ul className="mt-3 space-y-1 border-t border-slate-800 pt-2.5 text-[11px] text-slate-400">
          {capabilities.limitations.map((item, idx) => (
            <li key={idx} className="leading-relaxed">
              • {item}
            </li>
          ))}
        </ul>
      )}
    </section>
  );
}
