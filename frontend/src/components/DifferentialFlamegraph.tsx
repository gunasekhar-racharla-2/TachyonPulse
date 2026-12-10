import * as d3 from "d3";
import { Flame, RotateCcw, Search, ShieldAlert } from "lucide-react";
import { useEffect, useMemo, useRef, useState } from "react";
import type { DiffFlameNode } from "../types/telemetry";
import { shortFilePath } from "../utils/formatters";

interface DifferentialFlamegraphProps {
  tree: DiffFlameNode | null;
  source: "cprofile" | "thread_dumps" | "unavailable";
}

interface PositionedDiffNode {
  id: string;
  node: DiffFlameNode;
  depth: number;
  x0: number;
  x1: number;
}

const FRAME_HEIGHT = 24;
const FRAME_GAP = 1;

function diffColor(node: DiffFlameNode, highlighted: boolean): string {
  if (highlighted) {
    return "#06b6d4";
  }
  if (node.diff_status === "regressed" || node.diff_status === "added") {
    const intensity = Math.min(1, Math.max(0.25, Math.abs(node.pct_change ?? 60) / 100));
    return d3.interpolateRgb("#9f1239", "#f43f5e")(intensity);
  }
  if (node.diff_status === "improved" || node.diff_status === "removed") {
    const intensity = Math.min(1, Math.max(0.25, Math.abs(node.pct_change ?? 50) / 100));
    return d3.interpolateRgb("#065f46", "#10b981")(intensity);
  }
  return "#334155";
}

export function DifferentialFlamegraph({ tree, source }: DifferentialFlamegraphProps) {
  const [zoomNodeId, setZoomNodeId] = useState<string | null>(null);
  const [searchTerm, setSearchTerm] = useState("");
  const [hovered, setHovered] = useState<PositionedDiffNode | null>(null);
  const containerRef = useRef<HTMLDivElement | null>(null);
  const [containerWidth, setContainerWidth] = useState<number>(880);

  useEffect(() => {
    setZoomNodeId(null);
  }, [tree]);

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

  const { nodes, maxDepth, zoomTitle } = useMemo(() => {
    if (!tree || tree.value <= 0) {
      return { nodes: [] as PositionedDiffNode[], maxDepth: 1, zoomTitle: null as string | null };
    }

    const hierarchy = d3
      .hierarchy<DiffFlameNode>(tree)
      .sum((d) => {
        const childSum = d.children.reduce((sum, child) => sum + child.value, 0);
        return Math.max(0, d.value - childSum);
      })
      .sort((a, b) => (b.value ?? 0) - (a.value ?? 0));

    const partition = d3.partition<DiffFlameNode>().size([1, hierarchy.height + 1]);
    const partitioned = partition(hierarchy);
    const descendants = partitioned.descendants();

    const withIds = descendants.map((d) => ({
      node: d,
      id: d
        .ancestors()
        .reverse()
        .map((anc) => anc.data.name)
        .join(" > "),
    }));

    const zoomEntry = zoomNodeId
      ? withIds.find((item) => item.id === zoomNodeId) ?? withIds[0]
      : withIds[0];

    const domainX0 = zoomEntry.node.x0;
    const domainX1 = zoomEntry.node.x1;
    const xScale = d3.scaleLinear().domain([domainX0, domainX1]).range([0, containerWidth]);

    const positioned: PositionedDiffNode[] = [];
    for (const { node, id } of withIds) {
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
        node: node.data,
        depth: node.depth,
        x0,
        x1,
      });
    }

    return {
      nodes: positioned,
      maxDepth: hierarchy.height + 1,
      zoomTitle: zoomNodeId ? zoomEntry.node.data.name : null,
    };
  }, [tree, containerWidth, zoomNodeId]);

  const svgHeight = Math.max(180, maxDepth * (FRAME_HEIGHT + FRAME_GAP) + 12);
  const unit = source === "cprofile" ? "ms" : "samples";
  const query = searchTerm.trim().toLowerCase();

  return (
    <section className="rounded-xl border border-slate-800/90 bg-slate-900/75 p-4">
      <div className="mb-3 flex flex-col gap-3 lg:flex-row lg:items-center lg:justify-between">
        <div>
          <div className="flex items-center gap-2">
            <Flame className="h-4 w-4 text-rose-400" />
            <h3 className="text-sm font-semibold text-slate-100">
              Differential D3 Flamegraph
            </h3>
            <span className="rounded border border-slate-700 bg-slate-800 px-2 py-0.5 font-mono text-[11px] text-slate-300">
              source: {source}
            </span>
          </div>
          <p className="mt-0.5 text-xs text-slate-400">
            Red = Regressed / Added · Green = Improved / Removed · Slate = Unchanged. Click any
            frame to zoom.
          </p>
        </div>

        <div className="flex flex-wrap items-center gap-2">
          <div className="relative">
            <Search className="pointer-events-none absolute left-2.5 top-2 h-3.5 w-3.5 text-slate-500" />
            <input
              type="text"
              value={searchTerm}
              onChange={(e) => setSearchTerm(e.target.value)}
              placeholder="Highlight frame..."
              className="w-44 rounded-lg border border-slate-800 bg-slate-950 py-1 pl-8 pr-2.5 text-xs text-slate-200 placeholder:text-slate-500 focus:border-cyan-500/50 focus:outline-none"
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

      {source === "unavailable" || !tree || nodes.length === 0 ? (
        <div className="flex items-start gap-3 rounded-lg border border-amber-500/30 bg-amber-950/20 p-4 text-xs text-amber-200">
          <ShieldAlert className="mt-0.5 h-4 w-4 shrink-0 text-amber-400" />
          <div>
            <p className="font-semibold">Differential Flamegraph Unavailable</p>
            <p className="mt-1 text-amber-200/80">
              Both sessions must contain compatible cProfile snapshots or manual thread dumps to
              render a differential flamegraph.
            </p>
          </div>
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
            className="w-full overflow-x-auto rounded-lg border border-slate-800 bg-slate-950/80 p-2"
          >
            <svg
              data-testid="diff-flamegraph-svg"
              width={containerWidth}
              height={svgHeight}
              className="block select-none"
            >
              {nodes.map((item) => {
                const width = Math.max(1, item.x1 - item.x0 - 1);
                const y = (maxDepth - 1 - item.depth) * (FRAME_HEIGHT + FRAME_GAP) + 4;
                const isMatch =
                  query.length > 0 &&
                  (item.node.name.toLowerCase().includes(query) ||
                    (item.node.filename ?? "").toLowerCase().includes(query));
                const opacity = query.length > 0 && !isMatch ? 0.35 : 0.95;

                return (
                  <g
                    key={item.id}
                    transform={`translate(${item.x0}, ${y})`}
                    className="cursor-pointer"
                    onClick={() => setZoomNodeId(item.id)}
                    onMouseEnter={() => setHovered(item)}
                    onMouseLeave={() => setHovered(null)}
                  >
                    <rect
                      width={width}
                      height={FRAME_HEIGHT}
                      rx={2}
                      fill={diffColor(item.node, isMatch)}
                      fillOpacity={opacity}
                      stroke="#020617"
                      strokeWidth={0.8}
                    />
                    {width > 48 && (
                      <text
                        x={5}
                        y={16}
                        fill="#f8fafc"
                        fontSize={11}
                        fontFamily="ui-monospace, monospace"
                      >
                        {item.node.name.length > Math.floor(width / 7)
                          ? `${item.node.name.slice(0, Math.max(3, Math.floor(width / 7) - 1))}…`
                          : item.node.name}
                      </text>
                    )}
                  </g>
                );
              })}
            </svg>

            <div className="mt-2 min-h-[2.25rem] rounded border border-slate-800/80 bg-slate-900/90 px-3 py-1.5 text-xs text-slate-300">
              {hovered ? (
                <div className="flex flex-wrap items-center justify-between gap-2">
                  <div>
                    <span className="font-mono font-semibold text-slate-100">
                      {hovered.node.name}
                    </span>
                    {hovered.node.filename && (
                      <span className="ml-2 font-mono text-slate-400">
                        {shortFilePath(hovered.node.filename)}
                        {hovered.node.lineno ? `:${hovered.node.lineno}` : ""}
                      </span>
                    )}
                    {hovered.node.code_line && (
                      <span className="ml-2 font-mono text-cyan-300">
                        ({hovered.node.code_line})
                      </span>
                    )}
                  </div>
                  <div className="font-mono">
                    Base {hovered.node.baseline_value.toFixed(2)} {unit} → Comp{" "}
                    {hovered.node.comparison_value.toFixed(2)} {unit} ·{" "}
                    <span
                      className={
                        hovered.node.delta_value > 0
                          ? "text-rose-300"
                          : hovered.node.delta_value < 0
                            ? "text-emerald-300"
                            : "text-slate-300"
                      }
                    >
                      {hovered.node.delta_value > 0 ? "+" : ""}
                      {hovered.node.delta_value.toFixed(2)} {unit}
                      {hovered.node.pct_change !== null
                        ? ` (${hovered.node.pct_change > 0 ? "+" : ""}${hovered.node.pct_change.toFixed(1)}%)`
                        : ""}
                    </span>
                  </div>
                </div>
              ) : (
                <span className="text-slate-500">
                  Hover any frame to inspect baseline vs. comparison values ({nodes.length} rendered
                  frames).
                </span>
              )}
            </div>
          </div>
        </>
      )}
    </section>
  );
}
