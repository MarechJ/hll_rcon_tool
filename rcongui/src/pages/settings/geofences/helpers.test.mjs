import { test } from "node:test";
import assert from "node:assert/strict";
import {
  changes,
  clone,
  keyOf,
  mergeConfig,
  newProtection,
  responseLabel,
  shareConfig,
} from "./helpers.mjs";
const layer = { map_id: "carentan", game_mode: "warfare" };
const config = () => ({
  enabled: true,
  dry_run: false,
  poll_seconds: 1,
  max_sample_age_seconds: 3,
  manual: [newProtection("hll", layer)],
});

test("response defaults are portable and punitive labels reflect zero grace and kicks", () => {
  const original = config();
  const response = original.manual[0].response;
  assert.equal(response.warning_count, 1);
  assert.equal(response.reset_after_seconds, 120);
  assert.equal(response.punishments_before_kick, null);
  Object.assign(response, {
    action: "punish",
    warning_count: 3,
    punishments_before_kick: 2,
  });
  assert.equal(responseLabel(response), "Warn → kill → kick");
  assert.deepEqual(shareConfig(original).manual[0].response, response);
  const receiving = clone(original);
  receiving.manual[0].response = newProtection("hll", layer).response;
  assert.deepEqual(
    mergeConfig(receiving, shareConfig(original), {
      [keyOf(original.manual[0])]: "replace",
    }).manual[0].response,
    response
  );
  assert.equal(responseLabel({ ...response, grace_seconds: 0 }), "Kill → kick");
  assert.equal(responseLabel({ ...response, action: "warn" }), "Warn");
});

test("portable sharing keeps geometry and IDs, removes local and runtime bindings", () => {
  const original = config(),
    p = original.manual[0];
  p.round_id = "this-round";
  p.exemptions = {
    player_ids: ["local"],
    flags: ["local-flag"],
    roles: ["rifleman"],
    through_level: 5,
  };
  const shared = shareConfig(original, [keyOf(p)]);
  assert.equal(shared.enabled, false);
  assert.equal(shared.dry_run, true);
  assert.equal(shared.manual[0].round_id, null);
  assert.deepEqual(shared.manual[0].exemptions, {
    player_ids: [],
    flags: [],
    roles: ["rifleman"],
    through_level: 5,
  });
  assert.deepEqual(shared.manual[0].boundary, p.boundary);
  assert.deepEqual(shared.manual[0].key, p.key);
  assert.deepEqual(
    shareConfig(original, null, true).manual[0].exemptions,
    p.exemptions
  );
  assert.equal(original.enabled, true);
});
test("merge preserves receiving controls; collisions require replace/copy/skip", () => {
  const current = config(),
    incoming = clone(current),
    key = keyOf(current.manual[0]);
  incoming.enabled = false;
  incoming.manual[0].label = "Incoming";
  assert.deepEqual(mergeConfig(current, incoming), current);
  const replaced = mergeConfig(current, incoming, { [key]: "replace" });
  assert.equal(replaced.enabled, true);
  assert.equal(replaced.manual[0].label, "Incoming");
  const copied = mergeConfig(current, incoming, { [key]: "copy" });
  assert.equal(copied.manual.length, 2);
  assert.notEqual(keyOf(copied.manual[1]), key);
  assert.deepEqual(copied.manual[1].boundary, incoming.manual[0].boundary);
  assert.deepEqual(mergeConfig(current, incoming, { [key]: "skip" }), current);
  assert.deepEqual(mergeConfig(current, incoming, {}, true), incoming);
});
test("selected sharing excludes other protections and summary detects removal", () => {
  const current = config();
  current.manual.push(newProtection("hll", layer, "last"));
  const shared = shareConfig(current, [keyOf(current.manual[1])]);
  assert.equal(shared.manual.length, 1);
  assert.equal(shared.manual[0].label, "Enemy last sector");
  assert.deepEqual(changes(current, shared).removed, [
    keyOf(current.manual[0]),
  ]);
});

test("runtime display excludes expired overrides and flags unconfirmed changes", async () => {
  const { protectionRows } = await import("./helpers.mjs");
  const saved = config(),
    p = saved.manual[0],
    key = keyOf(p);
  const expired = {
    target: p.key,
    round_id: "old-round",
    mode: "force_off",
    revision: "old",
  };
  const status = {
    runner: {
      round_id: "new-round",
      decisions: [
        { key, requested: p, effective: p, state: "active", override: null },
      ],
    },
    registry: { requests: [], overrides: [expired] },
  };
  let rows = protectionRows(saved, status);
  assert.equal(rows[0].state, "active");
  assert.equal(rows[0].override, null);
  const changed = clone(saved);
  changed.manual[0].response.action = "warn";
  rows = protectionRows(changed, status);
  assert.equal(rows[0].state, "awaiting_status");
  assert.equal(rows[0].effective, null);
  status.registry.overrides = [
    { ...expired, round_id: "new-round", revision: "new" },
  ];
  rows = protectionRows(saved, status);
  assert.equal(rows[0].state, "awaiting_status");
  assert.equal(
    protectionRows({ ...saved, enabled: false }, status)[0].state,
    "disabled"
  );
});

test("unfinished drawing stays in the draft and is excluded from strict previews", async () => {
  const { boundaryForPreview, hasGeometry, newZone, unfinishedGeometry } =
    await import("./helpers.mjs");
  const draft = config(),
    original = clone(draft);
  assert.equal(hasGeometry(draft.manual[0].boundary.zones[0]), false);
  assert.equal(boundaryForPreview(draft.manual[0].boundary), null);
  assert.equal(unfinishedGeometry(draft).length, 1);
  draft.manual[0].boundary.zones.push({
    ...newZone(draft.manual[0].boundary.zones),
    cells: ["E5"],
  });
  const preview = boundaryForPreview(draft.manual[0].boundary);
  assert.equal(preview.zones.length, 1);
  assert.equal(draft.manual[0].boundary.zones.length, 2);
  assert.deepEqual(
    draft.manual[0].boundary.zones[0],
    original.manual[0].boundary.zones[0]
  );
  assert.equal(newZone([{ id: "zone-2" }]).id, "zone-3");
});
