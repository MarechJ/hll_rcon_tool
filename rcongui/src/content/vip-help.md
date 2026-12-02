# How VIP works

VIP is a player’s eligibility to use the gameserver’s VIP access system. The game’s
VIP slots and queue settings determine joining behavior. CRCON adds lists,
expiration dates, automation, and sharing; a membership does not create an extra
slot or grant administrator powers.

## Start here

1. Already have VIPs on the server? Open **Gameserver Status → Import gameserver
   VIPs**, choose a list, review, and confirm. Existing records are preserved.
2. To grant VIP, open a player’s **Manage VIP → Add**, or use a list’s **Add record**.
   The server’s default list is the suggested destination.
3. Check **Gameserver Status → Preview changes** if you want to see what still
   needs to be sent to the server. Preview does not change the server.

An empty default list is normally created for each configured server. More lists
are optional: create them when you want separate groups such as Supporters,
Staff, or Seed rewards. A list only grants access on its assigned servers.

## What happens when a player has several records?

Each record is one membership in one list. CRCON combines the active, unexpired
memberships that apply to the selected server. The latest expiration wins, and
an indefinite membership keeps VIP active. Separate durations are not added
automatically. Removing one membership does not revoke another.

**Example:** Supporters VIP until June 30 and an event reward until June 12 give
VIP until June 30. An indefinite Staff membership keeps VIP after both expire.

## Changing VIP time

**Manage VIP** works for one player or a mixed bulk selection. **Add** creates
missing memberships and preserves existing records. **Edit → Extend / Shorten**
adjusts active finite memberships across all owned lists, including other servers.
**Edit → Never expires** removes expiration from active owned memberships; inactive
and partner records stay unchanged. Extend/Shorten preserve indefinite memberships. Extend can create a fallback
membership for players without active VIP when that option is enabled.

For changes in just one list, select its records and choose **Bulk actions →
Extend VIP / Shorten VIP**. Expired active records start from now when extended;
shortening past the remaining time expires the record immediately. Review shows
every change and skip.

A list’s default duration applies to new entries. **No default duration** leaves
expiration to each record; **Never expires** explicitly defaults to indefinite
VIP. Both produce an indefinite record if no expiration is supplied. Changing
that setting does not change existing dates. **Move to another list** creates a new active destination
record using that list’s duration, replacing the source record and its expiration.

VIP Lists uses numbered pages and a page-size selector. The header checkbox
selects only the current page; selected records on other pages are retained for
bulk actions. Changing the list or filters returns to the first page.

## Reading Gameserver Status

Every row is a VIP reported by that server. **Managed** means an active applicable
CRCON membership exists. **Server only** means none exists; import it to manage
its dates, or check for expired records awaiting removal. **Not recorded** is not
an indefinite CRCON grant. Dates on this page come from CRCON, not the game.
Player names prefer saved CRCON aliases over gameserver VIP comments. An old
comment containing “NO NAME IN CRCON” does not mean the player's history was lost.

## Synchronization

CRCON sends changes automatically and checks periodically. Expiration depends on
the sync service running and reaching the gameserver. A saved active record does
not prove the server has already received it. Preview checks the server directly;
roster reads may be cached for up to five minutes.

Connection errors stay visible on Gameserver Status. Check the RCON credentials
and server connection, then retry. Sync details and the policy for server-only
VIPs are under the page’s expandable controls. Keep server-only VIPs while
importing existing memberships; removal can revoke unrelated native VIPs.

## Full documentation

[Read the practical VIP guide](https://github.com/MarechJ/hll_rcon_tool/blob/HEAD/docs/vip-guide.md)
for setup, terminology, seeding rewards, partner lists, detailed examples, and
troubleshooting.
