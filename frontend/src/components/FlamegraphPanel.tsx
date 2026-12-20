import * as d3 from "d3";
import { Flame, Play, RotateCcw, Search, ShieldAlert } from "lucide-react";
import { useEffect, useMemo, useRef, useState } from "react";
import { useAuth } from "../auth/AuthContext";
import { ApiError, runCProfileCapture } from "../services/apiClient";
import type { CProfileRunResponse, FlameNode } from "../types/telemetry";
import { shortFilePath } from "../utils/formatters";

interface FlamegraphPanelProps {
  liveFlamegraph: FlameNode | null;
  isCurrentProcess: boolean;
  unavailableReason?: string;
}

interface PositionedNode {
  id: string;
  name: string;
  value: number;
  selfValue: number;
  filename: string | null;
  lineno: number | null;
  codeLine: string | null;
  depth: number;
  x0: number;
  x1: number;
}

const FRAME_HEIGHT = 24;
const FRAME_GAP = 1;

function computeNodeColor(name: string, depth: number, highlighted: boolean): string {
  if (highlighted) {
    return "#06b6d4";
  }
  let hash = 0;
  for (let i = 0; i < name.length; i += 1) {
    hash = (hash * 31 + name.charCodeAt(i)) | 0;
  }
  const t = ((Math.abs(hash) % 100) / 100) * 0.6 + Math.min(depth, 8) * 0.04;
  return d3.interpolateRgb("#b45309", "#f43f5e")(Math.min(1, Math.max(0, t)));
}

export function FlamegraphPanel({
  liveFlamegraph,
  isCurrentProcess,
  unavailableReason,
}: FlamegraphPanelProps) {
  const { canMutate } = useAuth();
  const [sourceMode, setSourceMode] = useState<"live" | "cprofile">("live");
  const [cprofileDuration, setCprofileDuration] = useState<number>(0.5);
  const [cprofileResult, setCprofileResult] = useState<CProfileRunResponse | null>(null);
  const [cprofileLoading, setCprofileLoading] = useState(false);
  const [cprofileError, setCprofileError] = useState<string | null>(null);

  const [zoomNodeId, setZoomNodeId] = useState<string | null>(null);
  const [searchTerm, setSearchTerm] = useState("");
  const [hovered, setHovered] = useState<PositionedNode | null>(null);
  const containerRef = useRef<HTMLDivElement | null>(null);
  const [containerWidth, setContainerWidth] = useState<number>(880);

  useEffect(() => {
    const el = containerRef.current;
    if (!el || typeof ResizeObserver === "undefined") {
      return;
    }
    const observer = new ResizeObserver((entries) => {
      for (const entry of entries) {
        if (entry.contentRect.width > 120) {
          setContainerWidth(Math.floor(entry.contentRect.width));
        }
      }
    });
    observer.observe(el);
    return () => observer.disconnect();
  }, []);

  const activeTree: FlameNode | null =
    sourceMode === "cprofile" ? cprofileResult?.flamegraph ?? null : liveFlamegraph;

  // Reset zoom when switching modes or when active tree root changes significantly.
  useEffect(() => {
    setZoomNodeId(null);
  }, [sourceMode, isCurrentProcess]);

  const { nodes, maxDepth, rootValue, zoomTitle } = useMemo(() => {
    if (!activeTree || activeTree.value <= 0) {
      return { nodes: [] as PositionedNode[], maxDepth: 1, rootValue: 0, zoomTitle: null as string | null };
    }

    const hierarchy = d3
      .hierarchy<FlameNode>(activeTree)
      .sum((d) => {
        const childSum = d.children.reduce((sum, child) => sum + child.value, 0);
        return Math.max(0, d.value - childSum);
      })
      .sort((a, b) => (b.value ?? 0) - (a.value ?? 0));

    const partition = d3.partition<FlameNode>().size([1, hierarchy.height + 1]);
    const partitioned = partition(hierarchy);
    const descendants = partitioned.descendants();

    // Assign deterministic path IDs so zoom persists across live ticks if same frame exists.
    const nodeWithIds = descendants.map((d) => {
      const pathParts = d
        .ancestors()
        .reverse()
        .map((anc) => anc.data.name);
      return { node: d, id: pathParts.join(" > ") };
    });

    const zoomEntry = zoomNodeId
      ? nodeWithIds.find((item) => item.id === zoomNodeId) ?? nodeWithIds[0]
      : nodeWithIds[0];

    const domainX0 = zoomEntry.node.x0;
    const domainX1 = zoomEntry.node.x1;
    const xScale = d3.scaleLinear().domain([domainX0, domainX1]).range([0, containerWidth]);

    const positioned: PositionedNode[] = [];
    for (const { node, id } of nodeWithIds) {
      if (node.x1 <= domainX0 || node.x0 >= domainX1) {
        continue;
      }
      const x0 = Math.max(0, xScale(node.x0));
      const x1 = Math.min(containerWidth, xScale(node.x1));
      if (x1 - x0 < 1.2) {
        continue;
      }
      positioned.push({
        id,
        name: node.data.name,
        value: node.value ?? node.data.value,
        selfValue: node.data.self_value,
        filename: node.data.filename,
        lineno: node.data.lineno,
        codeLine: node.data.code_line,
        depth: node.depth,
        x0,
        x1,
      });
    }

    return {
      nodes: positioned,
      maxDepth: hierarchy.height + 1,
      rootValue: partitioned.value ?? activeTree.value,
      zoomTitle: zoomNodeId ? zoomEntry.node.data.name : null,
    };
  }, [activeTree, containerWidth, zoomNodeId]);

  const handleRunCProfile = async () => {
    setCprofileLoading(true);
    setCprofileError(null);
    try {
      const res = await runCProfileCapture({
        duration_sec: cprofileDuration,
        top_n: 25,
      });
      setCprofileResult(res);
      setSourceMode("cprofile");
      setZoomNodeId(null);
    } catch (err) {
      setCprofileError(
        err instanceof ApiError ? err.message : "Failed to run cProfile capture.",
      );
    } finally {
      setCprofileLoading(false);
    }
  };

  const svgHeight = Math.max(180, maxDepth * (FRAME_HEIGHT + FRAME_GAP) + 12);
  const query = searchTerm.trim().toLowerCase();
  const unitLabel = sourceMode === "cprofile" ? "ms" : "samples";

  return (
    <section className="rounded-xl border border-slate-800/90 bg-slate-900/75 p-4">
      <div className="mb-4 flex flex-col gap-3 lg:flex-row lg:items-center lg:justify-between">
        <div>
          <div className="flex items-center gap-2">
            <Flame className="h-4 w-4 text-orange-400" />
            <h2 className="text-sm font-semibold text-slate-100">
              Interactive D3 Flamegraph
            </h2>
            <span className="rounded border border-slate-700 bg-slate-800 px-2 py-0.5 font-mono text-[11px] text-slate-300">
              {sourceMode === "live" ? "Live Thread Stacks" : "cProfile Hotspots"}
            </span>
          </div>
          <p className="mt-0.5 text-xs text-slate-400">
            Click any stack frame to zoom in; hover to inspect file location, code line, and
            weight.
          </p>
        </div>

        <div className="flex flex-wrap items-center gap-2">
          <div className="inline-flex rounded-lg border border-slate-800 bg-slate-950 p-0.5 text-xs">
            <button
              type="button"
              onClick={() => setSourceMode("live")}
              className={`rounded-md px-2.5 py-1 font-medium transition ${
                sourceMode === "live"
                  ? "bg-cyan-500/20 text-cyan-300"
                  : "text-slate-400 hover:text-slate-200"
              }`}
            >
              Live Stacks
            </button>
            <button
              type="button"
              onClick={() => setSourceMode("cprofile")}
              className={`rounded-md px-2.5 py-1 font-medium transition ${
                sourceMode === "cprofile"
                  ? "bg-orange-500/20 text-orange-300"
                  : "text-slate-400 hover:text-slate-200"
              }`}
            >
              cProfile Capture
            </button>
          </div>

          <div className="flex items-center gap-1.5 rounded-lg border border-slate-800 bg-slate-950 px-2 py-1 text-xs">
            <select
              aria-label="cProfile duration"
              value={cprofileDuration}
              onChange={(e) => setCprofileDuration(Number(e.target.value))}
              className="bg-transparent font-mono text-slate-200 focus:outline-none"
            >
              <option value={0.5} className="bg-slate-900">
                0.5s
              </option>
              <option value={1.0} className="bg-slate-900">
                1.0s
              </option>
              <option value={2.0} className="bg-slate-900">
                2.0s
              </option>
            </select>
            <button
              type="button"
              onClick={handleRunCProfile}
              disabled={cprofileLoading || !isCurrentProcess || !canMutate}
              title={
                !canMutate
                  ? "Viewer role is read-only and cannot start on-demand cProfile captures."
                  : "cProfile traces every Python function call for the selected window and adds active tracing CPU overhead while running."
              }
              className="inline-flex items-center gap-1 rounded bg-orange-500/20 px-2 py-0.5 font-medium text-orange-300 transition hover:bg-orange-500/30 disabled:cursor-not-allowed disabled:opacity-40"
            >
              <Play className="h-3 w-3" />
              {cprofileLoading ? "Profiling..." : "Capture"}
            </button>
          </div>
          <span className="rounded border border-amber-500/25 bg-amber-950/20 px-2 py-0.5 text-[11px] text-amber-200/90">
            On-demand cProfile adds tracing overhead while active
          </span>

          <div className="relative">
            <Search className="pointer-events-none absolute left-2.5 top-2 h-3.5 w-3.5 text-slate-500" />
            <input
              type="text"
              value={searchTerm}
              onChange={(e) => setSearchTerm(e.target.value)}
              placeholder="Highlight frame..."
              className="w-40 rounded-lg border border-slate-800 bg-slate-950 py-1 pl-8 pr-2.5 text-xs text-slate-200 placeholder:text-slate-500 focus:border-cyan-500/50 focus:outline-none"
            />
          </div>

          {zoomNodeId && (
            <button
              type="button"
              onClick={() => setZoomNodeId(null)}
              className="inline-flex items-center gap-1 rounded-lg border border-slate-700 bg-slate-800 px-2.5 py-1 text-xs text-slate-200 hover:bg-slate-700"
            >
              <RotateCcw className="h-3 w-3" />
              Reset Zoom
            </button>
          )}
        </div>
      </div>

      {cprofileError && (
        <div className="mb-3 rounded-lg border border-rose-500/30 bg-rose-950/30 px-3 py-2 text-xs text-rose-300">
          {cprofileError}
        </div>
      )}

      {!isCurrentProcess ? (
        <div className="flex items-start gap-3 rounded-lg border border-amber-500/30 bg-amber-950/20 p-4 text-xs text-amber-200">
          <ShieldAlert className="mt-0.5 h-4 w-4 shrink-0 text-amber-400" />
          <div>
            <p className="font-semibold">
              Flamegraph Unavailable for External PID
            </p>
            <p className="mt-1 text-amber-200/80">
              {unavailableReason ||
                "External stack sampling is unsupported on this runtime without Python 3.15 profiling.sampling or py-spy."}
            </p>
          </div>
        </div>
      ) : sourceMode === "cprofile" && !cprofileResult ? (
        <div className="rounded-lg border border-dashed border-slate-700 bg-slate-950/60 p-8 text-center text-xs text-slate-400">
          Click <span className="font-semibold text-orange-300">Capture</span> to run a
          bounded on-demand <code className="text-slate-200">cProfile</code> window and
          render its D3 hotspot flamegraph.
        </div>
      ) : nodes.length === 0 ? (
        <div className="rounded-lg border border-dashed border-slate-700 bg-slate-950/60 p-8 text-center text-xs text-slate-400">
          No stack frames available yet for flamegraph rendering.
        </div>
      ) : (
        <>
          {zoomTitle && (
            <div className="mb-2 text-xs text-cyan-300">
              Zoomed into: <span className="font-mono">{zoomTitle}</span>
            </div>
          )}
          <div
            ref={containerRef}
            className="relative w-full overflow-x-auto rounded-lg border border-slate-800 bg-slate-950/80 p-2"
          >
            <svg
              data-testid="d3-flamegraph-svg"
              width={containerWidth}
              height={svgHeight}
              className="block select-none"
            >
              {nodes.map((node) => {
                const width = Math.max(1, node.x1 - node.x0 - 1);
                const y = (maxDepth - 1 - node.depth) * (FRAME_HEIGHT + FRAME_GAP) + 4;
                const isMatch =
                  query.length > 0 &&
                  (node.name.toLowerCase().includes(query) ||
                    (node.filename ?? "").toLowerCase().includes(query));
                const opacity = query.length > 0 && !isMatch ? 0.35 : 0.95;
                const fill = computeNodeColor(node.name, node.depth, isMatch);

                return (
                  <g
                    key={node.id}
                    transform={`translate(${node.x0}, ${y})`}
                    className="cursor-pointer"
                    onClick={() => setZoomNodeId(node.id)}
                    onMouseEnter={() => setHovered(node)}
                    onMouseLeave={() => setHovered(null)}
                  >
                    <rect
                      width={width}
                      height={FRAME_HEIGHT}
                      rx={2}
                      fill={fill}
                      fillOpacity={opacity}
                      stroke="#020617"
                      strokeWidth={0.8}
                    />
                    {width > 42 && (
                      <text
                        x={5}
                        y={16}
                        fill="#f8fafc"
                        fontSize={11}
                        fontFamily="ui-monospace, monospace"
                      >
                        {node.name.length > Math.floor(width / 7)
                          ? `${node.name.slice(0, Math.max(3, Math.floor(width / 7) - 1))}…`
                          : node.name}
                      </text>
                    )}
                  </g>
                );
              })}
            </svg>

            <div className="mt-2 min-h-[2.25rem] rounded border border-slate-800/80 bg-slate-900/90 px-3 py-1.5 text-xs text-slate-300">
              {hovered ? (
                <div className="flex flex-wrap items-center justify-between gap-2">
                  <div className="min-w-0">
                    <span className="font-mono font-semibold text-slate-100">
                      {hovered.name}
                    </span>
                    {hovered.filename && (
                      <span className="ml-2 font-mono text-slate-400">
                        {shortFilePath(hovered.filename)}
                        {hovered.lineno ? `:${hovered.lineno}` : ""}
                      </span>
                    )}
                    {hovered.codeLine && (
                      <span className="ml-2 text-cyan-300">· {hovered.codeLine}</span>
                    )}
                  </div>
                  <div className="font-mono text-amber-300">
                    {hovered.value.toFixed(sourceMode === "cprofile" ? 2 : 0)} {unitLabel} (
                    {rootValue > 0 ? ((hovered.value / rootValue) * 100).toFixed(1) : "0.0"}%)
                  </div>
                </div>
              ) : (
                <span className="text-slate-500">
                  Hover a frame to inspect stack details ({nodes.length} rendered frames).
                </span>
              )}
            </div>
          </div>

          {sourceMode === "cprofile" && cprofileResult && (
            <div className="mt-3 overflow-x-auto rounded-lg border border-slate-800 bg-slate-950/60">
              <table className="w-full text-left text-xs">
                <thead className="border-b border-slate-800 text-slate-400">
                  <tr>
                    <th className="px-3 py-2">Function</th>
                    <th className="px-3 py-2">Location</th>
                    <th className="px-3 py-2 text-right">Calls</th>
                    <th className="px-3 py-2 text-right">Self (s)</th>
                    <th className="px-3 py-2 text-right">Cumulative (s)</th>
                  </tr>
                </thead>
                <tbody className="divide-y divide-slate-800/60 font-mono">
                  {cprofileResult.top_functions.slice(0, 10).map((fn, idx) => (
                    <tr key={`${fn.filename}-${fn.lineno}-${idx}`} className="hover:bg-slate-900/60">
                      <td className="px-3 py-1.5 text-slate-200">{fn.function_name}</td>
                      <td className="px-3 py-1.5 text-slate-400">
                        {shortFilePath(fn.filename)}:{fn.lineno}
                      </td>
                      <td className="px-3 py-1.5 text-right text-slate-300">{fn.total_calls}</td>
                      <td className="px-3 py-1.5 text-right text-slate-300">
                        {fn.total_time_sec.toFixed(4)}
                      </td>
                      <td className="px-3 py-1.5 text-right text-orange-300">
                        {fn.cumulative_time_sec.toFixed(4)}
                      </td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          )}
        </>
      )}
    </section>
  );
}
