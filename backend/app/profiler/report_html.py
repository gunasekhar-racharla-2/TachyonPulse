"""Standalone HTML comparison report generator for TachyonPulse."""

from __future__ import annotations

import html
from pathlib import Path

from app.models.schemas import (
    ComparisonResultResponse,
    IncidentResponse,
    SessionDetailResponse,
    SnapshotResponse,
)


def _fmt_num(val: float | int | None, suffix: str = "", digits: int = 2) -> str:
    if val is None:
        return "—"
    if isinstance(val, int):
        return f"{val}{suffix}"
    return f"{val:.{digits}f}{suffix}"


def _fmt_delta(val: float | int | None, suffix: str = "", digits: int = 2) -> str:
    if val is None:
        return "—"
    sign = "+" if val > 0 else ""
    if isinstance(val, int):
        return f"{sign}{val}{suffix}"
    return f"{sign}{val:.{digits}f}{suffix}"


def _fmt_pct(val: float | None) -> str:
    if val is None:
        return "—"
    sign = "+" if val > 0 else ""
    return f"{sign}{val:.1f}%"


def _badge_class(status: str) -> str:
    if status in ("critical", "regressed", "added"):
        return "badge-red"
    if status in ("warning",):
        return "badge-amber"
    if status in ("improvement", "improved", "removed"):
        return "badge-green"
    return "badge-slate"


def render_comparison_html_report(result: ComparisonResultResponse) -> str:
    """Render a self-contained, escaped HTML differential profiling report."""
    esc = html.escape

    warnings_html = ""
    if result.compatibility_warnings:
        items = "".join(f"<li>{esc(w)}</li>" for w in result.compatibility_warnings)
        warnings_html = f"""
        <section class="card warn-box">
          <h2>Dataset Compatibility Notices</h2>
          <ul>{items}</ul>
        </section>
        """

    findings_rows = "".join(
        f"""
        <tr>
          <td><span class="badge {_badge_class(f.severity)}">{esc(f.severity.upper())}</span></td>
          <td><code>{esc(f.category)}</code></td>
          <td><strong>{esc(f.title)}</strong><div class="sub">{esc(f.description)}</div></td>
          <td class="num">{_fmt_num(f.baseline_value, f' {esc(f.unit or "")}')}</td>
          <td class="num">{_fmt_num(f.comparison_value, f' {esc(f.unit or "")}')}</td>
          <td class="num">{_fmt_delta(f.absolute_change, f' {esc(f.unit or "")}')} ({_fmt_pct(f.percent_change)})</td>
        </tr>
        """
        for f in result.findings
    ) or '<tr><td colspan="6" class="empty">No regression or improvement findings recorded.</td></tr>'

    session_delta_rows = "".join(
        f"""
        <tr>
          <td>{esc(d.metric_name)}</td>
          <td><span class="badge {_badge_class(d.status)}">{esc(d.status)}</span></td>
          <td class="num">{_fmt_num(d.baseline_value, f' {esc(d.unit)}')}</td>
          <td class="num">{_fmt_num(d.comparison_value, f' {esc(d.unit)}')}</td>
          <td class="num">{_fmt_delta(d.absolute_change, f' {esc(d.unit)}')}</td>
          <td class="num">{_fmt_pct(d.percent_change)}</td>
        </tr>
        """
        for d in result.session_metric_deltas
    )

    fn_rows = "".join(
        f"""
        <tr>
          <td><code>{esc(fn.function_name)}</code><div class="sub">{esc(Path(fn.filename).name)}:{fn.lineno}</div></td>
          <td><span class="badge {_badge_class(fn.status)}">{esc(fn.status)}</span></td>
          <td class="num">{_fmt_num(fn.baseline_calls)} &rarr; {_fmt_num(fn.comparison_calls)} ({_fmt_delta(fn.calls_delta)})</td>
          <td class="num">{_fmt_num(fn.baseline_self_time_ms, ' ms')} &rarr; {_fmt_num(fn.comparison_self_time_ms, ' ms')}</td>
          <td class="num">{_fmt_num(fn.baseline_cumulative_time_ms, ' ms')} &rarr; {_fmt_num(fn.comparison_cumulative_time_ms, ' ms')}</td>
          <td class="num">{_fmt_delta(fn.cumulative_time_delta_ms, ' ms')} ({_fmt_pct(fn.cumulative_time_pct_change)})</td>
        </tr>
        """
        for fn in result.function_comparisons[:100]
    ) or '<tr><td colspan="6" class="empty">Function-level comparison unavailable (requires cProfile snapshots in both sessions).</td></tr>'

    return f"""<!DOCTYPE html>
<html lang="en">
<head>
  <meta charset="UTF-8" />
  <meta name="viewport" content="width=device-width, initial-scale=1.0" />
  <title>TachyonPulse Comparison Report — {esc(result.name)}</title>
  <style>
    :root {{ color-scheme: dark; }}
    body {{
      margin: 0; padding: 32px 24px;
      font-family: -apple-system, BlinkMacSystemFont, "Segoe UI", Roboto, sans-serif;
      background: #020617; color: #e2e8f0; line-height: 1.5;
    }}
    .container {{ max-width: 1200px; margin: 0 auto; }}
    h1 {{ margin: 0 0 6px; font-size: 24px; color: #f8fafc; }}
    h2 {{ margin: 0 0 12px; font-size: 16px; color: #f1f5f9; }}
    .meta {{ color: #94a3b8; font-size: 13px; margin-bottom: 24px; }}
    .grid {{ display: grid; grid-template-columns: repeat(auto-fit, minmax(200px, 1fr)); gap: 12px; margin-bottom: 20px; }}
    .card {{
      background: #0f172a; border: 1px solid #1e293b; border-radius: 10px;
      padding: 16px; margin-bottom: 20px;
    }}
    .kpi-label {{ font-size: 12px; color: #94a3b8; }}
    .kpi-val {{ font-size: 20px; font-weight: 700; margin-top: 4px; font-family: ui-monospace, monospace; }}
    .warn-box {{ border-color: rgba(245, 158, 11, 0.4); background: rgba(120, 53, 15, 0.2); }}
    table {{ width: 100%; border-collapse: collapse; font-size: 13px; }}
    th, td {{ padding: 10px 10px; border-bottom: 1px solid #1e293b; text-align: left; vertical-align: top; }}
    th {{ color: #94a3b8; font-weight: 600; font-size: 12px; text-transform: uppercase; }}
    .num {{ text-align: right; font-family: ui-monospace, monospace; white-space: nowrap; }}
    .sub {{ font-size: 11px; color: #94a3b8; margin-top: 2px; }}
    .empty {{ text-align: center; color: #64748b; padding: 20px; }}
    .badge {{ display: inline-block; padding: 2px 8px; border-radius: 999px; font-size: 11px; font-weight: 600; font-family: ui-monospace, monospace; }}
    .badge-red {{ background: rgba(244, 63, 94, 0.2); color: #fda4af; border: 1px solid rgba(244, 63, 94, 0.4); }}
    .badge-amber {{ background: rgba(245, 158, 11, 0.2); color: #fcd34d; border: 1px solid rgba(245, 158, 11, 0.4); }}
    .badge-green {{ background: rgba(16, 185, 129, 0.2); color: #6ee7b7; border: 1px solid rgba(16, 185, 129, 0.4); }}
    .badge-slate {{ background: rgba(148, 163, 184, 0.15); color: #cbd5e1; border: 1px solid rgba(148, 163, 184, 0.3); }}
    code {{ font-family: ui-monospace, monospace; color: #67e8f9; }}
  </style>
</head>
<body>
  <div class="container">
    <h1>TachyonPulse Differential Profiling Report</h1>
    <div class="meta">
      Comparison: <strong>{esc(result.name)}</strong> · ID: <code>{esc(result.id)}</code> ·
      Generated: {esc(result.created_at.isoformat())}
    </div>

    <div class="grid">
      <div class="card">
        <div class="kpi-label">Overall Status</div>
        <div class="kpi-val">{esc(result.overall_status.upper())}</div>
      </div>
      <div class="card">
        <div class="kpi-label">Compatibility</div>
        <div class="kpi-val">{esc(result.compatibility_status.upper())}</div>
      </div>
      <div class="card">
        <div class="kpi-label">Regressions</div>
        <div class="kpi-val" style="color:#fda4af">{result.regression_count}</div>
      </div>
      <div class="card">
        <div class="kpi-label">Improvements</div>
        <div class="kpi-val" style="color:#6ee7b7">{result.improvement_count}</div>
      </div>
    </div>

    <section class="card">
      <h2>Session Pair Summary</h2>
      <table>
        <thead>
          <tr>
            <th>Role</th><th>Session</th><th>PID</th><th>Status</th>
            <th class="num">Resource Samples</th><th class="num">cProfile Snapshots</th>
          </tr>
        </thead>
        <tbody>
          <tr>
            <td>Baseline</td>
            <td>{esc(result.baseline_summary.session_name)} <code>({esc(result.baseline_summary.session_id[:8])})</code></td>
            <td>{result.baseline_summary.target_pid}</td>
            <td>{esc(result.baseline_summary.status)}</td>
            <td class="num">{result.baseline_summary.resource_samples}</td>
            <td class="num">{result.baseline_summary.cprofile_snapshots}</td>
          </tr>
          <tr>
            <td>Comparison</td>
            <td>{esc(result.comparison_summary.session_name)} <code>({esc(result.comparison_summary.session_id[:8])})</code></td>
            <td>{result.comparison_summary.target_pid}</td>
            <td>{esc(result.comparison_summary.status)}</td>
            <td class="num">{result.comparison_summary.resource_samples}</td>
            <td class="num">{result.comparison_summary.cprofile_snapshots}</td>
          </tr>
        </tbody>
      </table>
    </section>

    {warnings_html}

    <section class="card">
      <h2>Session Resource &amp; Async Metric Deltas</h2>
      <table>
        <thead>
          <tr>
            <th>Metric</th><th>Status</th><th class="num">Baseline</th>
            <th class="num">Comparison</th><th class="num">Abs Delta</th><th class="num">% Change</th>
          </tr>
        </thead>
        <tbody>{session_delta_rows}</tbody>
      </table>
    </section>

    <section class="card">
      <h2>Regression &amp; Improvement Findings</h2>
      <table>
        <thead>
          <tr>
            <th>Severity</th><th>Category</th><th>Finding</th>
            <th class="num">Baseline</th><th class="num">Comparison</th><th class="num">Delta</th>
          </tr>
        </thead>
        <tbody>{findings_rows}</tbody>
      </table>
    </section>

    <section class="card">
      <h2>Function-Level Execution Comparison</h2>
      <table>
        <thead>
          <tr>
            <th>Function</th><th>Status</th><th class="num">Calls</th>
            <th class="num">Self Time</th><th class="num">Cumulative Time</th><th class="num">Delta</th>
          </tr>
        </thead>
        <tbody>{fn_rows}</tbody>
      </table>
    </section>
  </div>
</body>
</html>
"""


def render_diagnostic_snapshot_html_report(
    snapshot: SnapshotResponse,
    incident: IncidentResponse | None = None,
) -> str:
    """Render a standalone, HTML-escaped diagnostic snapshot report."""
    esc = html.escape
    payload = snapshot.payload
    context = payload.get("incident_context") if isinstance(payload.get("incident_context"), dict) else {}
    resources = payload.get("resources") if isinstance(payload.get("resources"), dict) else {}
    async_block = payload.get("async") if isinstance(payload.get("async"), dict) else {}
    threads_block = payload.get("threads") if isinstance(payload.get("threads"), dict) else {}
    unavailable = (
        payload.get("unavailable_capabilities")
        if isinstance(payload.get("unavailable_capabilities"), dict)
        else {}
    )

    proc_res = resources.get("process") if isinstance(resources.get("process"), dict) else {}
    sys_res = resources.get("system") if isinstance(resources.get("system"), dict) else {}

    reason_text = (
        incident.detection_reason
        if incident is not None
        else str(context.get("detection_reason") or "Manual or diagnostic snapshot capture")
    )
    failure_kind = (
        incident.failure_kind
        if incident is not None
        else str(context.get("failure_kind") or snapshot.snapshot_type)
    )

    unavailable_html = ""
    if unavailable:
        items = "".join(
            f"<li><strong>{esc(str(k))}:</strong> {esc(str(v))}</li>"
            for k, v in unavailable.items()
        )
        unavailable_html = f"""
        <section class="card warn-box">
          <h2>Capability Limitations</h2>
          <ul>{items}</ul>
        </section>
        """

    dumps = threads_block.get("thread_dumps") or []
    thread_html_parts: list[str] = []
    for dump in dumps:
        frames = dump.get("frames") or []
        frame_items_list: list[str] = []
        for frame in frames:
            fn_name = esc(str(frame.get("function", "")))
            file_name = esc(Path(str(frame.get("filename", ""))).name)
            lineno = int(frame.get("lineno", 0))
            code_line = frame.get("code_line")
            code_html = f' <span class="sub">{esc(str(code_line))}</span>' if code_line else ""
            frame_items_list.append(f"<li><code>{fn_name}()</code> — {file_name}:{lineno}{code_html}</li>")
        frame_items = "".join(frame_items_list) or '<li class="sub">No frames captured</li>'
        thread_html_parts.append(
            f"""
            <div class="thread-box">
              <div><strong>{esc(str(dump.get('name', 'Thread')))}</strong>
              <code>ident={esc(str(dump.get('ident')))}</code>
              <span class="badge badge-slate">{'daemon' if dump.get('daemon') else 'non-daemon'}</span></div>
              <ol>{frame_items}</ol>
            </div>
            """
        )
    threads_section = (
        "".join(thread_html_parts)
        if thread_html_parts
        else '<p class="empty">No in-process thread dumps included in this snapshot.</p>'
    )

    tasks = async_block.get("tasks") or []
    task_rows = "".join(
        f"""
        <tr>
          <td><code>{esc(str(t.get('name', '')))}</code></td>
          <td><code>{esc(str(t.get('coro_name', '')))}</code></td>
          <td><span class="badge {_badge_class('critical' if t.get('exception_type') else 'slate')}">{esc(str(t.get('state', '')))}</span></td>
          <td class="num">{_fmt_num(t.get('observed_duration_ms'), ' ms')}</td>
          <td>{esc(str(t.get('exception_type') or '—'))}</td>
        </tr>
        """
        for t in tasks[:40]
    ) or '<tr><td colspan="5" class="empty">No coroutine task records in this snapshot.</td></tr>'

    rss_mb = (
        round(float(proc_res["memory_rss_bytes"]) / (1024 * 1024), 2)
        if isinstance(proc_res.get("memory_rss_bytes"), (int, float))
        else None
    )

    return f"""<!DOCTYPE html>
<html lang="en">
<head>
  <meta charset="UTF-8" />
  <meta name="viewport" content="width=device-width, initial-scale=1.0" />
  <title>TachyonPulse Diagnostic Snapshot — {esc(snapshot.label)}</title>
  <style>
    :root {{ color-scheme: dark; }}
    body {{
      margin: 0; padding: 32px 24px;
      font-family: -apple-system, BlinkMacSystemFont, "Segoe UI", Roboto, sans-serif;
      background: #020617; color: #e2e8f0; line-height: 1.5;
    }}
    .container {{ max-width: 1150px; margin: 0 auto; }}
    h1 {{ margin: 0 0 6px; font-size: 24px; color: #f8fafc; }}
    h2 {{ margin: 0 0 12px; font-size: 16px; color: #f1f5f9; }}
    .meta {{ color: #94a3b8; font-size: 13px; margin-bottom: 20px; }}
    .grid {{ display: grid; grid-template-columns: repeat(auto-fit, minmax(190px, 1fr)); gap: 12px; margin-bottom: 20px; }}
    .card {{ background: #0f172a; border: 1px solid #1e293b; border-radius: 10px; padding: 16px; margin-bottom: 20px; }}
    .warn-box {{ border-color: rgba(245, 158, 11, 0.4); background: rgba(120, 53, 15, 0.2); }}
    .kpi-label {{ font-size: 12px; color: #94a3b8; }}
    .kpi-val {{ font-size: 19px; font-weight: 700; margin-top: 4px; font-family: ui-monospace, monospace; }}
    .thread-box {{ border: 1px solid #1e293b; border-radius: 8px; padding: 12px; margin-bottom: 10px; background: #020617; }}
    table {{ width: 100%; border-collapse: collapse; font-size: 13px; }}
    th, td {{ padding: 8px 10px; border-bottom: 1px solid #1e293b; text-align: left; }}
    th {{ color: #94a3b8; font-size: 12px; text-transform: uppercase; }}
    .num {{ text-align: right; font-family: ui-monospace, monospace; }}
    .sub {{ font-size: 12px; color: #94a3b8; }}
    .empty {{ text-align: center; color: #64748b; padding: 16px; }}
    .badge {{ display: inline-block; padding: 2px 8px; border-radius: 999px; font-size: 11px; font-family: ui-monospace, monospace; }}
    .badge-red {{ background: rgba(244, 63, 94, 0.2); color: #fda4af; }}
    .badge-slate {{ background: rgba(148, 163, 184, 0.15); color: #cbd5e1; }}
    code {{ font-family: ui-monospace, monospace; color: #67e8f9; }}
  </style>
</head>
<body>
  <div class="container">
    <h1>TachyonPulse Diagnostic Snapshot Report</h1>
    <div class="meta">
      Snapshot: <strong>{esc(snapshot.label)}</strong> · ID: <code>{esc(snapshot.id)}</code> ·
      PID: <code>{snapshot.pid}</code> · Type: <code>{esc(snapshot.snapshot_type)}</code> ·
      Captured: {esc(snapshot.created_at.isoformat())}
    </div>

    <section class="card">
      <h2>Detection Summary</h2>
      <p><strong>Failure Kind:</strong> <code>{esc(str(failure_kind))}</code></p>
      <p><strong>Reason:</strong> {esc(reason_text)}</p>
    </section>

    <div class="grid">
      <div class="card">
        <div class="kpi-label">Process CPU</div>
        <div class="kpi-val">{_fmt_num(proc_res.get('cpu_percent'), '%')}</div>
      </div>
      <div class="card">
        <div class="kpi-label">Host CPU</div>
        <div class="kpi-val">{_fmt_num(sys_res.get('cpu_percent'), '%')}</div>
      </div>
      <div class="card">
        <div class="kpi-label">Process RSS</div>
        <div class="kpi-val">{_fmt_num(rss_mb, ' MB')}</div>
      </div>
      <div class="card">
        <div class="kpi-label">Threads</div>
        <div class="kpi-val">{_fmt_num(proc_res.get('num_threads'))}</div>
      </div>
      <div class="card">
        <div class="kpi-label">Event-Loop Lag</div>
        <div class="kpi-val">{_fmt_num(async_block.get('current_lag_ms'), ' ms')}</div>
      </div>
    </div>

    {unavailable_html}

    <section class="card">
      <h2>Asyncio Coroutine States</h2>
      <table>
        <thead>
          <tr><th>Task</th><th>Coroutine</th><th>State</th><th class="num">Duration</th><th>Exception</th></tr>
        </thead>
        <tbody>{task_rows}</tbody>
      </table>
    </section>

    <section class="card">
      <h2>Thread Stack Dumps</h2>
      {threads_section}
    </section>
  </div>
</body>
</html>
"""


def render_session_html_report(detail: SessionDetailResponse) -> str:
    """Render a standalone, HTML-escaped report for a single profiling session."""
    esc = html.escape
    sess = detail.session
    summary = detail.summary

    avg_rss_mb = (
        round(summary.avg_memory_rss_bytes / (1024 * 1024), 2)
        if summary and summary.avg_memory_rss_bytes is not None
        else None
    )
    peak_rss_mb = (
        round(summary.max_memory_rss_bytes / (1024 * 1024), 2)
        if summary and summary.max_memory_rss_bytes is not None
        else None
    )

    metric_rows = "".join(
        f"""
        <tr>
          <td><code>{esc(m.recorded_at.isoformat())}</code></td>
          <td><code>{esc(m.metric_type)}</code></td>
          <td class="num">{_fmt_num(m.cpu_percent, '%')}</td>
          <td class="num">{_fmt_num(round(m.memory_rss_bytes / (1024 * 1024), 2) if m.memory_rss_bytes is not None else None, ' MB')}</td>
          <td class="num">{_fmt_num(m.event_loop_lag_ms, ' ms')}</td>
          <td class="num">{_fmt_num(m.active_threads)}</td>
        </tr>
        """
        for m in detail.recent_metrics[:80]
    ) or '<tr><td colspan="6" class="empty">No metrics recorded for this session.</td></tr>'

    snapshot_rows = "".join(
        f"""
        <tr>
          <td><strong>{esc(sn.label)}</strong><div class="sub"><code>{esc(sn.id)}</code></div></td>
          <td><code>{esc(sn.snapshot_type)}</code></td>
          <td class="num">{sn.pid}</td>
          <td>{esc(sn.created_at.isoformat())}</td>
        </tr>
        """
        for sn in detail.snapshots[:50]
    ) or '<tr><td colspan="4" class="empty">No snapshots attached to this session.</td></tr>'

    notes_html = f"<p><strong>Notes:</strong> {esc(sess.notes)}</p>" if sess.notes else ""

    return f"""<!DOCTYPE html>
<html lang="en">
<head>
  <meta charset="UTF-8" />
  <meta name="viewport" content="width=device-width, initial-scale=1.0" />
  <title>TachyonPulse Session Report — {esc(sess.name)}</title>
  <style>
    :root {{ color-scheme: dark; }}
    body {{
      margin: 0; padding: 32px 24px;
      font-family: -apple-system, BlinkMacSystemFont, "Segoe UI", Roboto, sans-serif;
      background: #020617; color: #e2e8f0; line-height: 1.5;
    }}
    .container {{ max-width: 1150px; margin: 0 auto; }}
    h1 {{ margin: 0 0 6px; font-size: 24px; color: #f8fafc; }}
    h2 {{ margin: 0 0 12px; font-size: 16px; color: #f1f5f9; }}
    .meta {{ color: #94a3b8; font-size: 13px; margin-bottom: 20px; }}
    .grid {{ display: grid; grid-template-columns: repeat(auto-fit, minmax(185px, 1fr)); gap: 12px; margin-bottom: 20px; }}
    .card {{ background: #0f172a; border: 1px solid #1e293b; border-radius: 10px; padding: 16px; margin-bottom: 20px; }}
    .kpi-label {{ font-size: 12px; color: #94a3b8; }}
    .kpi-val {{ font-size: 19px; font-weight: 700; margin-top: 4px; font-family: ui-monospace, monospace; }}
    table {{ width: 100%; border-collapse: collapse; font-size: 13px; }}
    th, td {{ padding: 8px 10px; border-bottom: 1px solid #1e293b; text-align: left; }}
    th {{ color: #94a3b8; font-size: 12px; text-transform: uppercase; }}
    .num {{ text-align: right; font-family: ui-monospace, monospace; }}
    .sub {{ font-size: 11px; color: #94a3b8; }}
    .empty {{ text-align: center; color: #64748b; padding: 16px; }}
    code {{ font-family: ui-monospace, monospace; color: #67e8f9; }}
  </style>
</head>
<body>
  <div class="container">
    <h1>TachyonPulse Profiling Session Report</h1>
    <div class="meta">
      Session: <strong>{esc(sess.name)}</strong> · ID: <code>{esc(sess.id)}</code> ·
      PID: <code>{sess.target_pid}</code> · Status: <code>{esc(sess.status)}</code> ·
      Interval: {sess.sample_interval_ms} ms
    </div>
    <section class="card">
      <h2>Timeline &amp; Configuration</h2>
      <p><strong>Created:</strong> {esc(sess.created_at.isoformat())} · <strong>Stopped:</strong> {esc(sess.stopped_at.isoformat()) if sess.stopped_at else 'Still active'}</p>
      {notes_html}
    </section>
    <div class="grid">
      <div class="card"><div class="kpi-label">Avg / Peak CPU</div><div class="kpi-val">{_fmt_num(summary.avg_cpu_percent if summary else None, '%')} / {_fmt_num(summary.max_cpu_percent if summary else None, '%')}</div></div>
      <div class="card"><div class="kpi-label">Avg / Peak RSS</div><div class="kpi-val">{_fmt_num(avg_rss_mb, ' MB')} / {_fmt_num(peak_rss_mb, ' MB')}</div></div>
      <div class="card"><div class="kpi-label">Avg / Max Loop Lag</div><div class="kpi-val">{_fmt_num(summary.avg_event_loop_lag_ms if summary else None, ' ms')} / {_fmt_num(summary.max_event_loop_lag_ms if summary else None, ' ms')}</div></div>
      <div class="card"><div class="kpi-label">Avg Threads</div><div class="kpi-val">{_fmt_num(summary.avg_active_threads if summary else None)}</div></div>
      <div class="card"><div class="kpi-label">cProfile Calls</div><div class="kpi-val">{_fmt_num(summary.total_cprofile_calls if summary else None)}</div></div>
    </div>
    <section class="card">
      <h2>Recorded Telemetry Samples (Newest First)</h2>
      <table>
        <thead><tr><th>Timestamp</th><th>Type</th><th class="num">CPU %</th><th class="num">RSS</th><th class="num">Loop Lag</th><th class="num">Threads</th></tr></thead>
        <tbody>{metric_rows}</tbody>
      </table>
    </section>
    <section class="card">
      <h2>Attached Snapshots ({len(detail.snapshots)})</h2>
      <table>
        <thead><tr><th>Label / ID</th><th>Type</th><th class="num">PID</th><th>Captured At</th></tr></thead>
        <tbody>{snapshot_rows}</tbody>
      </table>
    </section>
  </div>
</body>
</html>
"""

