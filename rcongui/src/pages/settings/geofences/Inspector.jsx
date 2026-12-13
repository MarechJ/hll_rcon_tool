import {
  Fragment,
  createContext,
  useContext,
  useEffect,
  useId,
  useState,
} from "react";
import {
  Accordion,
  AccordionDetails,
  AccordionSummary,
  Alert,
  Box,
  Button,
  Checkbox,
  Chip,
  Divider,
  FormControlLabel,
  IconButton,
  MenuItem,
  Stack,
  TextField,
  Tooltip,
  Typography,
} from "@mui/material";
import ExpandMore from "@mui/icons-material/ExpandMore";
import Add from "@mui/icons-material/Add";
import DeleteOutline from "@mui/icons-material/DeleteOutline";
import { clone, newZone, responseLabel } from "./helpers.mjs";
import FactionLabel from "./FactionLabel";

export const PendingFieldsContext = createContext(() => {});

export function TextInput({ value, onCommit, ...props }) {
  const fieldId = useId();
  const markPending = useContext(PendingFieldsContext);
  const [text, setText] = useState(String(value ?? ""));
  useEffect(() => {
    setText(String(value ?? ""));
  }, [value]);
  useEffect(() => () => markPending(fieldId, false), [fieldId, markPending]);
  return (
    <TextField
      size="small"
      fullWidth
      {...props}
      value={text}
      onChange={(e) => {
        setText(e.target.value);
        markPending(fieldId, e.target.value !== String(value ?? ""));
      }}
      onBlur={() => {
        onCommit(text);
        markPending(fieldId, false);
      }}
      onKeyDown={(e) => {
        if (e.key === "Enter" && !props.multiline) {
          e.target.blur();
        }
      }}
    />
  );
}
const words = (text) => [...new Set(text.split(/[\s,]+/).filter(Boolean))];
export function Section({ title, children }) {
  return (
    <Accordion
      disableGutters
      elevation={0}
      sx={{
        background: "transparent",
        "&:before": { display: "none" },
        borderTop: 1,
        borderColor: "divider",
      }}
    >
      <AccordionSummary
        expandIcon={<ExpandMore fontSize="small" />}
        sx={{
          minHeight: 36,
          px: 0,
          "& .MuiAccordionSummary-content": { my: 0.5 },
        }}
      >
        <Typography variant="body2" fontWeight={600}>
          {title}
        </Typography>
      </AccordionSummary>
      <AccordionDetails sx={{ p: 0, pb: 1.5 }}>
        <Stack spacing={1.5}>{children}</Stack>
      </AccordionDetails>
    </Accordion>
  );
}

export default function Inspector({
  protection: p,
  layer,
  layers = [],
  roles = {},
  zoneIndex,
  onSelectZone,
  onChange,
  readOnly,
  preview,
  previewTeam = "allies",
}) {
  if (!p)
    return (
      <Typography color="text.secondary" variant="body2">
        Select a protection to inspect its boundary and response.
      </Typography>
    );
  const change = (path, value) => {
    const next = clone(p);
    let target = next;
    path.slice(0, -1).forEach((k) => {
      target = target[k];
    });
    target[path.at(-1)] = value;
    onChange(next);
  };
  const zone = p.boundary.zones[zoneIndex];
  const updateZone = (field, value) =>
    change(["boundary", "zones", zoneIndex, field], value);
  const responseNames = {
    observe: "Observe",
    warn: "Warn",
    punish: "Warn → kill",
  };
  if (readOnly)
    return (
      <Stack spacing={1.5}>
        <Typography fontWeight={600}>{p.label}</Typography>
        <Typography variant="body2" color="text.secondary">
          {p.reason || "No additional reason provided."}
        </Typography>
        <Divider />
        {[
          ["Owner", p.key.source],
          ["Response", responseLabel(p.response)],
          ["Max warnings", p.response.warning_count ?? 1],
          [
            "Kick after",
            p.response.punishments_before_kick
              ? `${p.response.punishments_before_kick} successful kills`
              : "Disabled",
          ],
          [
            "Reset after",
            `${p.response.reset_after_seconds ?? 120}s continuously clear`,
          ],
          [
            "Grace / cooldown",
            `${p.response.grace_seconds}s / ${p.response.cooldown_seconds}s`,
          ],
          ["Tolerance", `${p.response.tolerance_cm / 100} m`],
          ["Teams", p.teams.map((t) => layer?.team_names?.[t] || t).join(", ")],
          ["Scope", p.boundary.map_id || "Any compatible map"],
          ["Mode", p.boundary.game_modes.join(", ") || "Any"],
          ["Zones", p.boundary.zones.length],
          ["Round", p.round_id || "Unrestricted"],
        ].map(([name, value]) => (
          <Stack
            key={name}
            direction="row"
            justifyContent="space-between"
            gap={1}
          >
            <Typography variant="body2" color="text.secondary">
              {name}
            </Typography>
            <Typography
              variant="body2"
              sx={{ overflowWrap: "anywhere", textAlign: "right" }}
            >
              {value}
            </Typography>
          </Stack>
        ))}
        {preview &&
          Object.entries(preview).map(([team, result]) => (
            <Alert
              key={team}
              severity={result.boundary ? "success" : "warning"}
              sx={{ py: 0 }}
            >
              {layer?.team_names?.[team] || team}:{" "}
              {result.boundary ? "Geometry available" : result.reason}
            </Alert>
          ))}
        <Section title="Exemptions & identifiers">
          <Typography
            variant="caption"
            sx={{ whiteSpace: "pre-wrap", overflowWrap: "anywhere" }}
          >
            {JSON.stringify({ key: p.key, exemptions: p.exemptions }, null, 2)}
          </Typography>
        </Section>
      </Stack>
    );
  return (
    <Stack spacing={1.5} sx={{ "& .MuiInputBase-root": { fontSize: 13 } }}>
      <TextInput
        label="Protection name"
        value={p.label}
        onCommit={(v) => change(["label"], v)}
      />
      <TextInput
        label="Player explanation"
        placeholder="Why is this area restricted?"
        value={p.reason}
        onCommit={(v) => change(["reason"], v)}
        multiline
        minRows={2}
      />
      <TextField
        select
        size="small"
        label="Response"
        value={p.response.action}
        onChange={(e) => change(["response", "action"], e.target.value)}
      >
        {Object.entries(responseNames).map(([id, label]) => (
          <MenuItem key={id} value={id}>
            {label}
          </MenuItem>
        ))}
      </TextField>
      {p.response.action !== "observe" && (
        <Stack direction="row" gap={1}>
          {p.response.action === "punish" && (
            <TextInput
              type="number"
              label="Grace (s)"
              value={p.response.grace_seconds}
              inputProps={{ min: 0, max: 600 }}
              helperText="0 skips warnings and punishes detected entry."
              onCommit={(v) => change(["response", "grace_seconds"], Number(v))}
            />
          )}
          <TextInput
            type="number"
            label={
              p.response.action === "warn"
                ? "Warning interval (s)"
                : "Cooldown (s)"
            }
            value={p.response.cooldown_seconds}
            inputProps={{ min: 1, max: 3600 }}
            onCommit={(v) =>
              change(["response", "cooldown_seconds"], Number(v))
            }
          />
        </Stack>
      )}
      {p.response.action !== "observe" && (
        <Section title="Repeat offences">
          <Typography variant="caption" color="text.secondary">
            Brief exits and respawns do not restore grace. Only sustained
            eligible play in a permitted area resets the episode.
          </Typography>
          <Stack direction="row" gap={1}>
            <TextInput
              label="Max warnings"
              type="number"
              value={p.response.warning_count ?? 1}
              inputProps={{ min: 1, max: 10 }}
              onCommit={(v) => change(["response", "warning_count"], Number(v))}
              helperText="Extra warnings share the same grace budget."
            />
            <TextInput
              label="Reset after (s)"
              type="number"
              value={p.response.reset_after_seconds ?? 120}
              inputProps={{ min: 5, max: 3600 }}
              onCommit={(v) =>
                change(["response", "reset_after_seconds"], Number(v))
              }
            />
          </Stack>
          {p.response.action === "punish" && (
            <TextInput
              label="Kick after successful kills"
              type="number"
              value={p.response.punishments_before_kick ?? ""}
              inputProps={{ min: 1, max: 100 }}
              onCommit={(v) =>
                change(
                  ["response", "punishments_before_kick"],
                  v === "" ? null : Number(v)
                )
              }
              helperText="Blank disables kicks. After this many kills, another violation is kicked without new grace."
            />
          )}
        </Section>
      )}
      <Box>
        <Typography variant="caption" color="text.secondary">
          Applies to players
        </Typography>
        <Stack direction="row" gap={0.5} flexWrap="wrap">
          {["allies", "axis"].map((team) => (
            <FormControlLabel
              key={team}
              sx={{ m: 0 }}
              control={
                <Checkbox
                  size="small"
                  checked={p.teams.includes(team)}
                  onChange={(_, checked) =>
                    change(
                      ["teams"],
                      checked
                        ? [...p.teams, team]
                        : p.teams.filter((t) => t !== team)
                    )
                  }
                />
              }
              label={<FactionLabel layer={layer} team={team} />}
            />
          ))}
        </Stack>
      </Box>
      <Divider />
      <Stack direction="row" alignItems="center" justifyContent="space-between">
        <Typography variant="body2" fontWeight={600}>
          Boundary zones
        </Typography>
        <Tooltip title="Add zone">
          <IconButton
            aria-label="Add zone"
            size="small"
            onClick={() => {
              const zones = [...p.boundary.zones, newZone(p.boundary.zones)];
              change(["boundary", "zones"], zones);
              onSelectZone(zones.length - 1);
            }}
          >
            <Add fontSize="small" />
          </IconButton>
        </Tooltip>
      </Stack>
      <Stack direction="row" gap={0.5} flexWrap="wrap">
        {p.boundary.zones.map((z, i) => (
          <Chip
            key={z.id}
            label={z.id.length > 24 ? `Zone ${i + 1}` : z.id}
            aria-label={`Select zone ${z.id}`}
            size="small"
            variant={i === zoneIndex ? "filled" : "outlined"}
            color={z.mode === "deny" ? "error" : "success"}
            onClick={() => onSelectZone(i)}
          />
        ))}
      </Stack>
      {zone && (
        <Fragment key={zone.id}>
          <Stack direction="row" gap={1} alignItems="center">
            <TextInput
              label="Zone ID"
              value={zone.id}
              onCommit={(v) => updateZone("id", v)}
            />
            <TextField
              size="small"
              select
              label="Rule"
              value={zone.mode}
              sx={{ minWidth: 92 }}
              onChange={(e) => updateZone("mode", e.target.value)}
            >
              <MenuItem value="deny">Deny</MenuItem>
              <MenuItem value="allow">Allow</MenuItem>
            </TextField>
            <Tooltip title="Delete zone">
              <span>
                <IconButton
                  aria-label="Delete zone"
                  size="small"
                  disabled={p.boundary.zones.length === 1}
                  onClick={() => {
                    change(
                      ["boundary", "zones"],
                      p.boundary.zones.filter((_, i) => i !== zoneIndex)
                    );
                    onSelectZone(0);
                  }}
                >
                  <DeleteOutline fontSize="small" />
                </IconButton>
              </span>
            </Tooltip>
          </Stack>
          <Typography variant="caption" color="text.secondary">
            Deny zones take precedence. If allow zones exist, players must
            remain inside at least one.
          </Typography>
          <TextInput
            label="Grid cells / numpads"
            placeholder="E5, E6.7"
            value={zone.cells.join(", ")}
            onCommit={(v) => updateZone("cells", words(v.toUpperCase()))}
            helperText="Numpad 7 is the top-left ninth. Draw rectangles or paint cells on the map."
          />
          <Box>
            <Typography variant="caption" color="text.secondary">
              Relative sectors · 1 is home, {layer?.sectors.length || "last"} is
              the enemy's home. Preview:{" "}
              {layer?.team_names?.[previewTeam] || previewTeam}.
            </Typography>
            <Stack direction="row" gap={0.25} flexWrap="wrap">
              {Array.from(
                { length: layer?.sectors.length || 0 },
                (_, i) => i + 1
              ).map((n) => (
                <FormControlLabel
                  sx={{ m: 0 }}
                  key={n}
                  control={
                    <Checkbox
                      size="small"
                      checked={zone.sectors.includes(n)}
                      onChange={(_, checked) =>
                        updateZone(
                          "sectors",
                          checked
                            ? [...zone.sectors, n]
                            : zone.sectors.filter((v) => v !== n)
                        )
                      }
                    />
                  }
                  label={<Typography variant="body2">{n}</Typography>}
                />
              ))}
            </Stack>
          </Box>
          <Section
            title={`Coordinates · ${zone.rectangles.length} rectangle${
              zone.rectangles.length === 1 ? "" : "s"
            }`}
          >
            <Typography variant="caption" color="text.secondary">
              World coordinates in centimetres. Grid and image dimensions come
              from the map catalog.
            </Typography>
            {zone.rectangles.map((rect, i) => (
              <Box
                key={i}
                sx={{ borderBottom: 1, borderColor: "divider", pb: 1 }}
              >
                <Stack
                  direction="row"
                  justifyContent="space-between"
                  alignItems="center"
                >
                  <Typography variant="caption">Rectangle {i + 1}</Typography>
                  <IconButton
                    size="small"
                    aria-label={`Delete rectangle ${i + 1}`}
                    onClick={() =>
                      updateZone(
                        "rectangles",
                        zone.rectangles.filter((_, index) => index !== i)
                      )
                    }
                  >
                    <DeleteOutline fontSize="small" />
                  </IconButton>
                </Stack>
                <Box
                  sx={{
                    display: "grid",
                    gridTemplateColumns: "1fr 1fr",
                    gap: 1,
                  }}
                >
                  {Object.entries(rect).map(([key, value]) => (
                    <TextInput
                      key={key}
                      label={key}
                      type="number"
                      value={value}
                      onCommit={(v) =>
                        updateZone(
                          "rectangles",
                          zone.rectangles.map((r, index) =>
                            index === i ? { ...r, [key]: Number(v) } : r
                          )
                        )
                      }
                    />
                  ))}
                </Box>
              </Box>
            ))}
            <Button
              size="small"
              startIcon={<Add />}
              onClick={() => {
                const g = layer?.grid;
                const x = g?.origin_x || 0,
                  y = g?.origin_y || 0;
                updateZone("rectangles", [
                  ...zone.rectangles,
                  {
                    x_min: x,
                    y_min: y,
                    x_max: x + (g?.cell_width_cm || 1000),
                    y_max: y + (g?.cell_height_cm || 1000),
                  },
                ]);
              }}
            >
              Add rectangle
            </Button>
          </Section>
        </Fragment>
      )}
      <Section title="Scope & compatibility">
        <TextField
          select
          size="small"
          label="Map restriction"
          value={p.boundary.map_id || ""}
          onChange={(e) =>
            change(["boundary", "map_id"], e.target.value || null)
          }
        >
          <MenuItem value="">Any compatible map</MenuItem>
          {!layers.some((l) => l.map_id === p.boundary.map_id) &&
            p.boundary.map_id && (
              <MenuItem value={p.boundary.map_id}>
                {p.boundary.map_id} (metadata missing)
              </MenuItem>
            )}
          {[...new Set(layers.map((l) => l.map_id))].map((id) => (
            <MenuItem key={id} value={id}>
              {id}
            </MenuItem>
          ))}
        </TextField>
        <TextInput
          label="Game modes"
          value={p.boundary.game_modes.join(", ")}
          onCommit={(v) => change(["boundary", "game_modes"], words(v))}
          helperText="Empty allows any mode. Catalog IDs, e.g. warfare."
        />
        <TextInput
          label="Layer IDs"
          value={p.boundary.layer_ids.join(", ")}
          onCommit={(v) => change(["boundary", "layer_ids"], words(v))}
          helperText="Empty allows any compatible layer."
        />
        <TextInput
          label="Round binding"
          value={p.round_id || ""}
          onCommit={(v) => change(["round_id"], v || null)}
          helperText="Usually empty. Bound protections apply only in that exact round."
        />
      </Section>
      <Section title="Exemptions">
        <TextField
          label="Roles"
          select
          size="small"
          SelectProps={{ multiple: true }}
          value={p.exemptions.roles}
          onChange={(e) => change(["exemptions", "roles"], e.target.value)}
        >
          {Object.entries(roles).map(([id, label]) => (
            <MenuItem key={id} value={id}>
              {label}
            </MenuItem>
          ))}
        </TextField>
        <TextInput
          label="Through level"
          type="number"
          value={p.exemptions.through_level ?? ""}
          onCommit={(v) =>
            change(["exemptions", "through_level"], v === "" ? null : Number(v))
          }
          helperText="Blank means no level exemption."
        />
        <TextInput
          label="Player IDs"
          value={p.exemptions.player_ids.join(", ")}
          onCommit={(v) => change(["exemptions", "player_ids"], words(v))}
        />
        <TextInput
          label="Player flags"
          value={p.exemptions.flags.join(", ")}
          onCommit={(v) => change(["exemptions", "flags"], words(v))}
          helperText="Flags and player IDs may differ on another server."
        />
      </Section>
      <Section title="Advanced response & IDs">
        <TextInput
          label="Boundary tolerance (cm)"
          type="number"
          value={p.response.tolerance_cm}
          onCommit={(v) => change(["response", "tolerance_cm"], Number(v))}
          helperText="Preview shows the exact boundary; enforcement applies this tolerance."
        />
        <FormControlLabel
          control={
            <Checkbox
              size="small"
              checked={p.response.dry_run}
              onChange={(_, v) => change(["response", "dry_run"], v)}
            />
          }
          label={
            <Typography variant="body2">Simulate this protection</Typography>
          }
        />
        <TextInput
          label="Protection ID"
          value={p.key.protection_id}
          onCommit={(v) => change(["key", "protection_id"], v)}
        />
        <TextInput
          label="Boundary ID"
          value={p.boundary.id}
          onCommit={(v) => change(["boundary", "id"], v)}
        />
      </Section>
    </Stack>
  );
}
