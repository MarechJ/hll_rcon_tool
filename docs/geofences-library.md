# GeoFence geometry library

`crcon_geofences` is CRCON's native, offline geometry package. It has no RCON,
database, Redis, settings, hooks, or automod imports. It is packaged with CRCON;
no external geofence service is needed. The existing `rcon` package initialises
settings and hooks on import, so this library lives outside that import path.

This is the library phase of [the implementation plan](geofences-plan.md).
Activation requests, leases, player exemptions, freshness/spawn checks, warnings,
grace periods, and punishment are implemented separately in the
[GeoFence automod](geofences-automod.md). Controllers remain deferred.

## Evaluate a boundary

```python
from crcon_geofences import (
    Boundary,
    Rectangle,
    Zone,
    evaluate_boundary,
    get_map_reference,
    resolve_boundary,
)

# An existing CRCON GameProfile can be passed instead of the explicit game ID.
lookup = get_map_reference("hll", "carentan_warfare")
definition = Boundary(
    id="carentan-restricted-area",
    game="hll",
    zones=(
        Zone(
            id="closed-compound",
            mode="deny",
            rectangles=(Rectangle(x_min=1000, y_min=2000, x_max=5000, y_max=6000),),
        ),
    ),
)
boundary = resolve_boundary(definition, lookup.reference)
result = evaluate_boundary(boundary, (2500, 3000, 100))
```

The rectangle above is illustrative, not an actual protected Carentan compound.
Use a registered layer ID from the server's game profile. Unknown layers return
an unavailable reference; dynamic fallback parsing never supplies guessed geometry.
`get_map_reference` imports the already-required `hllrcon` metadata lazily and
creates no client. A supplied `MapReference` works without importing it at all.

`Evaluation` contains:

| Field | Meaning |
| --- | --- |
| `state` | `permitted`, `prohibited`, or `unavailable` |
| `permitted` | Convenience property: `True`, `False`, or `None` respectively |
| `boundary_id` | The stable definition ID, including unresolved results |
| `reason` | A machine-readable reason, such as `denied_zone`, `outside_allowed_zones`, or `invalid_position` |
| `zone_ids` | All matching denied zones, matching allow zones, or all unmet allow zones |
| `distance_to_boundary_m` | Unsigned distance to the effective single-rectangle perimeter, or `None` for compound/unknown geometry |

Callers must handle `unavailable` explicitly; it is never a violation. Reference
and resolution results also carry a `reason` when their payload is unavailable.
For example, the lookup reports `unknown_layer` and boundary resolution without
that reference reports `missing_map_reference`. Keep the lookup reason for status.

## Geometry semantics

- Rectangles use **world centimetres**. All numbers must be finite. Evaluation
  checks XY and accepts XY or XYZ; Z is validated but does not constrain a region.
- Zero coordinates, including `(0, 0, 0)`, are valid geometry. Runtime spawn-screen
  sentinel detection belongs to the future automod, not this library.
- Allow zones form a union. Deny zones subtract from that union. With no allow
  zones, the definition only excludes its deny zones. All violated deny IDs are
  returned, rather than choosing one winner.
- Rectangle edges are included. `tolerance_cm` expands each allow rectangle and
  contracts each deny rectangle, favouring the player at uncertain boundaries.
  A deny rectangle contracted to zero area disappears. Distance is measured
  against the resulting rectangle, after tolerance.
- Compound boundaries deliberately return no distance: a shape edge may be inside
  the union, so distance to the nearest component edge is misleading.
- Multiple definitions are evaluated independently; the caller combines their
  results. This library neither chooses a policy nor permits one boundary to
  override another.

Models are frozen and reject unexpected fields. Definitions and references
support Pydantic JSON serialisation and validation. Geometry definitions contain
no enforcement settings; unknown fields such as `grace_seconds` are rejected.

## Grids and relative sectors

`Grid` has independent origins, cell widths/heights, and row/column counts. A1 is
the grid's upper-left cell; X and Y increase along columns and rows. Cells can use
multi-letter columns and arbitrary positive row numbers, subject to actual grid
bounds, e.g. `AA12.7`. Numpads follow the keyboard arrangement:

```text
7 8 9
4 5 6
1 2 3
```

The metadata adapter uses the layer's grid extent, scale, and offset. Grid cells
address that full grid; they do not implicitly restrict it to the playable sector
footprint. Sector selectors preserve each supplied sector's actual rectangle.

```python
relative = Boundary(
    id="enemy-last-sector",
    game="hll",
    zones=(Zone(id="last-sector", mode="deny", sectors=(5,)),),
)
boundary = resolve_boundary(relative, lookup.reference, team="allies")
```

Relative sector numbers start at **one from the supplied team's home edge**.
The adapter uses CRCON's normalised sides (`allies` / `axis`) for both titles,
reading starting directions rather than guessing from faction names. Missing
starting edges, ambiguous ordering, or missing sector geometry is unavailable.
Selectors work with any verified sector count; requesting sector 5 of a
three-sector layer is unavailable. Mode/layer/map restrictions can be supplied
on the definition, and its game must always match the reference.

## Objective metadata and selection

`MapReference.sectors` retains source indices and variable-length `objectives`
tuples. Counts such as `[1, 2, 4, 2, 1]` are supported in **either game** without
padding or assumptions about map width. Relative sector ordering does not depend
on those indices or candidate counts.

Each candidate retains its ID, name, hardcap point, softcap point, and optional
softcap rectangle. Shared softcap points do not merge candidates. In the hllrcon
adapter, the softcap point is the supplied capture rectangle's centre at Z=0;
hardcap centres retain the metadata Z. Supplied point-only metadata stays
point-only: no radius or rectangle is invented. Missing footprints leave those
fields unavailable while unrelated custom/grid boundaries can still resolve.

Live objective selection is supplied separately:

```python
from crcon_geofences import resolve_objective

# Keys are source sector indices; values are candidate IDs from that sector.
selected = resolve_objective(reference, sector_index=2, selections={2: objective_id})
```

Even a single candidate is not automatically selected. Unknown selection or an
unknown candidate has an explicit reason. This helper does not select the
contested sector, determine ownership, or change sector geometry. Objective-following
boundaries and hardcap shapes are not implemented in this phase.

The adapter trusts registered hllrcon grid/sector bounds; it does not reconstruct
them from objective counts. Coverage was checked against the locked hllrcon
2.0.0.7: 147 WW2 and 30 Vietnam layers. This is not independent confirmation of
unreleased map geometry. New real-map data needs validation when available.

## Offline tests

```sh
.venv/bin/python -m pytest --confcutdir=tests/geofences tests/geofences
```

`--confcutdir` bypasses the existing service-dependent parent test fixtures. A
subprocess test also blocks imports of CRCON services, Redis, SQLAlchemy, and
hllrcon while exercising the supplied-reference geometry API.
