# Repository agent instructions

## GeoFence work

Before planning, implementing, or reviewing GeoFence changes, read
[the GeoFence implementation plan](docs/geofences-plan.md). It records the agreed
scope, architecture, integration contract, deferred work, and validation needs.
The implemented contracts are documented in [the library guide](docs/geofences-library.md)
and [the automod guide](docs/geofences-automod.md).

Implement the geometry library first and the GeoFence automod second. Keep
automatic map-default selection, population/seeding controllers, and the proposed
general server Policy Controller out of the initial implementation PR. Prepare
the automod integration API for those consumers without implementing them.

Use `feat/geofence-old` as reference material for selective reuse, not as the
architecture to restore. Keep the implementation native to CRCON and support
data-driven geometry for both HLL and HLL Vietnam. Support 2×5 and 3×5 layouts
without tying either layout to a particular title or assuming all maps have the
same dimensions. Candidate-objective counts may differ between sectors, with
one objective selected per sector. Keep candidates, active selections, and sector
geometry separate; see the supplied example in the GeoFence plan.

## GeoFence UI work

Before designing, implementing, or reviewing the GeoFence browser interface, read
[the UI agent brief](docs/geofences-ui-plan.md). Use a dedicated compact workspace
with the existing frontend components. Editable, validated, importable/exportable
JSON configuration is a first-class workflow for moderator sharing; keep it
consistent with the backend/CLI contract and separate from runtime state.
The implemented routes, permissions, editing/sharing workflows and verification
notes are documented in [the UI guide](docs/geofences-ui.md).

## Future controller and automation work

Before planning a general Policy Controller, automatic map/population policies,
or replacement/refactoring of AutoSettings and existing automods, read
[the separate controller and automation brief](docs/policy-controller-plan.md).
That brief records future intent, not additional scope for the GeoFence PR or
approval to replace existing modules.
