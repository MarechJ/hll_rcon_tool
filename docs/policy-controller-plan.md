# Future Policy Controller and automation: agent brief

Status: future design intent, recorded 2026-12-04. This is a separate workstream
from the GeoFence library and automod. It does not authorise implementation or
replacement of existing modules as part of the GeoFence PR.

## 1. Purpose and relationship to GeoFence

A general server **Policy Controller** could evaluate server conditions and
request changes through module APIs. Its purpose may be comparable to BattleMetrics
Triggers, with no requirement for a BattleMetrics dependency or integration.

GeoFence is one potential consumer of those decisions, not the controller's whole
purpose. Server settings and other module actions may eventually be consumers too.

Read [the GeoFence implementation plan](geofences-plan.md) for the geometry and
enforcement contract. Preserve this separation:

- The controller decides **when** a policy applies and explains why.
- The GeoFence request API records the controller's scoped intentions.
- The GeoFence automod owns effective restrictions, boundary warnings, violation
  timers, and punishment. The controller must not implement another geofence enforcer.
- The geometry library remains usable offline by statistics and other consumers.
- GeoFence remains usable through manual configuration without this controller.

Use typed module APIs rather than editing another module's shared configuration
or depending on Redis key formats. Do not build a universal action/plugin system
in anticipation of unconfirmed use cases.

## 2. Candidate policies and practical requirements

### Independent protections

Midcap, lastcap, custom restricted areas, and event boundaries have independent
lifecycles. Ending seeding may open midcap while lastcap remains protected or can
be protected again later. Do not represent the whole server with one seeding
on/off flag or assume every policy follows one linear sequence of phases.

Sector policies must also remain independent of candidate-objective counts. The
[GeoFence map requirements](geofences-plan.md#4-maps-games-variable-layouts-and-objective-candidates)
record a supplied example with counts `[1, 2, 4, 2, 1]`, one selected objective per
sector, and shared softcap locations. A future objective-specific policy must use
the actual selected objective and verified geometry; it must not assume uniform
candidate counts or infer the live selection from the catalog. Sector ownership,
contested-sector state, and candidate selection are separate inputs.

### Stable population transitions

Low-population protection needs separate activation and recovery thresholds,
confirmation using fresh observations, and hysteresis between the thresholds.
Brief fluctuations must not repeatedly toggle restrictions. Prefer a confirmation
duration in user configuration over a count tied to polling frequency; repeated
cached samples must not count as consecutive fresh observations.

Keep reversible protection separate from once-per-round release. A seeding
boundary can stay open after population later drops while a lastcap policy can
reactivate during that same round. Define round identity explicitly, including
same-map rounds, without interpreting every phase timer reset as a new round.

### Manual authority and lifecycle

Respect the GeoFence API's automatic, force-on, and force-off states and their
explicit lifetimes. Renewing an automatic request must not undo an administrator's
stop. Distinguish condition-driven release, deliberate manual suppression,
request/lease expiry, and map/round changes.

Controller restart and unavailable observations need defined recovery behaviour.
Unknown data is not a false condition to invert into an activation. Define how
confirmation, round memory, and source requests recover without stale actions or
silently restoring restrictions an administrator stopped.

### Player and administrator feedback

Explain which area is restricted and the actual condition that will reopen it.
Announce activation and release once per transition, rather than once per poll.
Derive feedback from effective state: an automatic request suppressed by an
administrator must not announce that protection is active.

Expose the policy's requested state, pending confirmation, effective state,
manual override, data availability, and reason in status. Consume or correlate
GeoFence transition events rather than adding a competing announcement path.

### Defaults and usability

A future default provider can select policies by game/map/mode/layer. Define
release versus explicit suppression carefully so defaults cannot undo a manual
stop or unexpectedly replace an independent protection.

Use a few presets for common tasks, such as seeding, low-population protection,
always-active protection, and manual control. Advanced conditions may be useful,
but common workflows should not require a generic condition language or an
administrator-maintained priority system. Do not copy the old branch's complete
strategy editor as a prerequisite.

## 3. AutoSettings and automod evolution

The controller could eventually replace **AutoSettings**, but that is a proposal
requiring its own design, compatibility assessment, and migration work.

The future scope may also include integrating or refactoring parts of existing
automods. It is not a decision to replace every automod. Review responsibilities
individually: policy activation, player violation detection, and enforcement can
have different owners. A controller selecting a seeding boundary should not absorb
the GeoFence automod's enforcement or unrelated forbidden-role/weapon handling.

Before implementing any replacement or migration:

1. Inventory existing AutoSettings rules, defaults, conditions, command execution,
   multiple-rule behaviour, permissions, attribution, and game/server scoping.
2. Inventory affected automod behaviours, including warning/punishment history,
   exemptions, event-driven weapon handling, dry-run, and operator expectations.
3. Map supported behaviours to the new design and identify unsupported cases
   explicitly. Do not silently drop, reinterpret, or auto-convert ambiguous rules.
4. Define coexistence and ownership so old and new automation cannot fight over
   settings, emit duplicate announcements, or punish through competing paths.
5. Design validation, preview/dry-run, migration, rollback, and cutover before
   changing the current modules. Add appropriate regression coverage.

Current investigation points are `rcon/auto_settings.py`,
`rcon/user_config/auto_settings.py`, `rcon/conditions.py`, `rcon/api_commands.py`,
`rcon/automods/automod.py`, and `rcon/automods/seeding_rules.py`. Recheck the current
checkout when beginning that work rather than assuming this list is exhaustive.

## 4. Suggested future implementation sequence

1. Complete the GeoFence library and automod with the request contract and
   simulated-consumer tests. No controller implementation is needed to do this.
2. Agree the first controller use case and its small user-facing configuration.
   Define conditions, observation freshness, transitions, and recovery semantics.
3. Implement that controller through the public request API, with fake-clock tests
   for hysteresis, confirmation, round release, restarts, and manual overrides.
4. Add additional consumers or default selection only when their semantics are
   specified. Keep each module's enforcement responsibility explicit.
5. Evaluate AutoSettings replacement and individual automod changes as separately
   scoped follow-ups with migration plans and regression tests.

Illustrative integration scenario: custom Carentan restrictions, lastcap protection,
and a seeding boundary coexist. Releasing seeding preserves the other restrictions;
low-population recovery affects only its owned protection; manual suppression
survives automatic renewals. This scenario is an acceptance target for controller
integration, not permission to implement its population logic in the GeoFence PR.
