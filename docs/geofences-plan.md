# GeoFence: agent implementation plan and architectural intent

Status: implementation brief from the design discussion, recorded 2026-12-04.
Scope and responsibility boundaries reflect the user's instructions. API examples
and detailed mechanisms are proposed implementation guidance, not frozen public
signatures. This document guides the second implementation; it does not describe
shipped controller behaviour. The library and automod phases are implemented; see
[the library API](geofences-library.md) and [the automod API and operator guide](geofences-automod.md)
for their current contracts. Controllers remain a separate follow-up phase.
The dedicated UI and editable/shareable JSON workflow are now implemented; see
[the UI guide](geofences-ui.md). [The UI agent brief](geofences-ui-plan.md) records
the agreed design direction for further work.

## 1. Objective and scope

Build a native, reusable CRCON geometry library, then a GeoFence automod that is
the single owner of geofence enforcement. Other modules may query geometry for
statistics or analysis without enabling enforcement. Modules that want a boundary
enforced submit requests to the automod; they do not implement their own geofence
warnings, countdowns, or punishments.

Keep the first implementation useful and small. Do not reproduce the previous
iteration's complete strategies, scheduling, condition editor, defaults, and
management UI merely because that code exists.

| Component | Initial implementation | Later work |
| --- | --- | --- |
| Geometry library and map adapter | Implement first | Additional shapes and metadata coverage as needed |
| GeoFence automod | Implement second: requests, resolution, timers, actions, status | Additional response behaviours if justified |
| Manual/configuration access | CLI and dedicated map/JSON workspace, added after the two core phases | Further UX improvements as needed |
| Other modules' integration | Public internal API and simulated-consumer tests | Actual seeding, event, statistics, and other module changes |
| Automatic map defaults | API must permit a future provider | Default selection controller and UI |
| Population protection | Preserve independent protections in the model | Thresholds, recovery, confirmation, announcements |
| General Policy Controller | Integration boundary only | See the separate controller brief |

Seeding integration is not required in the initial PR. Existing seeding rules and
AutoSettings must continue to behave as before. Limit dependency changes to
verified library/adapter needs; do not implement controller infrastructure here.

## 2. Responsibility boundaries

```mermaid
flowchart TD
    S[Statistics or analysis module] --> L[Pure geometry library]
    M[Manual configuration] --> A[GeoFence request API]
    F[Future seeding or Policy Controller] -.-> A
    A --> R[Resolve effective protections]
    T[Shared fresh server observations] --> R
    R --> L
    L --> E[GeoFence automod violation tracking]
    E --> X[CRCON action execution and audit]
    X --> G[Game server]
```

- **Library:** geometry, validation, coordinate conversion, boundary evaluation.
- **Map adapter:** resolve game/map/layer metadata and team-relative geometry.
- **Request API:** record scoped, owned intentions and expose effective status.
- **Automod:** resolve requests, apply exemptions, track violations, propose actions,
  handle action outcomes and lifecycle resets.
- **Execution integration:** use CRCON's RCON commands, attribution, dry-run, and
  audit mechanisms; make duplicate-action handling explicit.
- **Future controllers:** decide when protections should apply. Their population,
  scheduling, score, and round policies do not belong in the geometry library.

There must be one logical geofence enforcer per game/server. This does not require
one dedicated OS process. Prefer the existing moderation infrastructure when it
can provide suitable scheduling and fresh bulk position data. The existing loop
sleeps five seconds after each cycle; do not silently assume that is adequate for
short boundary grace periods. Measure and document the chosen cadence and data
freshness contract. A separate worker remains an operational option, not a
prerequisite of the library or public API. Avoid an unrelated automod rewrite.

## 3. Geometry library contract

Keep evaluation deterministic and free of RCON, Redis, database access, timers,
announcements, and punishment. It must be usable offline with supplied metadata.
Separate stored geometry from enforcement settings.

Conceptual interface, not a mandated final Python signature:

```python
boundary = resolve_boundary(definition, map_reference, team_context)
result = evaluate_boundary(boundary, world_position)
```

The result must distinguish permitted, prohibited, and unavailable/invalid input.
Include stable relevant zone identifiers and a reason suitable for callers to
interpret. An absent allow-zone match must still identify the violated boundary.
Do not collapse missing calibration or an unsupported layer into permitted or
prohibited. The automod must never punish from an unavailable result.

Provide optional boundary-distance information with explicit units and semantics.
An initial contract can expose distance in metres, or `None` when unsupported.
Do not claim distance to the effective permitted area when only distance to one
shape's edge has been calculated. Distance is informational; the caller owns any
response based on it. Keep valid (0, 0) geometry separate from the runtime game's
spawn-screen/sentinel detection.

Start with sufficient native shapes for user-defined map areas: rectangles and
grid cells/numpads are candidates for reuse. Arbitrary polygons are an extension,
not an initial requirement. Define edge inclusion and tolerance explicitly.
Within one definition, allow regions form a union and deny regions subtract from
it; with no allow regions, the definition only excludes its deny regions. Tolerance
should favour the player at uncertain edges. Exemptions belong to enforcement;
team-relative resolution is explicit input to the library.

## 4. Maps, games, variable layouts, and objective candidates

Use CRCON's game profile and registered layer context. Inspect the already-required
`hllrcon` metadata through a narrow adapter; do not add another RCON client or
vendor an external geofencing implementation. Prefer authoritative layer grids,
offsets, scales, sector bounds, and faction starting directions over duplicated
hardcoded map tables. Add a small explicit native metadata supplement only for a
verified gap, recording its source and tests.

Support **2×5 and 3×5 layouts in either HLL or HLL Vietnam**. An upcoming Vietnam
map prompted this requirement, but layout support must not be gated by title:
the same layout could appear in the original HLL later, or never do so. Treat this
as a geometry compatibility requirement, not a prediction of either game's roadmap
or a reason to invent a map name or coordinates.
Tactical grid dimensions, sector count, objective choices per sector, and playable
footprint are different concepts. Confirm how the actual layer encodes 2×5;
derive behaviour from its geometry rather than mapping that phrase directly to
two grid columns and five rows.

Requirements:

- Derive width and height independently. Do not assume square maps, 10×10 grids,
  three objectives per sector, a fixed playable width, or identical sector shapes.
- Do not assume every supported game mode has five sectors. A specific five-sector
  relative selector may require five verified sectors and report unsupported
  otherwise; custom geometric regions must not inherit that limitation.
- Determine team-relative order from verified starting directions and sector data.
  A faction's name is not its team identity. Preserve CRCON's HLL/HLLV side mapping.
- Keep HLL WW2 and HLL Vietnam catalogs, configuration, and runtime state isolated,
  even where map/layer strings or normalised side names overlap.
- Check map, game mode, and layer compatibility before activation. Unknown geometry
  pauses affected enforcement and appears in status; never guess a WW2 fallback.
- Test synthetic 2×5 and 3×5 references for both game contexts and non-square
  playable footprints now. Add real-map fixtures as authoritative metadata becomes
  available for either title.

### User-supplied objective example and its implications

The user supplied a screenshot of objective metadata on 2026-12-04. It lists
sector indices, objective names, Hardcap Location, and Softcap Location. The
observed candidate counts are:

| Sector index in supplied data | Candidate objectives |
| --- | --- |
| 0 | 1 |
| 1 | 2 |
| 2 | 4 |
| 3 | 2 |
| 4 | 1 |

The user reports that only one candidate objective is active per sector at a
time. This example demonstrates a variable-length candidate list for each sector:
even the description "2×5" must not be interpreted as exactly two candidates in
every sector. The screenshot is supplied design evidence, not a complete map
geometry specification, confirmed release contract, or production fixture.

Model and adapter requirements:

- Represent sectors with variable-length objective collections, e.g. candidate
  counts `[1, 2, 4, 2, 1]`. Do not require a rectangular objective matrix or pad
  missing entries with invented objectives. Do not hardcode this example's counts.
- Separate the candidate catalog, the selected/active objective for each sector,
  sector ownership, and the currently contested sector. They describe different
  state. A catalog alone does not reveal the live selection.
- Preserve source sector indices explicitly. The example uses zero-based indices;
  map them deliberately if a user-facing selector counts sectors from one or from
  the player's home side. Do not conflate source IDs with relative sector order.
- Preserve hardcap and softcap locations as distinct metadata. Multiple candidates
  in the example share a softcap location while having different hardcap locations.
  Shared coordinates must not merge objective identities or imply duplicate data.
- The example includes softcap `(0, 0, 0)`. Zero is a valid metadata coordinate;
  the game's unspawned-player sentinel handling must not invalidate objective data.
- Coordinates are points, not boundary shapes. Do not infer a hardcap radius,
  softcap extent, playable width, or sector rectangle from candidate counts,
  coordinate spacing, or names without verified geometry. Audit upstream generated
  sector geometry too: accepting a variable-length list does not by itself prove
  that inferred bounds are correct.
- A sector-wide boundary remains independent of its active candidate. If a later
  consumer requests an objective-specific boundary, resolve the selected objective
  from reliable current metadata/telemetry. Unknown selection makes that requested
  boundary unavailable; unrelated sector/custom-area protections can still work.

This adds compatibility and test requirements, not automatic objective-following
policies to the initial PR. Native region definitions and verified sector geometry
remain useful without knowing an active objective.

## 5. Request API and source of truth

The automod owns effective enforcement state. Saved definitions are administrator
configuration; runtime requests refer to them or provide validated source-owned
definitions. A module must not rewrite shared saved rules as an activation side
effect. A central Python API must work within or across processes without callers
depending on Redis key formats or worker internals. HTTP exposure is not required
merely to support internal modules.

Conceptual operations:

```python
upsert_request(scope, source, protection_id, boundary, response, lease, reason)
release_request(scope, source, protection_id)
set_manual_override(scope, target_protection, mode, lifetime)
get_status(scope)
```

Required semantics:

1. **Scope:** game and server are explicit or reliably bound to the API instance.
   Include map/mode/layer applicability and the request's round lifetime.
2. **Ownership:** a source may hold multiple independent protections and update
   or release its own requests. Updates are idempotent. A source cannot silently
   take over or delete another source's request. Source strings are attribution,
   not authentication; external/admin operations use existing permissions.
3. **Composition:** independent protections coexist. A player must satisfy every
   applicable protection; an allow region in one does not bypass another's deny.
   Do not implement last-writer-wins or an arbitrary numeric priority system.
4. **Updates/overrides:** a module may replace its own boundary/response without
   changing a shared definition. Cross-source replacement must name its target
   and have explicit authority. Reserve that distinction in the contract; do not
   build a general priority engine for future controllers now. Reject unsupported
   conflicting operations instead of silently inventing precedence.
5. **Release versus suppression:** release removes the source's request. Explicit
   suppression keeps a targeted protection off despite requests for it. A future
   default may resume after release; it must not resume through suppression.
6. **Manual authority:** automatic, force-on, and force-off are distinct states.
   Manual force-on needs a resolvable boundary and response. A manual override
   masks automatic intent rather than erasing it. Support an explicit lifetime;
   use until-next-round as the normal temporary choice and require a deliberate
   persistent choice. Keep the global enforcement stop separate.
7. **Leases:** automatic sources use renewable bounded lifetimes so dead modules
   cannot leave permanent restrictions. Persistent manual configuration is
   distinct. Renewal alone does not change the behavioural revision or timers.
   Expiry removes only that source's request. No default provider exists in this PR.
8. **Concurrency:** request updates, release, expiry, and overrides must resolve
   coherently. Associate action intents with the effective revision and recheck
   it before execution so a queued action cannot punish after a manual stop.
9. **Inspection:** report requested and effective protections, ownership, map scope,
   expiry, overrides, behavioural revision, and unavailability reasons. A module
   must be able to inspect enforcement without owning it.

Use a typed request model and versioned persistence where needed. Document final
signatures, conflict outcomes, and lifetime defaults in the implementation. Keep
the initial API small; do not expose speculative knobs as mandatory fields.

## 6. Automod enforcement behaviour

The boundary-hopping investigation extends this section with retained offence
episodes and optional kick escalation. Follow the
[enforcement change plan](geofences-enforcement-plan.md) for the reasoning,
defaults, reset rules, persistence, and adversarial validation cases.

Use the geometry results to maintain state keyed by stable player ID and effective
protection identity, scoped to the game/server/round. Do not reuse seeding's
name-and-squad warning history for boundary violations.

```mermaid
flowchart TD
    A[Fresh valid observation] --> B[Resolve applicable protections and exemptions]
    B --> C[Evaluate geometry]
    C --> D{Result}
    D -->|Permitted| E[Stop actions; retain episode until sustained compliance]
    D -->|Unavailable| F[Suspend actions and observation; retain episode]
    D -->|Prohibited| G{New offence episode?}
    G -->|Yes| H[Warn and start shared grace budget, or punish if zero grace]
    G -->|No| I{Grace elapsed and action eligible?}
    I -->|No| J[Continue observing]
    I -->|Yes| K[Propose one deduplicated kill or configured kick]
    K --> L[Revalidate freshness and request revision; execute and record outcome]
```

- Support observe, warn, and warn-then-punish responses with grace and cooldown.
  Punish means administrative kill, with optional escalation to kick after a
  configured number of successful kills. Zero grace explicitly skips warnings.
- Retain timers for unchanged protections across lease renewal and status/name
  edits. Brief exits, temporary exemptions, disconnects, and respawns retain grace
  and counts. Sustained observed eligible compliance resets the affected episode.
  Behavioural changes, explicit disable/suppression/removal, verified round/layer
  changes, or bounded inactive retention also reset it.
- Missing, stale, repeated cached, disconnected, unspawned, or invalid observations
  cannot advance grace or sustained-compliance progress. Restart observation after
  a gap, without granting new grace. Reset round-scoped state on verified round changes, including same-map rounds;
  do not treat an Offensive phase timer increase alone as a new round.
- Handle multiple simultaneous violations separately, with at most one geofence
  kill or kick per player/evaluation and an explicit cooldown across overlapping actions.
  Aggregate useful warning reasons where possible. Preserve unrelated timers when
  one protection ends. Do not merely copy the old engine's single winning violation.
- A failed initial warning must not lead to punishment on an assumed successful
  warning. Treat false command results and exceptions explicitly. Retry failures
  without consuming successful punishment counts or producing rapid retry floods.
- Honour dry-run through action execution and expose simulated versus performed
  outcomes. Use CRCON attribution and audit paths. Review collisions with other
  automods' actions; do not imply that geofence-only deduplication solves all kills.
- Player messages identify the area and corrective action. Accept a caller-supplied
  activation/reopening explanation. Do not invent population promises in the automod.

## 7. Future-consumer boundary

The controller roadmap, population/seeding behaviours, and possible replacement of
AutoSettings or refactoring of existing automods are recorded in the separate
[controller and automation agent brief](policy-controller-plan.md). They are not
part of this implementation PR. That brief depends on this API; the library and
automod must not require a controller to be installed or running.

Keep only the integration requirements here: independent protections, scoped
source-owned requests, renew/release, explicit manual authority, inspectable
effective state, and transition events that future consumers can use for player
feedback. Activation conditions and population state machines stay outside the
geofence module. Statistics consumers can remain entirely read-only library callers.

Illustrative acceptance scenario: on Carentan, a manually selected custom deny area,
a simulated lastcap request, and a simulated seeding request coexist. Releasing
seeding opens the area beyond midcap but leaves lastcap/custom protection active.
Manual suppression of lastcap survives source renewal until its chosen expiry.
Exercise this with test request producers; do not implement population control to
demonstrate it.

## 8. Reuse and reference audit

The reference branch is `feat/geofence-old` (the `@` in the discussion denotes the
branch reference). At documentation time it points to `37d680f8`. Read with
`git show feat/geofence-old:<path>`; do not switch branches, merge, or cherry-pick
the complete feature to start this iteration.

| Old implementation | Potential reuse | Required review |
| --- | --- | --- |
| `rcon/geofences/reference.py`, `resolver.py` | Offline hllrcon metadata adaptation, starting sides, sector resolution | Dynamic dimensions, game isolation, unsupported metadata |
| `rcon/geofences/models.py` | Shape validation, grid/numpad conversion, allow/deny evaluation | Separate policy from geometry; remove fixed grid/layout assumptions |
| `rcon/geofences/engine.py` | Freshness, spawn checks, lifecycle resets | Multiple independent violations, action outcome tracking |
| `rcon/geofences/service.py`, `worker.py` | Scope, lease handling, telemetry reuse, command attribution | New request API, manual authority, hosting choice; no strategy dependency |
| `tests/test_geofences.py`, `test_geofence_reference.py`, `test_dynamic_geofences.py` | Geometry and runtime regression scenarios | Keep behaviours aligned with this design |
| Old UI, strategies, conditions, documents, seeding adapter | Later reference only | Outside initial scope unless a minimal control surface needs a small part |

Old strategy/default migrations and schema versions are prototype history, not
automatically a compatibility obligation. Inspect actual deployed consumers before
adding migrations or claiming that old configuration can safely be discarded.

External references:

- [FlorianSW/hll-geofences](https://github.com/FlorianSW/hll-geofences): opinionated
  Go demo of polling, warning, and punishment. Learn from behaviour and pitfalls;
  do not import, vendor, port wholesale, or run it as a sidecar.
- [timraay/hllrcon](https://github.com/timraay/hllrcon): existing dependency and map
  metadata source. Use its relevant metadata through CRCON's adapter, not an
  additional geofence service or parallel RCON transport.

Current checkout integration points: `rcon/maps.py`, `rcon/game/hll/maps.py`,
`rcon/game/hllv/maps.py`, `rcon/automods/automod.py`, `rcon/automods/models.py`,
`rcon/automods/seeding_rules.py`, `rcon/commands.py`, `rcon/rcon.py`,
`rcon/user_config/utils.py`, and `rcon/process_supervisor/`. Existing automation
must remain unchanged; its future integration points are in the controller brief.

At inspection, `pyproject.toml` requires hllrcon >=2.0.0.7 and `uv.lock` pins
2.0.0.7. The initial local `.venv` contained 2.0.0.5; library implementation updated
it to the locked 2.0.0.7 without changing dependency requirements. Confirm actual
metadata coverage; the current CRCON `Map` wrapper does not expose all layer-grid
and sector details. `rcon/server_data.py` exists on the old branch, not the current
checkout; telemetry-sharing reuse requires deliberate integration.

## 9. Implementation order and verification

1. **Audit:** inspect current game profiles, locked metadata, old geometry, command
   outcomes, and automod scheduling. Record reusable pieces and gaps.
2. **Library:** implement typed definitions, map adapter, pure evaluation, zone
   attribution, optional distance semantics, and offline tests. Keep enforcement
   infrastructure out of the library import path.
3. **Automod contract:** implement scoped request storage/resolution, source
   ownership, renew/release, manual overrides, revision checks, and status. Verify
   with simulated producers before connecting real modules.
4. **Enforcement:** add fresh bulk observations, independent violation state,
   warnings/grace/cooldown, outcome-aware execution, dry-run, audit, and minimal
   manual/configuration access. Document scheduling and supported map coverage.
5. **Review:** demonstrate simultaneous protections and selective release, update
   user/API documentation, and leave controller/seeding/default integration as
   explicit follow-up work.

Meaningful implementation tests must cover:

- Inside/outside, boundary edges, tolerance, allow/deny unions, overlapping zones,
  invalid coordinates, attribution, and supported/unsupported distance results.
- Metadata offsets/scales, horizontal/vertical and reversed team directions,
  non-square extents, 2×5 and 3×5 fixtures in both titles, and HLL/HLLV scope isolation.
- Variable objective counts such as `[1, 2, 4, 2, 1]` without padding; shared softcap
  coordinates with distinct hardcaps/identities; valid zero-valued objective metadata;
  explicit sector-index mapping; and unknown versus known active selections.
  Verify sector-wide geometry is unchanged by candidate selection and that missing
  objective-specific geometry does not disable unrelated protections.
- Offline statistics-style use with no RCON/Redis/DB dependency.
- Multiple protections per source, idempotent renewal, lease expiry, release versus
  suppression, manual lifetimes, unauthorised takeover, and queued stale actions.
- Freshness, cached samples, sampling gaps, spawn/team/round transitions, same-map
  restarts, exemptions, compliance, behavioural edits, and unchanged renewals.
- Overlapping warnings/punishments, failed warnings and kills, retry pacing,
  cooldowns, dry-run, and preservation of unaffected protection timers.
- Carentan scenario above with simulated controllers, and existing seeding and
  AutoSettings regression checks appropriate to any touched integration.

Use fake clocks and supplied snapshots rather than sleeps or live-server tests for
these behaviours. The original documentation phase needed document/link/diff checks;
library and automod changes need the relevant offline tests above. Reports must identify what was
tested, remaining metadata gaps, and any deviation from this plan.

## 10. Choices to resolve during implementation

Record these choices with the supporting evidence; do not turn them into hidden
assumptions or additional required user configuration:

- Final internal API signatures, typed result names, and persistence shape.
- Hosting within existing moderation infrastructure versus a separate process,
  based on telemetry freshness, scheduling, and action latency.
- The smallest useful manual configuration/control surface and its permissions.
- Exact supported distance semantics for compound boundaries; return unavailable
  distance where a correct result is not implemented.
- Actual map coverage in the locked dependency and any verified metadata gaps.
- Whether real users have configurations from the old branch requiring migration.

The library is implemented in `crcon_geofences`, packaged alongside `rcon` and
`rconweb`. Importing `rcon` initialises service settings and hooks, so an independent
native package preserves the required offline import behaviour without refactoring
unrelated application startup. The narrow adapter accepts a CRCON game profile
or explicit game ID and reads only the matching registered hllrcon layer catalog.

The automod is implemented in `rcon/geofences`, hosted on an independent cadence
inside the existing automod process. Its scoped request registry and manual
controls are described in the automod guide. Existing squad automods retain their
five-second loop; no controller or new supervised worker is added. GeoFence is
disabled and dry-run by default. Test consumers exercise the future integration
contract without implementing seeding/population policy.

These choices do not reopen the library-first order, single enforcement owner,
controller scope exclusion, or title-independent, data-driven layout requirements.
