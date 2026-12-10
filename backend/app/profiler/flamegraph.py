"""Build hierarchical D3-compatible flamegraph trees from real profiling samples."""

from __future__ import annotations

from dataclasses import dataclass, field
from pathlib import Path

from app.models.schemas import (
    CProfileRecord,
    FlameNode,
    StackSampleSnapshot,
    ThreadDumpEntry,
)


@dataclass
class _MutableFlameNode:
    name: str
    filename: str | None = None
    lineno: int | None = None
    code_line: str | None = None
    value: float = 0.0
    self_value: float = 0.0
    children: dict[tuple[str, str | None, int | None], _MutableFlameNode] = field(
        default_factory=dict
    )

    def get_or_create_child(
        self,
        name: str,
        filename: str | None = None,
        lineno: int | None = None,
        code_line: str | None = None,
    ) -> _MutableFlameNode:
        key = (name, filename, lineno)
        child = self.children.get(key)
        if child is None:
            child = _MutableFlameNode(
                name=name,
                filename=filename,
                lineno=lineno,
                code_line=code_line,
            )
            self.children[key] = child
        elif code_line and not child.code_line:
            child.code_line = code_line
        return child

    def to_schema(self) -> FlameNode:
        sorted_children = sorted(
            self.children.values(),
            key=lambda item: item.value,
            reverse=True,
        )
        return FlameNode(
            name=self.name,
            value=round(self.value, 6),
            filename=self.filename,
            lineno=self.lineno,
            code_line=self.code_line,
            self_value=round(self.self_value, 6),
            children=[child.to_schema() for child in sorted_children],
        )


def _short_file(filename: str | None) -> str:
    if not filename:
        return "<unknown>"
    return Path(filename).name


def build_flamegraph_from_thread_dumps(
    dumps: list[ThreadDumpEntry],
    *,
    root_name: str = "Python Runtime (Live Thread Stacks)",
) -> FlameNode:
    """Aggregate real thread stack frames into a hierarchical FlameNode tree."""
    root = _MutableFlameNode(name=root_name)

    for dump in dumps:
        if not dump.frames:
            continue
        root.value += 1.0
        thread_label = f"{dump.name} (tid:{dump.ident})"
        thread_node = root.get_or_create_child(thread_label)
        thread_node.value += 1.0

        cursor = thread_node
        for idx, frame in enumerate(dump.frames):
            frame_label = f"{frame.function} ({_short_file(frame.filename)}:{frame.lineno})"
            child = cursor.get_or_create_child(
                frame_label,
                filename=frame.filename,
                lineno=frame.lineno,
                code_line=frame.code_line,
            )
            child.value += 1.0
            if idx == len(dump.frames) - 1:
                child.self_value += 1.0
            cursor = child

    return root.to_schema()


def build_flamegraph_from_stack_samples(
    samples: list[StackSampleSnapshot],
    *,
    pid: int,
) -> FlameNode:
    """Aggregate multiple stack sample snapshots into a single FlameNode tree."""
    root = _MutableFlameNode(name=f"PID {pid} Stack Samples")

    for sample in samples:
        for thread in sample.threads:
            if not thread.frames:
                continue
            root.value += 1.0
            t_label = f"{thread.thread_name or 'Thread'} (tid:{thread.thread_id})"
            t_node = root.get_or_create_child(t_label)
            t_node.value += 1.0

            cursor = t_node
            for idx, frame in enumerate(thread.frames):
                f_label = f"{frame.function} ({_short_file(frame.filename)}:{frame.lineno})"
                child = cursor.get_or_create_child(
                    f_label,
                    filename=frame.filename,
                    lineno=frame.lineno,
                    code_line=frame.code_line,
                )
                child.value += 1.0
                if idx == len(thread.frames) - 1:
                    child.self_value += 1.0
                cursor = child

    return root.to_schema()


def build_flamegraph_from_cprofile(
    records: list[CProfileRecord],
    *,
    duration_sec: float,
) -> FlameNode:
    """Build a module-grouped FlameNode tree from real cProfile cumulative timings."""
    root = _MutableFlameNode(name=f"cProfile Capture ({duration_sec:.2f}s)")
    by_module: dict[str, _MutableFlameNode] = {}

    total_ms = 0.0
    for rec in records:
        cum_ms = max(0.001, rec.cumulative_time_sec * 1000.0)
        self_ms = max(0.0, rec.total_time_sec * 1000.0)
        mod_name = _short_file(rec.filename)
        mod_node = by_module.get(mod_name)
        if mod_node is None:
            mod_node = root.get_or_create_child(mod_name, filename=rec.filename)
            by_module[mod_name] = mod_node
        mod_node.value += cum_ms
        total_ms += cum_ms

        fn_label = f"{rec.function_name} (:{rec.lineno})"
        fn_node = mod_node.get_or_create_child(
            fn_label,
            filename=rec.filename,
            lineno=rec.lineno,
            code_line=f"calls={rec.total_calls}, self={self_ms:.3f}ms",
        )
        fn_node.value += cum_ms
        fn_node.self_value += self_ms

    root.value = round(total_ms, 6)
    return root.to_schema()
