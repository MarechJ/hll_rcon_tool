# GeoFence workspace

Open **Automods → GeoFence** (`/settings/automods/geofences`). This is a dedicated
workspace built with the existing MUI components, React Query and a locally
bundled Monaco editor. Its context bar shows saved global controls, runner health,
current layer and sample age. Opening the page does not change enforcement.

## Editing and operation

- **Protections** shows saved manual definitions and module-owned requests with
  source, response, effective state and overrides. Select a row for its map and
  properties. Module-owned requests are read-only; use an explicit override to
  suppress or force a protection. Temporary overrides require the current verified
  round; persistent overrides are an explicit choice. Global disable takes precedence.
- **Configure** has a local manual-protection draft, a Visual/JSON switch and
  undo/redo. Draw rectangles, paint cells, type numpad cells, select team-relative
  sectors, or enter world coordinates in centimetres. The layer selector changes
  the preview, not the stored scope. New custom areas and zones start empty: draw
  a shape or select cells/sectors before applying. Empty zones are normal editing
  states with drawing guidance; strict persistence validation still blocks Apply. The inspector edits responses, teams, scope,
  reasons and exemptions. Advanced runtime timing is separate from boundary editing.
- **Activity** is an append-only view of the bounded recent event feed. Filter by
  player ID, protection, transition or outcome; select an event for its full details
  and pause refresh when inspecting it. It is not a permanent audit archive.

The response inspector's **Repeat offences** section sets maximum warnings,
continuous-compliance reset time, and optional kicks after successful kills.
Brief exits, respawns, and short disconnects retain the offence episode. Extra
warnings share one grace budget; grace `0` explicitly skips warnings. Kicking is
disabled by default (blank/null). These fields use the same response object in
JSON, import/export, CLI and the generated schema. Sharing never includes player
offence history or counters. Review response changes before applying; changing
behaviour starts a new episode for that protection. The read-only inspector and
response labels show enabled kick escalation, and Activity action details include
the episode and successful-warning/punishment counts.

Compact density is the default; Comfortable is remembered locally. On narrower
screens, **Properties** opens the inspector in a drawer. Coordinates and cell/sector
inputs provide keyboard alternatives to drawing. View and selected-protection IDs
are bookmarkable query parameters. Drafts survive switching workspace views, but
are not persisted across a page reload; navigation and unload guards protect
unsaved work.

Preview rectangles are resolved by the native Python library, including scope,
starting directions and unavailable geometry. The canvas does not implement its
own sector resolver. Width, height, grid origin and sector counts come from catalog
metadata in either title. Faction names and icons come from map metadata; JSON retains canonical
`allies` / `axis` IDs. **Applies to players** controls enforcement teams.
**Preview sectors for** appears only for relative sectors and changes the visual
perspective without editing those enforcement teams. Candidate objective information is not inferred to be live.
Use **Move** to drag a zoomed map or click an area to select its zone. Areas can
also be selected by keyboard or in the inspector. Hold Space while over the map,
or drag with the middle mouse button, to pan while another drawing tool is active.
Arrow keys pan a focused map. Zoom preserves the viewport centre.

Preview queries use geometry alone, coalesce rapid edits, and retain the previous
overlay while a response is pending. Empty draft zones are omitted only from the
preview request, never from the draft or persisted configuration. Name, response
and affected-player changes do not refetch geometry. Drawing remains local until
explicit Apply; preview requests never save configuration.

The canvas shows exact geometry before tolerance and labels the configured
centimetre tolerance; gold dashed outlines show saved geometry during editing.
Deny areas take precedence; the presence of allow areas requires players to be
inside at least one. Enforcement remains authoritative in the automod.

## JSON, sharing and saves

The canonical payload is `GeoFenceUserConfig`, without an extra UI schema/version
field. The backend generates its JSON Schema. The browser and CLI use the shared
strict parser: duplicate keys, comments, trailing commas and non-finite numbers
are rejected. Syntax feedback includes line/column; model feedback includes paths.
Invalid raw text is retained and can be copied or downloaded. **Use JSON draft**
stages validated text before further visual editing; it does not save to the server.

**Import protections** is the default: validate, review collisions and changes,
then stage the merge while retaining receiving-server global controls and timings.
For each ID collision choose Replace, Copy as new or Skip. Copy changes only the
protection ID; boundary/zone ID scopes remain intact. **Replace full configuration**
is an explicit alternative. Neither operation writes until reviewed **Apply**.
Unknown metadata is reported rather than silently removed or translated between
games; mismatched games and unknown exemption roles fail validation.

**Share protections** exports the draft, either selected or all manual definitions,
with `enabled: false`, `dry_run: true`, and no round bindings. Player-ID and flag
exemptions are cleared unless explicitly included; roles and level thresholds are
preserved. **Backup saved configuration** exports exact persisted settings for
review/restore. Requests, leases, overrides, telemetry and events are never included.
**Export raw text** can recover an unfinished, potentially invalid JSON buffer.

Each saved configuration has a content revision in its API envelope. Apply requires
that revision; database transaction advisory locks serialize writes, including first
creation, and stale writers receive HTTP 409. Supported GeoFence CLI saves use the
same transaction path. Status polling does not overwrite dirty drafts. A conflict
offers Reload current or explicit review of the entire draft against the new base;
Keep draft retains all local proposed values, including any differences in controls.
A global control change while editing also requires that review. Overrides are
separate runtime records and are not overwritten by a configuration save.

## Browser API and permissions

Run the normal Django migrations to install `0030_geofence_permissions`, then grant
GeoFence permissions to appropriate groups. Superusers retain their usual access.
Existing generic automod configuration permissions do not grant GeoFence access.

All routes are under `/api/`, scoped to the backend's game/server, and use existing
CRCON authentication and response envelopes. Configuration revisions are envelope
metadata, not part of shareable documents.

| Endpoint | Method | Permission | Payload / purpose |
| --- | --- | --- | --- |
| `get_geofence_config` | GET | `can_view_geofences` | `config`, `revision`, `scope`, generated `schema` |
| `validate_geofence_document` | POST | `can_view_geofences` | `{document: "raw JSON"}`; normalized config, errors/warnings |
| `get_geofence_reference` | GET | `can_view_geofences` | Registered native map/layer metadata, faction names/icon keys, image bounds, roles |
| `preview_geofence_boundary` | POST | `can_view_geofences` | `{boundary, layer_id}`; native resolution for both teams (legacy `{protection, layer_id}` also accepted) |
| `get_geofence_status` | GET | `can_view_geofences` | Scoped runner observations and request/override registry |
| `get_geofence_events` | GET | `can_view_geofences` | Optional `?after=<event_id>` cursor; up to 500 retained events |
| `set_geofence_config` | POST | `can_change_geofences` | `{document, revision}`; canonical, version-checked save |
| `set_geofence_controls` | POST | `can_control_geofences` | `{enabled, dry_run, revision}`; preserves saved manual definitions |
| `set_geofence_override` | POST | `can_control_geofences` | `{target, mode, persistent, round_id?, replacement?}` |

Changing global controls or saving a live (`enabled && !dry_run`) configuration
also requires `can_control_geofences`, checked inside the serialized write.
Mutating endpoints use the existing audit log and emit attributed runtime events.
Validation, references and preview issue no game-server commands. Temporary override
writes reverify the current round before accepting its token. UI polling never
starts or drives the enforcement loop: the independent GeoFence thread remains
hosted in the existing automod process.

## Verification

Offline checks:

```sh
HLL_MAINTENANCE_CONTAINER=1 SERVER_NUMBER=1 DEBUG=1 .venv/bin/python -m pytest tests/geofences tests/geofence_automod
node rcongui/src/pages/settings/geofences/helpers.test.mjs
cd rcongui
REACT_APP_API_URL=/api/ npm run build
```

The API tests use authenticated request fixtures, an in-memory Redis registry and
mocked database transactions. They check permissions, strict errors, scoped native
preview, stale controls, audit attribution and migration/model agreement. They do
not exercise a real PostgreSQL transaction or live game-server commands.

Chromium interaction checks with fixture responses cover cells/rectangle drawing,
undo/redo, focused-field unload protection, Visual
→ JSON → Visual, duplicate-key recovery, explicit apply, concurrent edits, import
collision copies, safe downloads, leave guards, module inspection, overrides,
activity, desktop widths and the mobile drawer. The actual CRCON route was also
checked with its existing theme at desktop and 390px widths. Further interaction
checks cover empty-zone creation/removal, pointer/keyboard area selection, hand/
middle-button/Space panning, independent faction previews, and intentionally delayed
preview responses that preserve the map image and existing overlays. Deployment still needs a real
PostgreSQL/Redis environment and a dry-run check against current server telemetry.
No population/default policy controller or seeding integration is added by this UI.
