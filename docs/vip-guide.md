# VIP: a practical guide

VIP is a player’s eligibility to use a gameserver’s VIP access system. In Hell Let
Loose and Hell Let Loose: Vietnam, the game’s VIP/reserved-slot and queue settings
control how that access is used. Adding a player to a VIP list does not create an
extra slot, grant administrator powers, or guarantee an immediate connection.

The gameserver keeps its own VIP roster. CRCON adds organization, expiration
dates, automation, and sharing on top of that roster. You manage the rules in
**VIP Lists**; **Gameserver Status** shows who the selected server reports as VIP.
CRCON means Community RCON; it talks to the game through its remote administration
connection (RCON).

## Start here

1. **Already have VIPs on the server?** Open **Gameserver Status → Import gameserver
   VIPs**. Choose the default list, review, and confirm. Import copies memberships
   into CRCON without removing them from the server. Existing destination records
   are preserved. A VIP without a known CRCON expiration is imported as indefinite.
2. **Grant new VIP:** open a player’s **Manage VIP** command, choose **Add**, select a
   list, and review its expiration. For a single list, **Add record** works too.
3. **Check the result:** changes are sent to the servers assigned to the list
   automatically. Use **Gameserver Status → Preview changes** to inspect what
   still needs to be added or removed. Applying that preview is a separate action.

New installations normally have an empty default list for each configured server.
You can start using it immediately. Creating more lists is optional.
When upgrading an existing installation, **Migrated Server #N** contains that
server’s legacy VIP records and becomes its default. An extra empty default list
is created only when the server has no applicable owned list to use.

## Lists, records, and servers

A **list** groups memberships for a purpose, such as Supporters, Seed rewards, or
Community staff. Each list applies to selected CRCON servers, or to all servers.
A **record** is one player’s membership in one list. A player can belong to several
lists, with a different expiration in each.

The **default list** is the suggested destination for new records on that server.
It does not override other lists or give its players a higher priority. Changing
the default does not move existing memberships.

The list’s **new VIP duration** sets the initial expiration when a record is
created. A seven-day duration starts at entry time. Indefinite means no scheduled
expiration. **No default duration** leaves the expiration to each record;
**Never expires** explicitly selects indefinite VIP as the default. Both leave a
new record indefinite if no expiration is supplied, but only Never expires can
be applied to existing records with the list’s bulk duration action. An explicit
record expiration overrides either setting. Changing a list’s default duration
does not change existing records.

List settings also include optional **flags** (CRCON player badges) and how long
to retain expired records. These settings do not create extra gameserver slots.
Deleting expired records is housekeeping; VIP eligibility already ends at expiry.

## What happens when a player has several records?

CRCON combines all applicable active, unexpired memberships for each server.

- Any applicable indefinite membership keeps VIP active indefinitely.
- Otherwise, the latest applicable expiration determines how long VIP lasts.
- Durations in separate lists are not added together automatically.
- Expiring, deleting, or deactivating one membership does not revoke another.
- A list assigned only to server #1 does not grant access on server #2.

**Example:** Alice has Supporters VIP until June 30 and Seed rewards VIP until
June 12. She has VIP until June 30. Removing her Supporters membership leaves the
Seed rewards membership, if it has not already expired.

**Example:** Bob has indefinite Staff VIP and a three-day event reward. His Staff
membership keeps VIP active when the event reward expires.

## Add, extend, shorten, and move

**Manage VIP** works for one player or a mixed bulk selection from online players
or player cards.

- **Add** creates missing memberships in the selected list. Choose the list
  default, a custom duration, a future date, or indefinite VIP. Existing records
  in that list are preserved, including inactive and expired records.
- **Edit → Extend** adds time to every active finite membership across all owned
  lists, including lists on other servers. Expired active records start from now.
- **Edit → Shorten** subtracts time from every active finite membership. A date
  reaching now expires immediately. Already expired records stay unchanged.
- **Create VIP for players without active VIP** lets Extend grant the entered
  duration in a fallback list. An inactive finite fallback record can be
  reactivated. Other inactive records are retained; indefinite records are never
  converted to finite VIP by this operation.

Indefinite and partner memberships are preserved by time adjustments. The review
shows every change and skip. Creating missing records requires add permission.

**VIP Lists → Bulk actions → Extend VIP / Shorten VIP** adjusts only the selected
records in that list. It does not change other lists or create memberships.

**Move to another list** is available from a record’s move icon or **Bulk actions**.
A move deletes the source record and creates a new active destination membership,
using the destination list’s initial duration and flags. Names and notes are
retained. The previous expiration is replaced. A destination conflict cancels the
whole move, so review it before confirming.

Use **Never expires** to remove an expiration explicitly. In Manage VIP → Edit,
it affects active owned memberships across all lists; inactive and partner
records stay unchanged. In a list's bulk actions it affects the selected records
and preserves their activation states. Use Add for a player without a membership.

When adding a record, search by name or player ID and select a database result to
fill both fields. Known names are displayed when editing. A fallback name is
used only when CRCON has no saved player alias.

The lists panel stays on the left on desktop and above the records on small
screens. Records use the same numbered pagination and page-size choices as the
blacklist page (50 per page initially). Sorting applies before pagination. The
header checkbox selects the current page; selection is kept across pages for
bulk operations. List and filter changes return to the first page.

## What the labels mean

- **Active:** this list record can grant VIP on its assigned servers. It does not
  prove the gameserver has already received the change.
- **Inactive:** the record is retained but does not grant VIP.
- **Expired:** the record’s end time has passed; it no longer grants VIP.
- **Indefinite:** a CRCON membership has no scheduled end time.
- **Pending identity:** CRCON needs a valid identity mapping before this record can
  be sent to the game. It does not grant VIP yet.
- **Managed:** a VIP reported by the server has an active applicable CRCON record.
- **Server only:** the server reports VIP, but CRCON has no active applicable
  membership for it. It may be unmanaged, or awaiting removal after expiry. Its
  expiration is not known from the gameserver roster alone.

HLL uses Steam64 IDs for normal list records. HLL: Vietnam uses network IDs, with
Steam mappings where known. Use player search rather than guessing an ID.
A Steam64-only Vietnam entry may wait for an unambiguous network identity.

## Synchronization and server-only VIPs

Synchronization compares the combined eligible memberships with the gameserver’s
roster, then adds or removes VIP access through RCON. It does not delete list
records. CRCON attempts this after list changes, on handler startup, and during
periodic checks (normally every five minutes). Expiration depends on this service
being running and able to reach the gameserver; the game does not run CRCON’s
expiration timer itself.

**Preview changes** reads and compares state without changing the gameserver.
**Synchronize now** asks CRCON to apply the current plan. A failed connection or
bad RCON password leaves the saved memberships in the database; check the error
and server configuration, then retry after fixing the connection.

Player names use the latest saved CRCON alias when available, otherwise the
gameserver's stored VIP comment. Older comments may contain `NO NAME IN CRCON`;
that is old fallback text, not evidence that player history or VIP data was lost.

The table shows VIPs reported by this server. Dates shown beside them come from
CRCON’s memberships, not an expiration supplied by the game. A missing recorded
expiration for a server-only VIP does not establish an indefinite CRCON grant.
Refresh fetches the latest available result from CRCON; roster reads can be cached for up to five minutes and may
lag behind a change. The synchronization preview checks the gameserver directly.

Under **Advanced settings**, choose what happens to VIPs outside CRCON’s active
lists. **Keep server-only VIPs** is the initial policy. Previously managed VIPs
can still be removed after their last grant ends. **Remove server-only VIPs** also
removes unrelated native VIPs during synchronization. Import existing memberships
and review the preview before choosing that stricter policy.

**Example:** You installed CRCON on a server with 80 native VIPs. Import them into
a list first, review their dates, and keep the server-only policy while checking
the result. Do not enable removal just to make the table look tidy.

## If something looks wrong

- **Active record, but missing on the server:** check the list's assigned servers,
  then preview synchronization. Check any connection error and confirm the VIP
  synchronization service is running.
- **VIP remains after deleting a record:** another applicable list may still grant
  it. Check all the player's memberships, then preview synchronization.
- **An expired VIP is still on the server:** dates are enforced by CRCON's next
  successful synchronization. Check the sync status and RCON connection.
- **A player shows an ID instead of a name:** CRCON may not have seen that player
  yet. The ID is still the membership's identity; a manual name is just a label.
- **The player is managed and present, but cannot join:** check the game's VIP
  slots, queue, and connection rules. A CRCON membership does not reserve extra
  server capacity.

## Seeding rewards

Seed VIP grants eligible seeders a membership in the configured reward list, or
the server’s default list. With `reward.extend_existing_vip` off (the default),
players who already have effective VIP are skipped.

When **Extend existing finite VIP time** is enabled, each reward uses the latest
applicable finite expiration, including earlier Seed VIP rewards, and adds the
reward duration. Only the reward list’s record is updated. Players with active
indefinite VIP are skipped entirely.

**Example:** A supporter’s VIP ends June 30. A three-day seed reward creates a
Seed rewards membership ending July 3, while the supporter record stays June 30.
Another three-day seed reward extends the Seed rewards record to July 6.

## Partner lists

An owned list can be shared with another community using a revocable read-only
key. An imported partner list is a separate list here: normal record edits and
time adjustments cannot change the partner’s records. Approval, exclusion, local
settings, and **Copy to own list** let you control how those memberships apply.

The sharing server sends a display name for each known player. A receiver uses
that name when no local alias is saved; local names take priority. Receiving a
partner name does not add it to local player history or approve the membership.
To fill names on an older import, update the sharing server and use **Sync now**.

Use **Sync now** in the partner list header to fetch the latest partner records.
Partner settings are in the list’s options menu. If a
partner feed fails, imported memberships are suspended locally until a successful
sync restores eligible entries. Other owned memberships can still grant access.

## More detail

- [Sharing, approvals, and partner imports](vip-list-sharing.md)
- [API reference and integration examples](vip-lists-api.md)
- [Upgrade and migration instructions](vip-lists-migration.md)

The game’s RCON interface exposes VIP membership and VIP slot settings as
separate controls. See the [HLL RCON V2 protocol reference](https://hllrcon.com/assets/docs/Hell%20Let%20Loose%20-%20Rcon%20V2-1.pdf),
especially Add VIP, Remove VIP, and Set VIP Slot Count. Joining behavior remains
controlled by the game and its server settings.
