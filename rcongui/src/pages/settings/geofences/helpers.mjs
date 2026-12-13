export const clone = (value) => JSON.parse(JSON.stringify(value));
export const pretty = (value) => JSON.stringify(value, null, 2);
export const keyOf = (p) => `${p.key.source}/${p.key.protection_id}`;
export const uid = () =>
  globalThis.crypto.randomUUID?.() ||
  Array.from(globalThis.crypto.getRandomValues(new Uint8Array(16)), (byte) =>
    byte.toString(16).padStart(2, "0")
  ).join("");

export function newProtection(game, layer, preset = "custom") {
  const id = uid();
  const relative = preset !== "custom";
  return {
    key: { source: "manual", protection_id: id },
    label:
      preset === "last"
        ? "Enemy last sector"
        : preset === "mid"
        ? "Beyond midcap"
        : "Restricted area",
    reason: "",
    boundary: {
      id,
      game,
      map_id: relative ? null : layer?.map_id || null,
      game_modes: [layer?.game_mode || "warfare"],
      layer_ids: [],
      zones: [
        {
          id: "restricted-area",
          mode: "deny",
          rectangles: [],
          cells: [],
          sectors: preset === "last" ? [5] : preset === "mid" ? [4, 5] : [],
        },
      ],
    },
    response: {
      action: "observe",
      grace_seconds: 15,
      warning_count: 1,
      punishments_before_kick: null,
      reset_after_seconds: 120,
      cooldown_seconds: 30,
      tolerance_cm: 200,
      dry_run: false,
    },
    teams: ["allies", "axis"],
    exemptions: { player_ids: [], roles: [], flags: [], through_level: null },
    round_id: null,
  };
}

export function shareConfig(config, ids, includeLocal = false) {
  const result = clone(config);
  result.enabled = false;
  result.dry_run = true;
  result.manual = result.manual
    .filter((p) => !ids || ids.includes(keyOf(p)))
    .map((p) => ({
      ...p,
      round_id: null,
      exemptions: {
        ...p.exemptions,
        player_ids: includeLocal ? p.exemptions.player_ids : [],
        flags: includeLocal ? p.exemptions.flags : [],
      },
    }));
  return result;
}

export function mergeConfig(current, incoming, choices = {}, replace = false) {
  if (replace) return clone(incoming);
  const result = clone(current);
  for (const original of incoming.manual) {
    let p = clone(original);
    const index = result.manual.findIndex((item) => keyOf(item) === keyOf(p));
    if (index < 0) result.manual.push(p);
    else if (choices[keyOf(p)] === "copy") {
      p.key.protection_id = uid();
      p.label += " (copy)";
      result.manual.push(p);
    } else if (choices[keyOf(p)] === "replace") result.manual[index] = p;
    // An unresolved collision never silently overwrites a protection.
  }
  return result;
}

export function changes(before, after) {
  const old = new Map(before.manual.map((p) => [keyOf(p), p]));
  const next = new Map(after.manual.map((p) => [keyOf(p), p]));
  return {
    added: [...next.keys()].filter((k) => !old.has(k)),
    removed: [...old.keys()].filter((k) => !next.has(k)),
    changed: [...next.keys()].filter(
      (k) => old.has(k) && pretty(next.get(k)) !== pretty(old.get(k))
    ),
    controls: [
      "enabled",
      "dry_run",
      "poll_seconds",
      "max_sample_age_seconds",
    ].filter((k) => before[k] !== after[k]),
  };
}

export function columnName(index) {
  let text = "";
  for (let n = index + 1; n; n = Math.floor((n - 1) / 26))
    text = String.fromCharCode(65 + ((n - 1) % 26)) + text;
  return text;
}

export function downloadJson(value, name = "geofences.json") {
  const url = URL.createObjectURL(
    new Blob([typeof value === "string" ? value : pretty(value)], {
      type: "application/json",
    })
  );
  const a = document.createElement("a");
  a.href = url;
  a.download = name;
  a.click();
  setTimeout(() => URL.revokeObjectURL(url), 1000);
}

// Reconcile current requests with the runner's last observation without presenting
// an expired override or an older configuration as confirmed live enforcement.
export function protectionRows(saved, status, now = Date.now() / 1000) {
  const rows = new Map(
    saved.manual.map((p) => [
      keyOf(p),
      { key: keyOf(p), requested: p, state: "awaiting_status" },
    ])
  );
  const round = status?.runner?.round_id;
  for (const request of status?.registry?.requests || []) {
    const p = request.protection;
    rows.set(keyOf(p), {
      key: keyOf(p),
      requested: p,
      expires_at: request.expires_at,
      state: "awaiting_status",
    });
  }
  for (const decision of status?.runner?.decisions || []) {
    const current = rows.get(decision.key);
    const changed =
      current && pretty(current.requested) !== pretty(decision.requested);
    const removed =
      !current &&
      decision.key.startsWith("manual/") &&
      decision.override?.mode !== "force_on";
    const row = {
      ...current,
      ...decision,
      requested: current?.requested || decision.requested,
      expires_at: current?.expires_at ?? decision.expires_at,
    };
    if (changed || removed) {
      row.state = "awaiting_status";
      row.effective = null;
    }
    if (row.override?.round_id && round && row.override.round_id !== round) {
      row.override = null;
      row.state = "awaiting_status";
      row.effective = null;
    }
    rows.set(decision.key, row);
  }
  for (const override of status?.registry?.overrides || []) {
    if (override.round_id && round && override.round_id !== round) continue;
    const key = keyOf({ key: override.target });
    const row = rows.get(key) || {
      key,
      requested: override.replacement,
      state: "awaiting_status",
    };
    if (row.override?.revision !== override.revision) {
      row.state = "awaiting_status";
      row.effective = null;
    }
    rows.set(key, {
      ...row,
      override,
      round_unverified: !!override.round_id && !round,
    });
  }
  return [...rows.values()]
    .filter((r) => r.requested || r.effective || r.override?.replacement)
    .map((row) => {
      if (!saved.enabled) return { ...row, state: "disabled", effective: null };
      if (
        row.expires_at &&
        row.expires_at <= now &&
        row.override?.mode !== "force_on"
      )
        return { ...row, state: "expired", effective: null };
      return row;
    });
}

export function hasGeometry(zone) {
  return !!(
    zone?.rectangles?.length ||
    zone?.cells?.length ||
    zone?.sectors?.length
  );
}

// Empty areas are normal while drawing; only complete shapes are sent to the
// strict geometry resolver. The stored draft is never silently filtered.
export function boundaryForPreview(boundary) {
  if (!boundary) return null;
  const zones = boundary.zones.filter(hasGeometry);
  return zones.length ? { ...boundary, zones } : null;
}

export function unfinishedGeometry(config) {
  return (config?.manual || []).flatMap((p) =>
    p.boundary.zones.length
      ? p.boundary.zones
          .filter((z) => !hasGeometry(z))
          .map((z) => ({ protection: p.label, zone: z.id }))
      : [{ protection: p.label, zone: null }]
  );
}

export function newZone(zones = []) {
  let number = zones.length + 1;
  while (zones.some((z) => z.id === `zone-${number}`)) number++;
  return {
    id: `zone-${number}`,
    mode: "deny",
    rectangles: [],
    cells: [],
    sectors: [],
  };
}

export function responseLabel(response) {
  if (response.action === "punish")
    return `${response.grace_seconds === 0 ? "Kill" : "Warn → kill"}${
      response.punishments_before_kick ? " → kick" : ""
    }`;
  return response.action === "warn" ? "Warn" : "Observe";
}
