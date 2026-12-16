"""Differential profiling and performance regression analyzer over SQLite sessions."""

from __future__ import annotations

import uuid
from collections import defaultdict
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Literal

from app.core.config import Settings
from app.core.exceptions import ProfilerValidationError
from app.models.schemas import (
    ComparisonCreateRequest,
    ComparisonResultResponse,
    DiffFlameNode,
    FlameNode,
    FunctionComparisonItem,
    MetricDelta,
    MetricRecord,
    RegressionFinding,
    RegressionThresholds,
    SessionMetricSummary,
    SessionResponse,
    SnapshotResponse,
    ThreadDumpEntry,
)
from app.profiler.flamegraph import build_flamegraph_from_thread_dumps
from app.storage.database import LEGACY_UNOWNED_OWNER_ID
from app.storage.repository import ProfilerRepository

_SEVERITY_ORDER = {"critical": 0, "warning": 1, "improvement": 2, "info": 3}


@dataclass
class _AggregatedFuncStats:
    function_name: str
    filename: str
    lineno: int
    calls: int = 0
    self_time_ms: float = 0.0
    cumulative_time_ms: float = 0.0


def safe_pct_change(baseline: float | None, comparison: float | None) -> float | None:
    """Calculate percentage change safely, returning None for missing or zero baselines."""
    if baseline is None or comparison is None:
        return None
    if baseline == 0:
        return None
    return round(((comparison - baseline) / abs(baseline)) * 100.0, 2)


def _short_file(filename: str) -> str:
    return Path(filename).name if filename else "<unknown>"


def _extract_cprofile_functions(
    snapshots: list[SnapshotResponse],
) -> tuple[dict[tuple[str, int, str], _AggregatedFuncStats], float, int]:
    """Aggregate cProfile top_functions records across all cprofile snapshots of a session."""
    by_key: dict[tuple[str, int, str], _AggregatedFuncStats] = {}
    total_time_ms = 0.0
    total_calls = 0

    for snap in snapshots:
        if snap.snapshot_type != "cprofile":
            continue
        top_fns = snap.payload.get("top_functions") or []
        total_calls += int(snap.payload.get("total_calls") or 0)
        for fn in top_fns:
            filename = str(fn.get("filename") or "<unknown>")
            lineno = int(fn.get("lineno") or 0)
            func_name = str(fn.get("function_name") or "<unknown>")
            calls = int(fn.get("total_calls") or 0)
            self_ms = float(fn.get("total_time_sec") or 0.0) * 1000.0
            cum_ms = float(fn.get("cumulative_time_sec") or 0.0) * 1000.0

            key = (filename, lineno, func_name)
            entry = by_key.get(key)
            if entry is None:
                entry = _AggregatedFuncStats(
                    function_name=func_name,
                    filename=filename,
                    lineno=lineno,
                )
                by_key[key] = entry
            entry.calls += calls
            entry.self_time_ms += self_ms_rounded(self_ms)
            entry.cumulative_time_ms += self_ms_rounded(cum_ms)
            total_time_ms += self_ms_rounded(self_ms)

    return by_key, round(total_time_ms, 4), total_calls


def self_ms_rounded(val: float) -> float:
    return round(val, 6)


def _extract_thread_dumps(snapshots: list[SnapshotResponse]) -> list[ThreadDumpEntry]:
    """Collect thread dumps from manual snapshots if available."""
    dumps: list[ThreadDumpEntry] = []
    for snap in snapshots:
        threads_block = snap.payload.get("threads")
        if not isinstance(threads_block, dict):
            continue
        raw_dumps = threads_block.get("thread_dumps") or []
        for entry in raw_dumps:
            try:
                dumps.append(ThreadDumpEntry.model_validate(entry))
            except Exception:
                continue
    return dumps


def _summarize_session(
    session: SessionResponse,
    metrics: list[MetricRecord],
    snapshots: list[SnapshotResponse],
    cprofile_total_time_ms: float,
    cprofile_total_calls: int,
) -> SessionMetricSummary:
    res_metrics = [m for m in metrics if m.metric_type == "resource"]
    async_metrics = [m for m in metrics if m.metric_type == "async"]
    thread_metrics = [m for m in metrics if m.metric_type == "thread"]

    cpu_vals = [m.cpu_percent for m in res_metrics if m.cpu_percent is not None]
    mem_vals = [m.memory_rss_bytes for m in res_metrics if m.memory_rss_bytes is not None]
    lag_vals = [m.event_loop_lag_ms for m in async_metrics if m.event_loop_lag_ms is not None]
    thread_vals = [
        m.active_threads
        for m in (thread_metrics or res_metrics)
        if m.active_threads is not None
    ]

    cprofile_count = sum(1 for s in snapshots if s.snapshot_type == "cprofile")
    manual_count = sum(1 for s in snapshots if s.snapshot_type == "manual")

    return SessionMetricSummary(
        session_id=session.id,
        session_name=session.name,
        status=session.status,
        target_pid=session.target_pid,
        resource_samples=len(res_metrics),
        async_samples=len(async_metrics),
        thread_samples=len(thread_metrics),
        cprofile_snapshots=cprofile_count,
        manual_snapshots=manual_count,
        avg_cpu_percent=round(sum(cpu_vals) / len(cpu_vals), 3) if cpu_vals else None,
        max_cpu_percent=round(max(cpu_vals), 3) if cpu_vals else None,
        avg_memory_rss_bytes=round(sum(mem_vals) / len(mem_vals), 2) if mem_vals else None,
        max_memory_rss_bytes=max(mem_vals) if mem_vals else None,
        avg_event_loop_lag_ms=round(sum(lag_vals) / len(lag_vals), 3) if lag_vals else None,
        max_event_loop_lag_ms=round(max(lag_vals), 3) if lag_vals else None,
        avg_active_threads=round(sum(thread_vals) / len(thread_vals), 2) if thread_vals else None,
        total_cprofile_time_ms=round(cprofile_total_time_ms, 3) if cprofile_count > 0 else None,
        total_cprofile_calls=cprofile_total_calls if cprofile_count > 0 else None,
    )


def summarize_session_from_storage(
    session: SessionResponse,
    metrics: list[MetricRecord],
    snapshots: list[SnapshotResponse],
) -> SessionMetricSummary:
    """Compute an aggregate performance summary for a single persisted session."""
    _, cprofile_time_ms, cprofile_calls = _extract_cprofile_functions(snapshots)
    return _summarize_session(session, metrics, snapshots, cprofile_time_ms, cprofile_calls)


def _classify_regression_cause(
    *,
    self_delta_ms: float | None,
    cum_delta_ms: float | None,
    calls_pct: float | None,
) -> tuple[str, str]:
    self_d = self_delta_ms or 0.0
    cum_d = cum_delta_ms or 0.0
    if cum_d > 0 and (self_d / cum_d) >= 0.6:
        return (
            "cpu_self_time",
            "Likely cause: Direct CPU self-time computation bottleneck inside this function.",
        )
    if calls_pct is not None and calls_pct >= 25.0:
        return (
            "call_amplification",
            f"Likely cause: Call-count amplification (invocations increased +{calls_pct:.1f}%).",
        )
    return (
        "downstream_wait",
        "Likely cause: Downstream callee latency, blocking sleep, or synchronous wait (cumulative time grew much more than self time).",
    )


def _merge_flame_nodes(
    base_node: FlameNode | None,
    comp_node: FlameNode | None,
    thresholds: RegressionThresholds,
) -> DiffFlameNode:
    """Recursively merge two FlameNode trees into a DiffFlameNode tree."""
    name = (comp_node or base_node).name  # type: ignore[union-attr]
    filename = comp_node.filename if comp_node else (base_node.filename if base_node else None)
    lineno = comp_node.lineno if comp_node else (base_node.lineno if base_node else None)
    code_line = comp_node.code_line if comp_node else (base_node.code_line if base_node else None)

    b_val = round(base_node.value if base_node else 0.0, 4)
    c_val = round(comp_node.value if comp_node else 0.0, 4)
    delta = round(c_val - b_val, 4)
    pct = safe_pct_change(b_val, c_val) if (base_node and comp_node) else None

    b_self = round(base_node.self_value if base_node else 0.0, 4)
    c_self = round(comp_node.self_value if comp_node else 0.0, 4)
    self_delta = round(c_self - b_self, 4)

    if base_node is None:
        status: Literal["regressed", "improved", "unchanged", "added", "removed"] = "added"
    elif comp_node is None:
        status = "removed"
    elif delta > 0 and (pct is not None and pct >= thresholds.exec_time_pct_warning):
        status = "regressed"
    elif delta < 0 and (pct is not None and pct <= -thresholds.exec_time_pct_warning):
        status = "improved"
    else:
        status = "unchanged"

    base_children = {c.name: c for c in (base_node.children if base_node else [])}
    comp_children = {c.name: c for c in (comp_node.children if comp_node else [])}
    all_keys = list(dict.fromkeys([*comp_children.keys(), *base_children.keys()]))

    merged_children = [
        _merge_flame_nodes(base_children.get(k), comp_children.get(k), thresholds)
        for k in all_keys
    ]
    merged_children.sort(key=lambda item: item.value, reverse=True)

    return DiffFlameNode(
        name=name,
        value=round(max(b_val, c_val), 4),
        baseline_value=b_val,
        comparison_value=c_val,
        delta_value=delta,
        pct_change=pct,
        self_baseline_value=b_self,
        self_comparison_value=c_self,
        self_delta_value=self_delta,
        diff_status=status,
        filename=filename,
        lineno=lineno,
        code_line=code_line,
        children=merged_children,
    )


def _build_cprofile_diff_flamegraph(
    items: list[FunctionComparisonItem],
    thresholds: RegressionThresholds,
) -> DiffFlameNode:
    """Build a module-grouped differential flamegraph from function comparisons."""
    by_module: dict[str, list[FunctionComparisonItem]] = defaultdict(list)
    for item in items:
        by_module[_short_file(item.filename)].append(item)

    module_nodes: list[DiffFlameNode] = []
    total_base = 0.0
    total_comp = 0.0

    for mod_name, fns in by_module.items():
        fn_nodes: list[DiffFlameNode] = []
        mod_base = 0.0
        mod_comp = 0.0
        mod_self_base = 0.0
        mod_self_comp = 0.0

        for fn in fns:
            b_cum = fn.baseline_cumulative_time_ms or 0.0
            c_cum = fn.comparison_cumulative_time_ms or 0.0
            b_self = fn.baseline_self_time_ms or 0.0
            c_self = fn.comparison_self_time_ms or 0.0
            mod_base += b_cum
            mod_comp += c_cum
            mod_self_base += b_self
            mod_self_comp += c_self

            fn_nodes.append(
                DiffFlameNode(
                    name=f"{fn.function_name} (:{fn.lineno})",
                    value=round(max(b_cum, c_cum, 0.001), 4),
                    baseline_value=round(b_cum, 4),
                    comparison_value=round(c_cum, 4),
                    delta_value=round(c_cum - b_cum, 4),
                    pct_change=fn.cumulative_time_pct_change,
                    self_baseline_value=round(b_self, 4),
                    self_comparison_value=round(c_self, 4),
                    self_delta_value=round(c_self - b_self, 4),
                    diff_status=fn.status,
                    filename=fn.filename,
                    lineno=fn.lineno,
                    code_line=(
                        f"calls: {fn.baseline_calls or 0} -> {fn.comparison_calls or 0}"
                    ),
                    children=[],
                )
            )

        fn_nodes.sort(key=lambda n: n.value, reverse=True)
        mod_delta = round(mod_comp - mod_base, 4)
        mod_pct = safe_pct_change(mod_base, mod_comp)
        if mod_base == 0 and mod_comp > 0:
            mod_status: Literal["regressed", "improved", "unchanged", "added", "removed"] = "added"
        elif mod_comp == 0 and mod_base > 0:
            mod_status = "removed"
        elif (
            mod_delta >= thresholds.min_time_delta_ms
            and mod_pct is not None
            and mod_pct >= thresholds.exec_time_pct_warning
        ):
            mod_status = "regressed"
        elif (
            mod_delta <= -thresholds.min_time_delta_ms
            and mod_pct is not None
            and mod_pct <= -thresholds.exec_time_pct_warning
        ):
            mod_status = "improved"
        else:
            mod_status = "unchanged"

        total_base += mod_base
        total_comp += mod_comp
        module_nodes.append(
            DiffFlameNode(
                name=mod_name,
                value=round(max(mod_base, mod_comp, 0.001), 4),
                baseline_value=round(mod_base, 4),
                comparison_value=round(mod_comp, 4),
                delta_value=mod_delta,
                pct_change=mod_pct,
                self_baseline_value=round(mod_self_base, 4),
                self_comparison_value=round(mod_self_comp, 4),
                self_delta_value=round(mod_self_comp - mod_self_base, 4),
                diff_status=mod_status,
                filename=fns[0].filename if fns else None,
                children=fn_nodes,
            )
        )

    module_nodes.sort(key=lambda n: n.value, reverse=True)
    root_delta = round(total_comp - total_base, 4)
    root_pct = safe_pct_change(total_base, total_comp)
    root_status: Literal["regressed", "improved", "unchanged", "added", "removed"] = "unchanged"
    if root_delta >= thresholds.min_time_delta_ms and root_pct is not None and root_pct >= thresholds.exec_time_pct_warning:
        root_status = "regressed"
    elif root_delta <= -thresholds.min_time_delta_ms and root_pct is not None and root_pct <= -thresholds.exec_time_pct_warning:
        root_status = "improved"

    return DiffFlameNode(
        name="cProfile Differential Root (ms)",
        value=round(max(total_base, total_comp, 0.001), 4),
        baseline_value=round(total_base, 4),
        comparison_value=round(total_comp, 4),
        delta_value=root_delta,
        pct_change=root_pct,
        diff_status=root_status,
        children=module_nodes,
    )


class DifferentialProfiler:
    """Compares two stored profiling sessions and detects performance regressions."""

    def __init__(self, repository: ProfilerRepository, settings: Settings) -> None:
        self._repo = repository
        self._settings = settings

    def default_thresholds(self) -> RegressionThresholds:
        return RegressionThresholds(
            exec_time_pct_warning=self._settings.regression_exec_time_pct_warning,
            exec_time_pct_critical=self._settings.regression_exec_time_pct_critical,
            min_time_delta_ms=self._settings.regression_min_time_delta_ms,
            call_count_pct_warning=self._settings.regression_call_count_pct_warning,
            call_count_pct_critical=self._settings.regression_call_count_pct_critical,
            cpu_pct_warning=self._settings.regression_cpu_pct_warning,
            cpu_pct_critical=self._settings.regression_cpu_pct_critical,
            memory_pct_warning=self._settings.regression_memory_pct_warning,
            memory_pct_critical=self._settings.regression_memory_pct_critical,
            lag_ms_warning=self._settings.regression_lag_ms_warning,
            lag_ms_critical=self._settings.regression_lag_ms_critical,
        )

    def compare_sessions(
        self,
        request: ComparisonCreateRequest,
        *,
        owner_id: str = LEGACY_UNOWNED_OWNER_ID,
        enforce_session_owner: str | None = None,
    ) -> ComparisonResultResponse:
        """Analyze baseline vs comparison session data from SQLite and persist results."""
        if request.baseline_session_id == request.comparison_session_id:
            raise ProfilerValidationError(
                "Baseline and comparison sessions must be distinct.",
                details={"session_id": request.baseline_session_id},
            )

        thresholds = request.thresholds or self.default_thresholds()
        base_session = self._repo.get_session(
            request.baseline_session_id, owner_id=enforce_session_owner
        )
        comp_session = self._repo.get_session(
            request.comparison_session_id, owner_id=enforce_session_owner
        )

        base_metrics = self._repo.list_metrics(
            base_session.id, limit=1000, owner_id=enforce_session_owner
        )
        comp_metrics = self._repo.list_metrics(
            comp_session.id, limit=1000, owner_id=enforce_session_owner
        )
        base_snapshots = self._repo.list_snapshots(
            session_id=base_session.id, limit=200, owner_id=enforce_session_owner
        )
        comp_snapshots = self._repo.list_snapshots(
            session_id=comp_session.id, limit=200, owner_id=enforce_session_owner
        )

        base_funcs, base_cp_ms, base_cp_calls = _extract_cprofile_functions(base_snapshots)
        comp_funcs, comp_cp_ms, comp_cp_calls = _extract_cprofile_functions(comp_snapshots)

        base_summary = _summarize_session(
            base_session, base_metrics, base_snapshots, base_cp_ms, base_cp_calls
        )
        comp_summary = _summarize_session(
            comp_session, comp_metrics, comp_snapshots, comp_cp_ms, comp_cp_calls
        )

        warnings: list[str] = []
        findings: list[RegressionFinding] = []

        if base_session.status == "active":
            warnings.append(
                f"Baseline session '{base_session.name}' is still active; measurements may be incomplete."
            )
        if comp_session.status == "active":
            warnings.append(
                f"Comparison session '{comp_session.name}' is still active; measurements may be incomplete."
            )
        if base_session.target_pid != comp_session.target_pid:
            warnings.append(
                f"Target PID differs between sessions (baseline PID {base_session.target_pid} vs comparison PID {comp_session.target_pid})."
            )

        has_base_cprofile = base_summary.cprofile_snapshots > 0 and len(base_funcs) > 0
        has_comp_cprofile = comp_summary.cprofile_snapshots > 0 and len(comp_funcs) > 0
        function_comparison_available = has_base_cprofile and has_comp_cprofile

        if not has_base_cprofile or not has_comp_cprofile:
            missing_sides = []
            if not has_base_cprofile:
                missing_sides.append(f"baseline '{base_session.name}'")
            if not has_comp_cprofile:
                missing_sides.append(f"comparison '{comp_session.name}'")
            warnings.append(
                f"cProfile function data missing in {', '.join(missing_sides)}; function-level execution comparison is unavailable."
            )

        # Evaluate session-level metric deltas (CPU, memory, event-loop lag, threads).
        session_deltas = self._compare_session_metrics(
            base_summary, comp_summary, thresholds, findings
        )

        # Evaluate function-level execution metrics when both sessions have cProfile snapshots.
        function_comparisons: list[FunctionComparisonItem] = []
        if function_comparison_available:
            function_comparisons = self._compare_functions(
                base_funcs, comp_funcs, thresholds, findings
            )

        # Build differential flamegraph from real cProfile data or fallback manual thread dumps.
        flamegraph_source: Literal["cprofile", "thread_dumps", "unavailable"] = "unavailable"
        diff_flamegraph: DiffFlameNode | None = None
        if function_comparison_available and function_comparisons:
            flamegraph_source = "cprofile"
            diff_flamegraph = _build_cprofile_diff_flamegraph(function_comparisons, thresholds)
        else:
            base_dumps = _extract_thread_dumps(base_snapshots)
            comp_dumps = _extract_thread_dumps(comp_snapshots)
            if base_dumps and comp_dumps:
                flamegraph_source = "thread_dumps"
                diff_flamegraph = _merge_flame_nodes(
                    build_flamegraph_from_thread_dumps(
                        base_dumps, root_name="Thread Stack Differential"
                    ),
                    build_flamegraph_from_thread_dumps(
                        comp_dumps, root_name="Thread Stack Differential"
                    ),
                    thresholds,
                )
            elif not function_comparison_available:
                warnings.append(
                    "Differential flamegraph is unavailable because matching cProfile or thread-dump snapshots are missing."
                )

        # Determine dataset compatibility status honestly.
        comparable_resource_metrics = any(
            d.status != "unavailable" for d in session_deltas
        )
        if not function_comparison_available and not comparable_resource_metrics:
            compatibility_status: Literal["compatible", "partial", "incompatible"] = "incompatible"
        elif (
            not function_comparison_available
            or base_session.status == "active"
            or comp_session.status == "active"
            or (base_summary.async_samples == 0) != (comp_summary.async_samples == 0)
        ):
            compatibility_status = "partial"
        else:
            compatibility_status = "compatible"

        for idx, warn_text in enumerate(warnings):
            findings.append(
                RegressionFinding(
                    id=f"compat-{idx + 1}",
                    category="dataset_compatibility",
                    severity="info",
                    title="Dataset Compatibility Notice",
                    description=warn_text,
                    subject="session_datasets",
                )
            )

        findings.sort(key=lambda f: _SEVERITY_ORDER.get(f.severity, 99))

        regression_count = sum(
            1 for f in findings if f.severity in ("critical", "warning")
        )
        improvement_count = sum(
            1 for f in findings if f.severity == "improvement"
        )

        if compatibility_status == "incompatible":
            overall_status: Literal["regressed", "improved", "unchanged", "insufficient_data"] = (
                "insufficient_data"
            )
        elif regression_count > 0:
            overall_status = "regressed"
        elif improvement_count > 0:
            overall_status = "improved"
        else:
            overall_status = "unchanged"

        comparison_name = (
            request.name
            or f"{base_session.name} vs {comp_session.name}"
        )

        result = ComparisonResultResponse(
            id=uuid.uuid4().hex,
            name=comparison_name,
            baseline_session_id=base_session.id,
            comparison_session_id=comp_session.id,
            created_at=datetime.now(timezone.utc),
            compatibility_status=compatibility_status,
            overall_status=overall_status,
            regression_count=regression_count,
            improvement_count=improvement_count,
            thresholds_used=thresholds,
            function_comparison_available=function_comparison_available,
            flamegraph_source=flamegraph_source,
            compatibility_warnings=warnings,
            baseline_summary=base_summary,
            comparison_summary=comp_summary,
            session_metric_deltas=session_deltas,
            function_comparisons=function_comparisons,
            findings=findings,
            differential_flamegraph=diff_flamegraph,
        )
        return self._repo.save_comparison(
            result,
            owner_id=owner_id,
            enforce_session_owner=enforce_session_owner,
        )

    def _compare_session_metrics(
        self,
        base: SessionMetricSummary,
        comp: SessionMetricSummary,
        thresholds: RegressionThresholds,
        findings: list[RegressionFinding],
    ) -> list[MetricDelta]:
        deltas: list[MetricDelta] = []

        # 1. Average Process CPU (%)
        deltas.append(
            self._eval_session_metric(
                metric_name="Average Process CPU",
                unit="%",
                base_val=base.avg_cpu_percent,
                comp_val=comp.avg_cpu_percent,
                pct_warn=thresholds.cpu_pct_warning,
                pct_crit=thresholds.cpu_pct_critical,
                min_abs_delta=1.0,
                category="cpu_hotspot",
                findings=findings,
            )
        )

        # 2. Average Memory RSS (MB)
        base_mb = (
            round(base.avg_memory_rss_bytes / (1024 * 1024), 3)
            if base.avg_memory_rss_bytes is not None
            else None
        )
        comp_mb = (
            round(comp.avg_memory_rss_bytes / (1024 * 1024), 3)
            if comp.avg_memory_rss_bytes is not None
            else None
        )
        deltas.append(
            self._eval_session_metric(
                metric_name="Average Memory RSS",
                unit="MB",
                base_val=base_mb,
                comp_val=comp_mb,
                pct_warn=thresholds.memory_pct_warning,
                pct_crit=thresholds.memory_pct_critical,
                min_abs_delta=2.0,
                category="memory",
                findings=findings,
            )
        )

        # 3. Max Event-Loop Lag (ms)
        deltas.append(
            self._eval_session_lag(
                metric_name="Max Event-Loop Lag",
                base_val=base.max_event_loop_lag_ms,
                comp_val=comp.max_event_loop_lag_ms,
                warn_ms=thresholds.lag_ms_warning,
                crit_ms=thresholds.lag_ms_critical,
                findings=findings,
            )
        )

        # 4. Average Active Threads
        deltas.append(
            self._eval_session_metric(
                metric_name="Average Active Threads",
                unit="threads",
                base_val=base.avg_active_threads,
                comp_val=comp.avg_active_threads,
                pct_warn=max(50.0, thresholds.call_count_pct_warning),
                pct_crit=max(100.0, thresholds.call_count_pct_critical),
                min_abs_delta=2.0,
                category="cpu_hotspot",
                findings=findings,
            )
        )

        return deltas

    def _eval_session_metric(
        self,
        *,
        metric_name: str,
        unit: str,
        base_val: float | None,
        comp_val: float | None,
        pct_warn: float,
        pct_crit: float,
        min_abs_delta: float,
        category: Literal["cpu_hotspot", "memory"],
        findings: list[RegressionFinding],
    ) -> MetricDelta:
        if base_val is None or comp_val is None:
            return MetricDelta(
                metric_name=metric_name,
                unit=unit,
                baseline_value=base_val,
                comparison_value=comp_val,
                absolute_change=None,
                percent_change=None,
                status="unavailable",
                severity="info",
            )

        abs_delta = round(comp_val - base_val, 3)
        pct = safe_pct_change(base_val, comp_val)
        status: Literal["regressed", "improved", "unchanged", "unavailable"] = "unchanged"
        severity: Literal["critical", "warning", "info", "improvement"] = "info"

        if abs_delta >= min_abs_delta and (
            (pct is not None and pct >= pct_warn) or (base_val == 0 and comp_val >= min_abs_delta)
        ):
            status = "regressed"
            is_crit = (pct is not None and pct >= pct_crit) or (
                base_val == 0 and comp_val >= min_abs_delta * 2
            )
            severity = "critical" if is_crit else "warning"
            findings.append(
                RegressionFinding(
                    id=f"sess-{category}-{metric_name.lower().replace(' ', '-')}",
                    category=category,
                    severity=severity,
                    title=f"{metric_name} Increased",
                    description=(
                        f"{metric_name} rose from {base_val:.2f} {unit} to {comp_val:.2f} {unit}."
                    ),
                    subject=metric_name,
                    baseline_value=base_val,
                    comparison_value=comp_val,
                    absolute_change=abs_delta,
                    percent_change=pct,
                    unit=unit,
                )
            )
        elif abs_delta <= -min_abs_delta and pct is not None and pct <= -pct_warn:
            status = "improved"
            severity = "improvement"
            findings.append(
                RegressionFinding(
                    id=f"sess-{category}-{metric_name.lower().replace(' ', '-')}",
                    category=category,
                    severity="improvement",
                    title=f"{metric_name} Improved",
                    description=(
                        f"{metric_name} decreased from {base_val:.2f} {unit} to {comp_val:.2f} {unit}."
                    ),
                    subject=metric_name,
                    baseline_value=base_val,
                    comparison_value=comp_val,
                    absolute_change=abs_delta,
                    percent_change=pct,
                    unit=unit,
                )
            )

        return MetricDelta(
            metric_name=metric_name,
            unit=unit,
            baseline_value=base_val,
            comparison_value=comp_val,
            absolute_change=abs_delta,
            percent_change=pct,
            status=status,
            severity=severity,
        )

    def _eval_session_lag(
        self,
        *,
        metric_name: str,
        base_val: float | None,
        comp_val: float | None,
        warn_ms: float,
        crit_ms: float,
        findings: list[RegressionFinding],
    ) -> MetricDelta:
        if base_val is None or comp_val is None:
            return MetricDelta(
                metric_name=metric_name,
                unit="ms",
                baseline_value=base_val,
                comparison_value=comp_val,
                absolute_change=None,
                percent_change=None,
                status="unavailable",
                severity="info",
            )
        abs_delta = round(comp_val - base_val, 3)
        pct = safe_pct_change(base_val, comp_val)
        status: Literal["regressed", "improved", "unchanged", "unavailable"] = "unchanged"
        severity: Literal["critical", "warning", "info", "improvement"] = "info"

        if abs_delta >= warn_ms:
            status = "regressed"
            severity = "critical" if abs_delta >= crit_ms else "warning"
            findings.append(
                RegressionFinding(
                    id="sess-event-loop-lag",
                    category="event_loop_lag",
                    severity=severity,
                    title="Event-Loop Lag Regression Detected",
                    description=(
                        f"Max event-loop lag increased from {base_val:.2f} ms to {comp_val:.2f} ms "
                        f"(+{abs_delta:.2f} ms)."
                    ),
                    subject=metric_name,
                    baseline_value=base_val,
                    comparison_value=comp_val,
                    absolute_change=abs_delta,
                    percent_change=pct,
                    unit="ms",
                )
            )
        elif abs_delta <= -warn_ms:
            status = "improved"
            severity = "improvement"
            findings.append(
                RegressionFinding(
                    id="sess-event-loop-lag",
                    category="event_loop_lag",
                    severity="improvement",
                    title="Event-Loop Lag Improved",
                    description=(
                        f"Max event-loop lag dropped from {base_val:.2f} ms to {comp_val:.2f} ms "
                        f"({abs_delta:.2f} ms)."
                    ),
                    subject=metric_name,
                    baseline_value=base_val,
                    comparison_value=comp_val,
                    absolute_change=abs_delta,
                    percent_change=pct,
                    unit="ms",
                )
            )

        return MetricDelta(
            metric_name=metric_name,
            unit="ms",
            baseline_value=base_val,
            comparison_value=comp_val,
            absolute_change=abs_delta,
            percent_change=pct,
            status=status,
            severity=severity,
        )

    def _compare_functions(
        self,
        base_funcs: dict[tuple[str, int, str], _AggregatedFuncStats],
        comp_funcs: dict[tuple[str, int, str], _AggregatedFuncStats],
        thresholds: RegressionThresholds,
        findings: list[RegressionFinding],
    ) -> list[FunctionComparisonItem]:
        all_keys = set(base_funcs.keys()) | set(comp_funcs.keys())
        items: list[FunctionComparisonItem] = []

        for key in all_keys:
            b = base_funcs.get(key)
            c = comp_funcs.get(key)
            filename, lineno, func_name = key

            b_calls = b.calls if b else None
            c_calls = c.calls if c else None
            calls_delta = (c_calls or 0) - (b_calls or 0)
            calls_pct = safe_pct_change(
                float(b_calls) if b_calls is not None else None,
                float(c_calls) if c_calls is not None else None,
            )

            b_self = round(b.self_time_ms, 3) if b else None
            c_self = round(c.self_time_ms, 3) if c else None
            self_delta = round((c_self or 0.0) - (b_self or 0.0), 3)
            self_pct = safe_pct_change(b_self, c_self)

            b_cum = round(b.cumulative_time_ms, 3) if b else None
            c_cum = round(c.cumulative_time_ms, 3) if c else None
            cum_delta = round((c_cum or 0.0) - (b_cum or 0.0), 3)
            cum_pct = safe_pct_change(b_cum, c_cum)

            status: Literal["regressed", "improved", "unchanged", "added", "removed"] = "unchanged"
            severity: Literal["critical", "warning", "info", "improvement"] = "info"

            if b is None and c is not None:
                status = "added"
                if (c_cum or 0.0) >= thresholds.min_time_delta_ms * 2:
                    severity = (
                        "critical"
                        if (c_cum or 0.0) >= thresholds.min_time_delta_ms * 10
                        else "warning"
                    )
                    cause_key, cause_text = _classify_regression_cause(
                        self_delta_ms=c_self,
                        cum_delta_ms=c_cum,
                        calls_pct=None,
                    )
                    findings.append(
                        RegressionFinding(
                            id=f"fn-added-{func_name}-{lineno}",
                            category="cpu_hotspot",
                            severity=severity,
                            title=f"New CPU Hotspot: {func_name}",
                            description=(
                                f"Function {func_name} ({_short_file(filename)}:{lineno}) appeared in "
                                f"comparison with {c_cum:.2f} ms cumulative time ({c_calls} calls). "
                                f"{cause_text}"
                            ),
                            subject=f"{func_name} ({_short_file(filename)}:{lineno})",
                            baseline_value=0.0,
                            comparison_value=c_cum,
                            absolute_change=c_cum,
                            percent_change=None,
                            unit="ms",
                            supporting_measurements={
                                "filename": filename,
                                "lineno": lineno,
                                "comparison_calls": c_calls,
                                "comparison_self_time_ms": c_self,
                                "likely_cause": cause_key,
                            },
                        )
                    )
            elif c is None and b is not None:
                status = "removed"
                if (b_cum or 0.0) >= thresholds.min_time_delta_ms:
                    severity = "improvement"
                    findings.append(
                        RegressionFinding(
                            id=f"fn-removed-{func_name}-{lineno}",
                            category="execution_time",
                            severity="improvement",
                            title=f"Hotspot Eliminated: {func_name}",
                            description=(
                                f"Function {func_name} ({_short_file(filename)}:{lineno}) was not "
                                f"observed in comparison (saved ~{b_cum:.2f} ms)."
                            ),
                            subject=f"{func_name} ({_short_file(filename)}:{lineno})",
                            baseline_value=b_cum,
                            comparison_value=0.0,
                            absolute_change=round(-(b_cum or 0.0), 3),
                            percent_change=-100.0 if (b_cum or 0.0) > 0 else None,
                            unit="ms",
                        )
                    )
            else:
                # Present in both baseline and comparison.
                time_regressed = (
                    cum_delta >= thresholds.min_time_delta_ms
                    and (
                        (cum_pct is not None and cum_pct >= thresholds.exec_time_pct_warning)
                        or (b_cum == 0.0 and (c_cum or 0.0) >= thresholds.min_time_delta_ms)
                    )
                )
                time_improved = (
                    cum_delta <= -thresholds.min_time_delta_ms
                    and cum_pct is not None
                    and cum_pct <= -thresholds.exec_time_pct_warning
                )
                calls_regressed = (
                    calls_delta >= 5
                    and calls_pct is not None
                    and calls_pct >= thresholds.call_count_pct_warning
                    and (c_cum or 0.0) >= thresholds.min_time_delta_ms * 0.5
                )

                if time_regressed:
                    status = "regressed"
                    is_crit = (
                        cum_pct is not None and cum_pct >= thresholds.exec_time_pct_critical
                    ) or (b_cum == 0.0 and (c_cum or 0.0) >= thresholds.min_time_delta_ms * 5)
                    severity = "critical" if is_crit else "warning"
                    cause_key, cause_text = _classify_regression_cause(
                        self_delta_ms=self_delta,
                        cum_delta_ms=cum_delta,
                        calls_pct=calls_pct,
                    )
                    findings.append(
                        RegressionFinding(
                            id=f"fn-time-{func_name}-{lineno}",
                            category="execution_time",
                            severity=severity,
                            title=f"Execution Time Regression: {func_name}",
                            description=(
                                f"{func_name} ({_short_file(filename)}:{lineno}) cumulative time "
                                f"increased from {b_cum:.2f} ms to {c_cum:.2f} ms (+{cum_delta:.2f} ms"
                                f"{f', +{cum_pct:.1f}%' if cum_pct is not None else ''}). {cause_text}"
                            ),
                            subject=f"{func_name} ({_short_file(filename)}:{lineno})",
                            baseline_value=b_cum,
                            comparison_value=c_cum,
                            absolute_change=cum_delta,
                            percent_change=cum_pct,
                            unit="ms",
                            supporting_measurements={
                                "filename": filename,
                                "lineno": lineno,
                                "baseline_calls": b_calls,
                                "comparison_calls": c_calls,
                                "baseline_self_time_ms": b_self,
                                "comparison_self_time_ms": c_self,
                                "likely_cause": cause_key,
                            },
                        )
                    )
                elif calls_regressed:
                    status = "regressed"
                    is_crit = (
                        calls_pct is not None and calls_pct >= thresholds.call_count_pct_critical
                    )
                    severity = "critical" if is_crit else "warning"
                    findings.append(
                        RegressionFinding(
                            id=f"fn-calls-{func_name}-{lineno}",
                            category="call_count",
                            severity=severity,
                            title=f"Call Count Spike: {func_name}",
                            description=(
                                f"{func_name} ({_short_file(filename)}:{lineno}) calls increased "
                                f"from {b_calls} to {c_calls} (+{calls_delta}, +{calls_pct:.1f}%). "
                                f"Likely cause: Repeated loop invocation or N+1 call amplification."
                            ),
                            subject=f"{func_name} ({_short_file(filename)}:{lineno})",
                            baseline_value=float(b_calls or 0),
                            comparison_value=float(c_calls or 0),
                            absolute_change=float(calls_delta),
                            percent_change=calls_pct,
                            unit="calls",
                            supporting_measurements={
                                "filename": filename,
                                "lineno": lineno,
                                "baseline_cumulative_time_ms": b_cum,
                                "comparison_cumulative_time_ms": c_cum,
                                "likely_cause": "call_amplification",
                            },
                        )
                    )
                elif time_improved:
                    status = "improved"
                    severity = "improvement"
                    findings.append(
                        RegressionFinding(
                            id=f"fn-improved-{func_name}-{lineno}",
                            category="execution_time",
                            severity="improvement",
                            title=f"Execution Time Improved: {func_name}",
                            description=(
                                f"{func_name} ({_short_file(filename)}:{lineno}) cumulative time "
                                f"decreased from {b_cum:.2f} ms to {c_cum:.2f} ms ({cum_delta:.2f} ms, "
                                f"{cum_pct:.1f}%)."
                            ),
                            subject=f"{func_name} ({_short_file(filename)}:{lineno})",
                            baseline_value=b_cum,
                            comparison_value=c_cum,
                            absolute_change=cum_delta,
                            percent_change=cum_pct,
                            unit="ms",
                        )
                    )

            items.append(
                FunctionComparisonItem(
                    function_name=func_name,
                    filename=filename,
                    lineno=lineno,
                    baseline_calls=b_calls,
                    comparison_calls=c_calls,
                    calls_delta=calls_delta,
                    calls_pct_change=calls_pct,
                    baseline_self_time_ms=b_self,
                    comparison_self_time_ms=c_self,
                    self_time_delta_ms=self_delta,
                    self_time_pct_change=self_pct,
                    baseline_cumulative_time_ms=b_cum,
                    comparison_cumulative_time_ms=c_cum,
                    cumulative_time_delta_ms=cum_delta,
                    cumulative_time_pct_change=cum_pct,
                    status=status,
                    severity=severity,
                )
            )

        # Sort by largest absolute cumulative delta impact descending.
        items.sort(
            key=lambda item: abs(item.cumulative_time_delta_ms or 0.0),
            reverse=True,
        )
        return items
