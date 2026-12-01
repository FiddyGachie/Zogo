"""Deterministic evidence-backed Cloud graph construction."""

from __future__ import annotations

from collections.abc import Iterable
from dataclasses import dataclass
from uuid import UUID, uuid5

from .rules import ASSUMPTIONS, EDGE_RULES

GRAPH_NAMESPACE = UUID("4cc5a1cc-5f6f-4d4f-b18d-82e8e8d0c3a1")


@dataclass(frozen=True)
class GraphNodeDraft:
    node_id: UUID
    snapshot_id: UUID
    node_type: str
    ref_id: UUID | None
    label: str
    evidence_ids: tuple[UUID, ...]


@dataclass(frozen=True)
class GraphEdgeDraft:
    edge_id: UUID
    snapshot_id: UUID
    from_node_id: UUID
    to_node_id: UUID
    relation: str
    edge_type: str
    rule_id: str
    evidence_ids: tuple[UUID, ...]
    assumption_ids: tuple[UUID, ...]


def edge_id(snapshot_id: UUID, rule_id: str, from_node_id: UUID, to_node_id: UUID) -> UUID:
    return uuid5(GRAPH_NAMESPACE, f"{snapshot_id}:{rule_id}:{from_node_id}:{to_node_id}")


def build_edge(
    snapshot_id: UUID,
    rule_id: str,
    from_node_id: UUID,
    to_node_id: UUID,
    evidence_ids: Iterable[UUID],
) -> GraphEdgeDraft:
    if rule_id not in EDGE_RULES:
        raise ValueError("unsupported_edge_rule")
    evidence = tuple(dict.fromkeys(evidence_ids))
    if not evidence:
        raise ValueError("graph_edge_without_evidence")
    relation, _, _, edge_type, assumption_keys = EDGE_RULES[rule_id]
    assumption_ids = tuple(
        uuid5(GRAPH_NAMESPACE, f"{snapshot_id}:{assumption_key}:{ASSUMPTIONS[assumption_key]}")
        for assumption_key in assumption_keys
    )
    if edge_type == "inferred" and not assumption_ids:
        raise ValueError("inferred_edge_without_assumption")
    if edge_type == "observed" and assumption_ids:
        raise ValueError("observed_edge_with_assumption")
    return GraphEdgeDraft(
        edge_id(snapshot_id, rule_id, from_node_id, to_node_id),
        snapshot_id,
        from_node_id,
        to_node_id,
        relation,
        edge_type,
        rule_id,
        evidence,
        assumption_ids,
    )


def enumerate_simple_paths(
    nodes: dict[UUID, str],
    edges: Iterable[GraphEdgeDraft],
    max_length: int = 6,
    max_paths: int = 100,
) -> list[list[GraphEdgeDraft]]:
    adjacency: dict[UUID, list[GraphEdgeDraft]] = {}
    for edge in edges:
        adjacency.setdefault(edge.from_node_id, []).append(edge)
    for edge_list in adjacency.values():
        edge_list.sort(key=lambda edge: (edge.rule_id, str(edge.edge_id)))

    paths: list[list[GraphEdgeDraft]] = []
    for start, node_type in sorted(nodes.items(), key=lambda item: str(item[0])):
        if node_type != "exposure":
            continue
        stack: list[tuple[UUID, tuple[UUID, ...], list[GraphEdgeDraft]]] = [(start, (start,), [])]
        while stack:
            current, visited, path = stack.pop()
            if len(path) >= max_length:
                continue
            for edge in reversed(adjacency.get(current, [])):
                if edge.to_node_id in visited:
                    continue
                next_path = path + [edge]
                target_type = nodes.get(edge.to_node_id)
                if target_type in {"repository", "external_system"}:
                    paths.append(next_path)
                    if len(paths) >= max_paths:
                        return sorted(
                            paths,
                            key=lambda candidate: (
                                -len(candidate),
                                tuple(edge.rule_id for edge in candidate),
                                tuple(str(edge.edge_id) for edge in candidate),
                            ),
                        )
                else:
                    stack.append((edge.to_node_id, visited + (edge.to_node_id,), next_path))
    return sorted(
        paths,
        key=lambda candidate: (
            -len(candidate),
            tuple(edge.rule_id for edge in candidate),
            tuple(str(edge.edge_id) for edge in candidate),
        ),
    )
