# GeoFence automod and module API

The GeoFence automod is hosted in the existing `automod` process. A dedicated
thread gives it an independent polling cadence; no additional Supervisor program
or external geofence service is required. Geometry remains in the offline
[`crcon_geofences` library](geofences-library.md).

This phase implements manual configuration, source-owned requests, explicit
administrator overrides, enforcement, status, and events. Automatic map-default,
population, seeding, and general Policy Controllers remain deferred. No existing
seeding rules are migrated to GeoFence automatically.

## Operator setup

Use the normal configured CRCON environment/container, including its database and
Redis. The existing `manage.py` startup initialises application/database services.

```sh
python manage.py geofences example > geofences.json
python manage.py geofences configure geofences.json
python manage.py geofences configure geofences.json --apply
python manage.py geofences status
```

The example is **disabled and dry-run**. Edit it, validate, and explicitly save
before enabling it. `configure` validates without saving unless `--apply` is used;
it replaces the complete GeoFence configuration for the process's game/server.
Restart an already-running automod process after deploying the code so it starts
the hosted thread. Subsequent configuration changes are loaded during polling.

`GeoFenceUserConfig` contains:

| Setting | Default | Purpose |
| --- | --- | --- |
| `enabled` | `false` | Global enforcement switch, including manually forced protections |
| `dry_run` | `true` | Simulate warnings/kills/kicks and record their outcomes |
| `poll_seconds` | `1` | Wait after each GeoFence evaluation |
| `max_sample_age_seconds` | `3` | Freshness and maximum observation-gap limit |
| `manual` | `[]` | Explicitly configured protections owned by `manual` |

Each protection has a key (`source`, `protection_id`), a library `Boundary`, a
human-readable `label`, an optional explanatory `reason`, and a response:

```json
{
  "action": "punish",
  "grace_seconds": 15,
  "warning_count": 1,
  "punishments_before_kick": null,
  "reset_after_seconds": 120,
  "cooldown_seconds": 30,
  "tolerance_cm": 200,
  "dry_run": false
}
```

`observe` records violations, `warn` sends warnings, and `punish` warns
then administratively kills after the grace budget. A protection's dry-run setting
cannot turn off global dry-run. Teams default to both normalised sides. Optional
exemptions cover player IDs, roles, flags, and players at or below `through_level`.
The library boundary can scope compatibility to a map, game mode, or layer.

| Response setting | Default | Meaning |
| --- | --- | --- |
| `grace_seconds` | `15` | One grace budget per offence episode; `0` skips warnings and punishes detected entry |
| `warning_count` | `1` | Maximum successful warnings per episode, from 1 to 10; additional warnings share the same grace budget |
| `punishments_before_kick` | `null` | Kicks disabled; set 1–100 to kick on a further violation after this many successful kills |
| `reset_after_seconds` | `120` | Continuously observed eligible time in permitted space needed to reset grace and counts, from 5 to 3600 seconds |
| `cooldown_seconds` | `30` | Same-life action cooldown; also the reminder interval for Warn-only mode |

Brief exits do not restore grace. After the first warning succeeds, fresh eligible
observations advance the budget even during short permitted excursions. A player
alternating inside/outside on every check therefore cannot acquire unlimited
grace. Actions occur only while a fresh observation shows a violation. Sustained
compliance resets only that protection's episode. In Warn-only mode additional
warnings use `cooldown_seconds`, with no kill or kick escalation.

For example, `grace_seconds: 10`, `warning_count: 2`, and
`punishments_before_kick: 2` sends warnings at the start and around five seconds,
kills on an observed violation after the shared ten seconds, kills a confirmed
repeat offender again, then kicks on a further eligible violation. Brief exits
or respawns between these actions preserve the counts. Failed commands never
consume a successful-warning or successful-kill count. Existing JSON files remain
valid; kick escalation is disabled unless explicitly configured.

This is explicit manual selection, not a default/conditional policy provider.
The subsequent [GeoFence workspace](geofences-ui.md) adds map editing, shared
Visual/JSON drafts and permission-controlled browser operations.

## Requests from other modules

Application modules use this internal Python API. Geometry/statistics callers
that do not want enforcement should use the library directly.

```python
from crcon_geofences import Boundary, Zone
from rcon.geofences.models import Response
from rcon.geofences.service import GeoFenceService

service = GeoFenceService.for_rcon(rcon)
requests = service.source("example_module")

requests.upsert_request(
    "midcap",
    boundary=Boundary(
        id="midcap-boundary",
        game=rcon.game_profile.game,
        game_modes=("warfare",),
        zones=(Zone(id="enemy-territory", mode="deny", sectors=(4, 5)),),
    ),
    label="Enemy territory beyond midcap",
    reason="This area is temporarily restricted.",
    response=Response(action="punish", grace_seconds=15),
    ttl_seconds=15,
)

# Renew with the same ID and behaviour before expiry; timers are preserved.
# Release only this module's midcap protection when it no longer applies.
requests.release_request("midcap")
```

This example illustrates the contract; no seeding/population controller is wired
to it. A source can own multiple protections. Updates and releases affect only
that source's key. Boundary/response and exemption changes create a new behavioural
revision; label/reason edits and lease renewals do not reset grace periods.
Expired or released requests get a fresh revision when recreated.

Requests accept `teams`, `exemptions`, and an optional verified `round_id`.
Automatic leases must be integer seconds from 1 through 3600. Round-scoped
requests apply only to that exact verified round. Game/server state is isolated.
Publication does not enable the global automod or disable its dry-run setting.

The administrative configuration source `manual` is reserved. Source names are
internal attribution, not authentication. New HTTP/chat endpoints must use the
project's permission checks before exposing administrative operations. The
[workspace API](geofences-ui.md#browser-api-and-permissions) does so with separate
view, edit and control permissions. Cross-source last-writer-wins replacement is unsupported;
independent protections compose and must all be satisfied.

## Administrator overrides

```sh
# Suppress exactly this protection until the next verified round.
python manage.py geofences override example_module midcap force_off

# Explicitly persist suppression across rounds.
python manage.py geofences override example_module midcap force_off --persistent

# Remove suppression and follow source requests again.
python manage.py geofences override example_module midcap automatic
```

Force-on requires a complete replacement `Protection` JSON file:
`override SOURCE ID force_on --definition protection.json`. Its key must match
the target. Supply `--persistent` deliberately, or use the default verified-round
lifetime. Its definition continues to apply if the original source releases or
expires, subject to boundary compatibility and the global enable/dry-run controls.

Internal administrative equivalent:

```python
service.set_manual_override(
    target,
    "force_off",
    by="administrator",
    round_id=verified_round_id,
)
# Persistent alternative: persistent=True, without round_id.
```

Source renewals never undo manual suppression. Returning to `automatic` retains
a revision marker so rapid off/on changes also invalidate previously queued
actions. Repeating an unchanged override is idempotent. Overrides do not erase
underlying requests, and their lifetimes are separate from source leases.
Persistent overrides are held in Redis without expiry; their durability follows
the deployment's Redis persistence. Manual definitions themselves use CRCON's
database configuration.

## Enforcement and scheduling

- Session and bulk player observations are fetched through the existing CRCON
  transport. The GeoFence path bypasses cached/enriched `get_players()` and cached
  gamestate, and does not fetch per-player positions individually. Other existing
  modules keep their own sampling; this phase does not introduce a global telemetry
  cache. Profile flags are fetched only when a request needs flag exemptions.
- A one-second configured wait means work time plus that wait, not a hard real-time
  guarantee. A bounded command budget leaves time for the next sample when actions
  are slow. Unsent warnings remain eligible on a later fresh sample.
- A valid registered layer, matching session mode, and verified MapsHistory entry
  are required. Missing, guessed, ended, mismatched, or future-dated history pauses
  enforcement. Enabling GeoFence after starting CRCON mid-round may therefore wait
  for a verified match start. Full layer/start identity detects same-map rounds;
  Offensive phase timer resets do not create a new round.
- Initial unchanged positions, unspawned zero positions, team/death changes,
  invalid observations, and disconnects are handled before enforcement. Stale data,
  clock regressions, or excessive gaps invalidate current action evidence and
  interrupt compliance recovery, without erasing offence progress. Role/name
  changes do not grant new grace; current exemptions are still respected.
  Re-reading the same sample never advances enforcement.
- Violations use stable player IDs and independent protection revisions. Returning
  to permitted space or becoming exempt clears only the current violation;
  the retained episode prevents repeated short exits or exemption changes from
  replenishing grace. Releasing midcap does
  not clear lastcap/custom-area timers. Unavailable geometry is reported by side;
  unrelated valid protections can continue.
- An initial warning must succeed before a nonzero grace budget starts. Failed warnings
  retry after five seconds. The failed-kill retry delay is the smaller of five
  seconds and the response cooldown, followed by the next eligible fresh check.
  False RCON results and exceptions are both
  failures. Simulation is tracked separately and cannot arm a live violation.
- Warnings aggregate eligible protection labels/reasons. Simulated and live groups
  stay separate. At most one GeoFence kill or kick is proposed per player/evaluation;
  an eligible live action takes precedence over simulation, and an eligible kick
  takes precedence over a kill within the same mode.
  Shared per-player GeoFence cooldowns prevent overlapping boundaries from causing
  successive immediate kills. A confirmed increase in deaths allows enforcement
  on the new life without another grace period or the old life's cooldown.
  Reconnects or regressing death counters cannot lift cooldowns. Successful live
  removal requires new spawn/location evidence before another action. Cooldowns
  are scoped to the verified round.
- Before each action, the automod rechecks sample freshness, verified round,
  ownership, global controls, request expiry, and effective revisions. A stale or
  changed request cancels the queued action. Commands already sent to the server
  cannot be recalled.
- CRCON's existing command attribution/history path is used with author
  `AutoMod_GeoFence`. GeoFence outcome events distinguish simulated, performed, and
  failed attempts. Other weapon/role automods retain their own actions: this is
  GeoFence deduplication, not a new global punishment arbitration system.

A scoped 60-second Redis ownership lease prevents multiple GeoFence enforcers
from acting concurrently. A crashed process can delay takeover until that lease
expires. Status expires after 60 seconds and reports stale samples sooner.
Offence progress and cooldowns are checkpointed in scoped Redis under the owning
lease. Restarts/takeovers preserve delivered-warning and successful-kill counts
and consumed grace, but require fresh spawn/location observations; saved state
never authorises an action by itself. Missing/invalid telemetry pauses progress.
Inactive episodes expire after at least ten minutes, or the longer configured
compliance-reset duration. Explicit disable, release, suppression, behaviour
changes, and verified round/layer changes end the affected episode. Lease renewals
and label/reason edits preserve it. Source requests and overrides survive
according to their Redis lifetimes; persistent manual settings stay in the database.
Redis persistence/recovery determines whether runtime progress survives a Redis
restart. Corrupt checkpoints suspend enforcement for operator investigation.

GeoFence sends polled administrative commands; it does not disable the game's
capture mechanic or undo capture progress. Nonzero grace allows some time in the
area. For stricter point protection, use zero grace and geometry covering the
entire capture area. Crossings between samples cannot be reconstructed. Raw HLL
telemetry has no authoritative alive flag: spawn confirmation requires a position
change after first sighting, reconnect, or death. A player initially observed
stationary remains ambiguous until movement. A command acknowledged before an
application crash may not have its count checkpointed; Redis action claims pace
uncertain retries rather than promising exactly-once delivery.

See the [anti-hopping plan](geofences-enforcement-plan.md) for the investigation,
reset matrix, and deliberate differences from seeding's squad/name watch state.

The configuration name is `GeoFenceUserConfig`, separate from the old branch's
`GeofenceUserConfig` prototype. Old strategy/default records are not migrated or
deleted. Prototype users must review/recreate their manual configuration and
stop any independently running prototype enforcer before enabling this one.

## Status, events, and tests

`service.registry()` inspects requests and overrides. `service.get_status()` shows
the latest runner state and resolved decisions, including ownership, expiry,
revision, override, map applicability, and geometry limitations. `round_id` is the
verified token needed for round-scoped API operations.

`service.events(after=cursor, limit=100)` reads up to 500 ordered events. Use the
returned `event_id` as the next cursor. The stream retains approximately 500 recent
events, so it is an operational feed rather than a permanent audit archive.
Protection transitions, violations, offence resets, and action outcomes (including
kick, episode ID, and successful counts) are available to later
announcement/controllers without requiring knowledge of Redis key formats.

Offline contract tests use fake clocks, Fakeredis, and fake RCON responses:

```sh
HLL_MAINTENANCE_CONTAINER=1 SERVER_NUMBER=1 .venv/bin/python -m pytest \
  --confcutdir=tests/geofence_automod tests/geofence_automod
```

The maintenance flag avoids application hook startup in the test harness; it is
not required to run GeoFence in a normal configured deployment. Live-server
latency and actual player messaging still need deployment validation before
turning off dry-run.
