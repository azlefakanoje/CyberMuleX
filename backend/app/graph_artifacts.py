"""Read-only access to saved Phase 3 evidence-graph artifacts (app/artifacts/engine/graphs/*.json).

Nothing in this module writes, regenerates or deletes artifact files.
"""
from __future__ import annotations

import json
import logging
import re
from pathlib import Path
from typing import Any, Dict, List

from pydantic import BaseModel, ConfigDict, ValidationError

from app.engine.case_builder import GRAPHS_DIR
from app.engine.graph_builder import _canonical_cycle

logger = logging.getLogger("cybermulex.graph_artifacts")

CASE_ID_PATTERN = re.compile(r"^[A-Za-z0-9_-]{1,32}$")
MAX_GRAPH_ARTIFACT_BYTES = 25 * 1024 * 1024


class GraphArtifactMissing(Exception):
    """No saved graph artifact exists for the case."""


class GraphArtifactCorrupt(Exception):
    """A saved graph artifact exists but cannot be read or fails structural validation."""


class _NodeData(BaseModel):
    model_config = ConfigDict(extra="allow")
    id: str
    node_type: str


class _EdgeData(BaseModel):
    model_config = ConfigDict(extra="allow")
    id: str
    source: str
    target: str


class _Node(BaseModel):
    data: _NodeData


class _Edge(BaseModel):
    data: _EdgeData


class _Elements(BaseModel):
    nodes: List[_Node]
    edges: List[_Edge]


class _StoredGraph(BaseModel):
    case_id: str
    elements: _Elements
    metrics: Dict[str, Any]


def get_graphs_dir() -> Path:
    """FastAPI dependency: directory holding saved graph artifacts (overridable in tests)."""
    return GRAPHS_DIR


def load_case_graph(graphs_dir: Path, case_id: str) -> Dict[str, Any]:
    """Load, validate and return a saved Cytoscape.js graph artifact for one case.

    Raises GraphArtifactMissing / GraphArtifactCorrupt. Error messages never include paths.
    """
    if not CASE_ID_PATTERN.fullmatch(case_id):
        raise GraphArtifactMissing(case_id)

    base = graphs_dir.resolve()
    candidate = graphs_dir / f"{case_id}.json"
    if not candidate.exists() and not candidate.is_symlink():
        raise GraphArtifactMissing(case_id)
    resolved = candidate.resolve()
    if resolved.parent != base or not resolved.is_file():
        logger.error("Graph artifact for case %s resolves outside the graphs directory.", case_id)
        raise GraphArtifactCorrupt(case_id)

    try:
        size = resolved.stat().st_size
        if size > MAX_GRAPH_ARTIFACT_BYTES:
            logger.error("Graph artifact for case %s is too large (%d bytes).", case_id, size)
            raise GraphArtifactCorrupt(case_id)
        raw = json.loads(resolved.read_text(encoding="utf-8"))
    except (OSError, UnicodeDecodeError, json.JSONDecodeError) as exc:
        logger.error("Graph artifact for case %s could not be read/parsed: %s", case_id, exc)
        raise GraphArtifactCorrupt(case_id) from exc

    try:
        graph = _StoredGraph.model_validate(raw)
    except ValidationError as exc:
        logger.error("Graph artifact for case %s has an invalid structure: %s", case_id, exc)
        raise GraphArtifactCorrupt(case_id) from exc

    if graph.case_id != case_id:
        logger.error("Graph artifact for case %s declares case_id %s.", case_id, graph.case_id)
        raise GraphArtifactCorrupt(case_id)

    node_ids = [n.data.id for n in graph.elements.nodes]
    if len(node_ids) != len(set(node_ids)):
        logger.error("Graph artifact for case %s has duplicate node ids.", case_id)
        raise GraphArtifactCorrupt(case_id)
    known = set(node_ids)
    for edge in graph.elements.edges:
        if edge.data.source not in known or edge.data.target not in known:
            logger.error("Graph artifact for case %s has an edge to an unknown node.", case_id)
            raise GraphArtifactCorrupt(case_id)

    metrics = dict(raw["metrics"])
    cycles = metrics.get("circular_cycles")
    if cycles is not None:
        if not isinstance(cycles, list) or not all(
            isinstance(c, list) and all(isinstance(a, str) for a in c) for c in cycles
        ):
            logger.error("Graph artifact for case %s has malformed circular_cycles.", case_id)
            raise GraphArtifactCorrupt(case_id)
        # Artifacts written before the Phase 3 determinism fix store the same cycles with a
        # different start node; present them in the canonical form the engine now produces.
        metrics["circular_cycles"] = sorted(_canonical_cycle(list(c)) for c in cycles)

    return {"case_id": case_id, "elements": raw["elements"], "metrics": metrics}
