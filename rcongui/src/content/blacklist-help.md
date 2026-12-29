# How blacklist works

## What is a blacklist?

A blacklist prevents selected players from joining or staying on your gameservers.
CRCON stores these decisions in its database and enforces them through the game's
remote administration connection (RCON). A game's own ban list and CRCON's blacklist
records are related, but they are separate sources of information.

## Lists, records, and servers

A **list** groups records and chooses which servers enforce them. For example,
Community bans might apply to all servers, while Event restrictions applies only
to an event server. A list assigned to no servers does not enforce its records.
A **record** identifies one player, gives the reason, and optionally sets an end date.

Use **New** in the lists panel to create a list. Its options menu changes its
settings. Use **New record** above the results to add a player; search by name or
player ID, then choose the destination blacklist and reason.

## Enforcement modes

Each list chooses how CRCON enforces its records:

- **Kick Only:** kick the player when they connect, without writing a gameserver ban.
- **Ban On Connect:** apply the ban when the player connects, so they can see the reason.
- **Ban Immediately:** synchronize the ban to the gameserver without waiting for a connection.

CRCON must be running and able to reach the selected gameservers to apply changes.
A saved record does not prove the game has already received the change.

## Expiration and removal

A record with no expiration remains in effect until removed or expired manually.
A finite record stops applying after its expiration. Expired records remain
available for review; enable **Show expired records** to find them.

**Expire record** ends that record's restriction. **Delete** permanently removes
it. Other applicable blacklist records or separate gameserver bans can still
restrict the player. Check the other lists and the gameserver's ban state when
investigating why someone remains banned.

## Finding records

Use the search panel to filter by player ID, player name or reason, blacklist,
and expiration. Results can be shown as cards or a table. Choose a page size and
use the numbered pages to browse the results. Editing or deleting a list uses
its options menu; deleting a list also deletes its records.

VIP does not override a blacklist. A player can have VIP queue priority and still
be blocked by an applicable blacklist record.
