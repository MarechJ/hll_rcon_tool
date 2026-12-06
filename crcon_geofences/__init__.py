"""CRCON's pure geometry library. Importing this package starts no services."""

from crcon_geofences.geometry import (
    evaluate_boundary,
    resolve_boundary,
    resolve_objective,
)
from crcon_geofences.models import (
    Boundary,
    BoundaryResolution,
    Evaluation,
    Grid,
    MapReference,
    Objective,
    ObjectiveSelection,
    Rectangle,
    ReferenceResult,
    ResolvedBoundary,
    ResolvedZone,
    Sector,
    StartingEdges,
    Zone,
)
from crcon_geofences.reference import get_map_reference, reference_from_layer

__all__ = [
    "Boundary",
    "BoundaryResolution",
    "Evaluation",
    "Grid",
    "MapReference",
    "Objective",
    "ObjectiveSelection",
    "Rectangle",
    "ReferenceResult",
    "ResolvedBoundary",
    "ResolvedZone",
    "Sector",
    "StartingEdges",
    "Zone",
    "evaluate_boundary",
    "get_map_reference",
    "reference_from_layer",
    "resolve_boundary",
    "resolve_objective",
]
