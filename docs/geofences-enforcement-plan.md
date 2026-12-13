# GeoFence repeated-offence correction

Status: implemented correction for the user-reported boundary-hopping exploit.
This request extends the initial automod scope to repeated warnings and optional
kick escalation. It does not add a population/default controller or change the
geometry library or existing seeding automod.

## Findings

The old engine deletes a violation at the first permitted sample, so brief exits
restore the entire grace period. Death, disconnect, role/team changes, stale data
and process restarts also discard all progress. A successful kill does not advance
an escalation stage. The shared kill cooldown persists across deaths, potentially
giving a newly spawned repeat offender another protected window.

Seeding uses warning/punishment histories, bounded intervals and a kick stage.
Its squad/name keys, pre-execution counting and reset behaviour should not be
copied: GeoFence needs stable player IDs, independent protection revisions and
counts that advance only after successful command outcomes.

## Implementation direction for this correction

1. Separate current, safely observed violations from retained offence episodes.
   Each episode belongs to a player ID, protection/revision and real/simulated mode.
   Leaving the restricted area stops all actions immediately, but a short exit does
   not erase warning delivery, spent grace, or successful-punishment counts.
2. One grace budget per episode. After the first successful warning, it advances
   during fresh eligible observations, including brief permitted excursions. It
   never restarts for a reminder, another zone of the same protection, death,
   role/team changes or a short disconnect. Missing/unspawned/stale observations
   pause progress and break compliance continuity; they never justify an action.
3. Reset only after `reset_after_seconds` of continuously observed, eligible,
   permitted play (default 120). Keep per-player/protection records through short
   absences; discard inactive records after at least ten minutes to bound storage.
   Verified new rounds/layers, explicit disable/removal/suppression and behavioural
   revisions reset their affected episodes. Exemptions prevent actions immediately.
4. `warning_count` (default 1) is the maximum number of delivered warnings spread
   across that same grace budget. At least the first warning must succeed; failed
   reminders cannot extend the budget. Failed commands have bounded retry delays
   and never consume successful punishment counts.
5. `punishments_before_kick` is optional (default null, preserving kill-only
   configurations). Once enabled, N successful kills are followed by a kick on
   subsequent eligible noncompliance, without another grace period. Failed kicks
   retry with backoff. Observe and Warn responses never kill or kick.
6. Permit explicit zero grace for strict boundaries: detected violations go directly
   to punishment (the action reason supplies the explanation). This deliberately
   skips warning delivery; it does not pretend a warning succeeded.
7. Respect cooldowns within a life. A confirmed increase in deaths can permit the
   next life to be removed without a fresh grace/cooldown immunity. Do not lift
   cooldown on a role change, brief exit or regressing death counter. Deduplicate
   overlapping protections, favour the strongest eligible action, and keep dry-run
   counters/actions isolated. No more than one destructive intent per player/sample.
8. Persist episode progress, not active position observations, in scoped Redis state.
   Only the current enforcer lease owner may checkpoint it. Recover progress after
   restart/takeover, but require fresh spawn/location confirmation before acting.
   Attach episode IDs to intents and revalidate them, freshness, round, ownership
   and policy revisions before commands. Save successful outcomes promptly.
9. Update the generated JSON contract, compact inspector, player messages, activity
   details and operator/agent documentation together. JSON sharing carries response
   configuration, never player offence history.

```mermaid
flowchart TD
    A[Fresh eligible position] --> B{Permitted?}
    B -->|Yes| C[Stop actions; retain warning, grace and counts]
    C --> D{Continuously clear for reset duration?}
    D -->|Yes| E[Reset this offence episode]
    D -->|No| A
    B -->|No| F{Existing episode?}
    F -->|No| G[Warn once and start grace, or skip warning for zero grace]
    F -->|Yes| H[Resume same grace and counts]
    G --> I{Grace spent and action eligible?}
    H --> I
    I -->|No| A
    I -->|Yes| J{Configured successful-kill limit reached?}
    J -->|No| K[Revalidate and attempt kill]
    J -->|Yes| L[Revalidate and attempt kick]
    K --> M[Count success only; checkpoint; require new spawn evidence]
    L --> M
```

## Edge cases to verify

- Repeated sub-grace entries separated by one permitted sample; alternating every
  sample; moving between zones of the same boundary; allowance in another boundary.
- Genuine sustained compliance, and its interruption by invalid/missing telemetry.
- Death, reconnect, role/name/team changes, flags/level exemptions and stationary
  play after spawn confirmation. Initial unchanged positions remain ambiguous in
  the available RCON data: do not invent an alive signal or punish deployment UI.
- Warning delivery latency/failure, failed reminders, kills/kicks returning false or
  raising, deferred/cancelled intents and completions from an older episode.
- Different grace/cooldown/escalation settings on overlapping protections; dry-run
  changes; renewed leases versus edited/released/suppressed protections.
- Process restart, lease takeover/loss during checkpoint/action, round changes,
  disabled enforcement, malformed persisted state and record retention expiry.

This is polled administrative enforcement, not a server-side movement/capture lock.
Positive grace intentionally permits some entry time, and polling/network delays
cannot be eliminated. Strict point protection should cover the full relevant
capture area and can use zero grace; no claim is made to undo capture progress or
observe crossings that occur entirely between snapshots.
