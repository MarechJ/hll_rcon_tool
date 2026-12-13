# GeoFence UI: agent design and implementation brief

Status: design brief recorded 2026-12-04; the initial workspace is now implemented.
See [the UI guide](geofences-ui.md) for routes, permissions, JSON workflows and
verification. This brief remains the agent design direction; it does not authorise
the deferred controllers.

Read the [feature plan](geofences-plan.md), [library guide](geofences-library.md),
and [automod API guide](geofences-automod.md) before implementing. Future population,
seeding, map-default, and Policy Controller work remains in the separate
[controller brief](policy-controller-plan.md).

## 1. Product direction and scope

Build a dedicated GeoFence workspace, linked from Automods and accessible by a
stable route. Do not put this feature into the generic JSONForms automod settings
page. Spatial editing, independent protections, source ownership, effective state,
and JSON sharing need a purpose-built interface.

The previous iteration had oversized buttons, excessive spacing, and insufficient
icons. Do not restore that layout or its complete strategies/rules editor. Reuse
small, useful pieces from `feat/geofence-old` only after reviewing their geometry,
state handling, and assumptions against the current backend.

Use existing MUI components and icons, table infrastructure, React Query, and
Monaco. Cloudscape is the reference for resource-management structure; Carbon is
a reference for density and action placement. Do not install another application
component system or migrate CRCON's frontend merely to achieve compact spacing.

Initial UI scope:

- Inspect requested/effective protections and enforcement health.
- Configure manual protections with a map editor and response inspector.
- Edit, validate, import, export, and share configurations as JSON.
- Apply explicit overrides through the automod API.
- Inspect transitions, warnings, punishment attempts, and outcomes.

Do not add population thresholds, seeding phases, strategy builders, schedules,
AutoSettings replacement, or controller configuration. Future module requests can
be displayed generically when present; do not invent active sources or wire up
controllers to populate a demonstration.

## 2. Workspace and information architecture

Use three top-level views, with one persistent, narrow context/status header:

| View | Main task |
| --- | --- |
| Protections | Understand what is enforced, where, and why |
| Configure | Edit manual protections using Visual and JSON representations |
| Activity | Inspect transitions and action outcomes |

Keep game/server, current map/layer, global enabled/dry-run state, runner health,
and sample age visible. Put advanced runtime settings behind a settings action.
Opening or refreshing the workspace must not enable enforcement.

### Protections

Use a compact table: protection label, source, response, effective state, override,
and row actions. Provide search/filter controls in one toolbar. Selecting a row
opens a contextual map preview and inspector rather than navigating away.

```text
GeoFence · Server 1 / Carentan       Enabled   Dry-run   ● Running
────────────────────────────────────────────────────────────────
Protections   Configure   Activity                              ⚙
────────────────────────────────────────────────────────────────
Protection        Source      Response      Effective state     ⋯
Restricted yard   Manual      Warn → kill   Active              ⋯
────────────────────────────────────────────────────────────────
Selected protection
[ Effective boundary on map ]       Requested: On
                                    Override: None
                                    Geometry: Available for both teams
```

Distinguish requested state from effective state. Disabled, suppressed, expired,
other-map/round, unavailable, and active states need different explanations. Show
the responsible source, lease expiry, override author/lifetime, and geometry
limitations where relevant. An active request with unavailable telemetry must
not look like healthy live enforcement. A locally edited preview is not effective
state and must be labelled separately.

### Configure

Use a compact master-detail editor: manual protection list, large map canvas,
and a contextual property inspector. Visual and JSON modes edit the same draft.
Do not create a prerequisite library of separate strategies, boundaries, and
response records: today's persisted configuration embeds boundaries in manual
protections. Any future reusable catalog needs its own backend design.

```text
Configure · Visual | JSON     [Import] [Export] [Revert] [Apply changes]
────────────────────────────────────────────────────────────────────
[Search…] [+ Create]      Map editor                   Inspector
──────────────────       ─────────────────────────    ──────────────
Restricted yard          [Select][Rect][Cells][Erase]  Name       […]
Enemy last sector                                     Response   [▾]
                         Map + editable overlays      Grace      [15s]
                                                      Cooldown   [30s]
                                                      Teams      [▾]
                                                      ▸ Exemptions
                                                      ▸ Advanced
```

Creation flow: name a manual protection, draw/select geometry or choose a relative
sector shortcut, choose Observe/Warn/Warn then kill, preview for each affected
team, validate, and explicitly apply. Response-dependent fields should appear only
when relevant. Keep human labels prominent and stable IDs in advanced details.

Edits remain local until Apply. Show active and draft geometry distinctly with a
legend; do not rely on colour alone. Provide selection, rectangle drawing, cell/
numpad selection, deletion, and undo/redo. Use verified metadata for grid bounds,
offsets, playable sectors, and starting directions. Support independent map width/
height, variable objective counts, and 2×5/3×5 layouts in either title. Objective
points and catalog choices must not be presented as known live selections or
guessed boundary shapes. Unsupported geometry needs an explicit explanation.
Use title-appropriate team/faction labels from metadata while preserving the
backend's canonical side IDs in JSON and API requests.

Module-owned requests are inspectable, not directly editable in the manual draft.
Their source may renew them. Use an explicit administrator override to change
effective enforcement; do not rewrite the source's saved configuration. An optional
future Copy to manual operation must create an independent protection and explain
that it does not release the original request.

### Activity

Use a dense event table with time, player, protection/source, event, and outcome.
Filter simulated/performed/failed actions and protection transitions. Row details
show messages and relevant zone/revision information without expanding every row.
Preserve selection and scroll position as new events arrive. Explain that the
current event feed has bounded retention and is not a permanent audit archive.

## 3. JSON is a first-class editing and sharing workflow

Moderators must be able to edit configuration directly, paste another moderator's
JSON, download files, and share selected protections or their complete settings.
Visual editing must never be required to perform those tasks.

Use the actual persisted [GeoFenceUserConfig](../rcon/user_config/geofences.py)
and [Settings/Protection models](../rcon/geofences/models.py) as the canonical JSON
contract, shared by the UI, CLI, and backend. Do not add a UI-only runtime format,
YAML conversion, or a separately maintained schema. Generate editor JSON Schema
from the backend models. A selected-protection export can use the same complete
configuration shape with only that protection in `manual`.

The current model has no configuration schema-version field. If versioning is
introduced, update the backend, CLI, exports, and compatibility handling together;
do not emit fields the strict model rejects. A concurrency revision/ETag belongs
in the API envelope or headers, not in the shareable configuration payload.

### Editor behaviour

- Use Monaco, already installed, with schema completion, validation feedback,
  format, copy, upload, and download actions.
- Preserve raw text and invalid intermediate edits. Do not reformat or overwrite
  text on every keystroke, tab switch, server refresh, or selection change.
- Maintain one validated canonical draft plus any pending raw JSON buffer. Switching
  modes must preserve both. Resolve pending representation changes explicitly
  before one editor overwrites the other's edits.
- The preview may show the last valid draft while JSON is invalid, but label that
  fact. Disable Apply until the proposed document is valid. Keep Export text/Copy
  available for recovering an unfinished buffer, labelled as unvalidated when needed.
- Syntax errors need line/column information; schema/semantic errors need paths
  such as `manual[0].boundary.zones[1].cells`, linked to the editor/field where possible.
- Standard JSON only: reject comments, trailing commas, duplicate object keys,
  and non-finite numbers. Parse raw JSON text on the server so duplicate keys are
  not lost before validation. Share strict parsing across UI/CLI entry points.
- Whitespace need not survive persistence, but the editing buffer must survive
  until an explicit Format, Revert, or Apply operation.

### Sharing and portability

Distinguish **Share protections** from **Backup full configuration**:

| Export | Content and behaviour |
| --- | --- |
| Share protections | Canonical settings document with selected manual definitions; top-level `enabled: false`, `dry_run: true`; remove round bindings and clear player-ID/flag exemptions by default, explaining the changes |
| Backup full configuration | Exact persisted settings, including global controls and server-specific exemptions; clearly labelled for restore/review rather than immediate portable activation |

For sharing, preserve geometry, compatible game/map/mode/layer identifiers,
protection/zone IDs, labels, responses, and portable exemptions such as roles and
level thresholds. Source must remain `manual` for imported manual configuration.
Allow deliberate inclusion of local exemptions with a clear export choice; flag
names and player IDs may not have the same meaning on another server.

Never include runtime request leases, effective revisions, countdowns, current
round tokens, manual override records, telemetry, player activity, server credentials,
or backend connection details in configuration exports. Those are distinct runtime/
diagnostic data, not shareable configuration. Do not export module-owned live
requests as if they were editable manual settings.

Preserve ordinary IDs across export/import. On collisions, offer explicit Replace,
Copy as new, or Skip choices and display the result. Generate/remap IDs only for
the explicit Copy as new operation, respecting the current model's ID scopes;
do not silently regenerate identities or overwrite existing protections.

### Import and Apply

```mermaid
flowchart LR
    A[Paste or upload JSON] --> B[Strict parse and backend validation]
    B --> C[Compatibility and collision report]
    C --> D[Review changes]
    D --> E[Stage in shared draft]
    E --> F[Explicit version-checked Apply]
```

Import defaults to **Import protections**: merge the selected `manual` entries into
the receiving draft while retaining that server's global enabled, dry-run, and
timing settings. **Replace full configuration** is a separate explicit choice.
Both consume the same canonical document; the chosen operation determines the
changes staged in the draft. Never infer merge/replace behaviour from file names.

Preview additions, removals, replacements, collision choices, and global control
changes before staging. Report game/role/map/layer compatibility and local
exemptions that need review. A document for another game must not be applied to
the current server or silently translated into the other title's catalog.

Model-valid references with unavailable map metadata must be shown as unavailable,
not as a successful geometry preview. Explain unsupported coverage; do not invent
coordinates or silently drop incompatible definitions/fields to make import pass.

Uploading, parsing, validating, previewing, and staging must make no game-server
changes. Only Apply persists configuration. Applying a full document that enables
live punishment must make that effect explicit; a file's activation flags must
never be applied merely because it was opened. Use the project's live-change
review conventions without adding repeated confirmation dialogs to routine edits.

## 4. Operational controls and state handling

Keep routine draft editing separate from live administrative controls:

- Global enable/disable and dry-run state are always visible. Show saved effective
  values separately from unsaved changes. Global disable includes forced protections.
- Per-protection overrides offer Follow source, Force on, and Force off. Make the
  affected protection and lifetime explicit. Default temporary overrides to the
  next verified round; persistent must be a deliberate choice.
- If verified round context is unavailable, explain why a round-scoped operation
  cannot proceed. Do not invent a round token or silently make it persistent.
- Preserve source requests underneath overrides. Source renewals must not reset
  administrator choices or change a dirty draft.
- A live control/config update that changes the server revision must not cause a
  later draft save to overwrite it. Handle it as a concurrent change to review.

Use stable, bookmarkable view/selection state and preserve unsaved edits across
navigation within the workspace. Warn before abandoning unsaved work. Live polling
updates operational state independently from the editable draft; it must not rebuild
the form or move controls under the user's pointer.

## 5. Visual density, icons, and accessibility

Proposed desktop targets: 28–32px controls, 32–36px table rows, readable 14px body
text, and a 4/8/12/16px spacing scale. Validate these targets in the actual app;
they are not requirements to squeeze every component to the same height.

- Use compact toolbars and aligned property rows. Avoid large cards around every
  field, oversized empty states, full-width action buttons, and repeated headings.
- Use consistent MUI icons for common actions, with tooltips, accessible labels,
  and visible keyboard focus. Keep consequential/ambiguous actions labelled.
  Do not substitute emoji for the icon system or hide essential controls on hover.
- Offer a persisted density preference and usable touch/comfortable presentation.
  On narrow screens, move the inspector into a drawer and keep the map usable.
- Preserve contrast, readable text, keyboard navigation, and non-colour status cues.
  Provide form/cell/sector controls as alternatives to pointer-only map drawing.
- Keep the effective map preview and selection context available while inspecting
  details. Do not force a modal or separate full page for every small action.

Reference patterns, not dependencies to install:
[Cloudscape resource views](https://cloudscape.design/patterns/resource-management/view/),
[Cloudscape density](https://cloudscape.design/foundation/visual-foundation/content-density/),
[Carbon table sizing](https://www.carbondesignsystem.com/building-blocks/core/components/data-table/specifications),
and [MUI density](https://mui.com/material-ui/customization/density/).

## 6. Backend/API work required for the UI

The browser API is implemented as documented in [the UI guide](geofences-ui.md).
Maintain narrow permission-controlled endpoints using existing CRCON conventions for:

- Read/validate/save canonical configuration with atomic revision checks.
- Strict JSON-text validation and generated schema, shared with CLI validation.
- Read-only registered map geometry and editor reference metadata.
- Requested/effective status and cursor-based events.
- Explicit administrative overrides and global control updates.

Separate view, edit, and live-control authority as appropriate to CRCON's permission
system, enforcing it server-side. Export/import requires the appropriate read/write
authority. Diagnostic and configuration data must not share an unrestricted dump
endpoint. Validation/schema/reference requests must not issue game-server commands.

Use a revision/ETag and conditional writes to reject stale saves rather than
silently replacing newer configuration. A conflict must preserve the draft and
offer reload/review/rebase. Scope every operation to the selected game/server.
The backend/library remains authoritative for validation and geometry; frontend
preview must use the same units, transforms, allow/deny rules, and tolerance.

The runtime remains the existing automod process with its independent GeoFence
thread. UI polling does not drive enforcement. Opening a browser must not start,
stop, duplicate, or become necessary for the enforcer.

## 7. Implementation sequence and acceptance checks

1. Agree canonical JSON import/export operations and add shared strict validation,
   schema, permissions, and revision-aware API contracts.
2. Build Protections/status and Activity views using current manual requests and
   simulated module consumers. Include unavailable and stale states immediately.
3. Build the shared configuration draft, JSON workflow, and minimal manual editor.
4. Add spatial editing/preview against the same validated draft and map metadata.
5. Verify compact desktop and narrow-screen layouts, keyboard workflows, and live
   state changes. Document the final routes, API, and sharing behaviour.

Meaningful tests and interaction checks must cover:

- Visual → JSON → visual round trips without losing geometry, response, IDs, scope,
  or supported exemptions; editing JSON is a complete independent workflow.
- Invalid JSON, duplicate keys, comments/non-finite values, error locations, schema
  failures, and recovery of raw text without overwriting the last valid draft.
- Selected/full exports, portable redaction, round-token exclusion, stable IDs,
  collision choices, merge versus replace, and game/map/role compatibility reports.
- Opening/importing an enabled live config makes no changes until explicit Apply;
  source requests, overrides, and diagnostics cannot be imported as manual settings.
- Two administrators editing concurrently; a live override/global stop while a
  draft is open; conflict handling preserves both current server state and draft.
- Live state refresh without form resets, source-owned read-only requests,
  override expiry, unavailable round/geometry, and stale event/status data.
- Geometry/editor parity for offsets, non-square extents, reversed starting sides,
  variable objective candidates, and both 2×5/3×5 examples in either title.
- Real browser checks for density, scrolling, tooltips, keyboard focus, selection,
  map editing, JSON import/export, and narrow-screen layout; frontend build and
  relevant backend permission/validation tests.

This documentation-only task requires link/document checks, not UI implementation
or a new runtime test suite. Future implementation should update this brief where
decisions change and report what was actually verified.
