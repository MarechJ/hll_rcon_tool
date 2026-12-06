import { useMemo, useState } from "react";
import {
  Alert,
  Box,
  Button,
  Checkbox,
  Dialog,
  DialogActions,
  DialogContent,
  DialogTitle,
  FormControlLabel,
  MenuItem,
  Stack,
  Step,
  StepLabel,
  Stepper,
  TextField,
  Typography,
} from "@mui/material";
import UploadFileOutlined from "@mui/icons-material/UploadFileOutlined";
import Download from "@mui/icons-material/Download";
import { geoApi } from "./api";
import {
  changes,
  downloadJson,
  keyOf,
  mergeConfig,
  pretty,
  shareConfig,
} from "./helpers.mjs";

export function ChangeSummary({ before, after }) {
  const diff = changes(before, after);
  return (
    <Stack spacing={0.75}>
      <Typography variant="body2">
        {diff.added.length} added · {diff.changed.length} changed ·{" "}
        {diff.removed.length} removed
      </Typography>
      {!!diff.controls.length && (
        <Alert severity="warning" sx={{ py: 0 }}>
          Global settings change:{" "}
          {diff.controls
            .map((k) => `${k}: ${String(before[k])} → ${String(after[k])}`)
            .join("; ")}
        </Alert>
      )}
      {after.enabled && !after.dry_run && (
        <Alert severity="warning">
          Live enforcement will be enabled. Punitive protections can kill
          players and kick repeat offenders when configured. Zero grace skips
          warnings.
        </Alert>
      )}
      {[
        ...diff.added.map((k) => ["Add", k]),
        ...diff.changed.map((k) => ["Update", k]),
        ...diff.removed.map((k) => ["Remove", k]),
      ].map(([action, key]) => (
        <Typography
          key={key}
          variant="caption"
          sx={{ overflowWrap: "anywhere" }}
        >
          {action}:{" "}
          {after.manual.find((p) => keyOf(p) === key)?.label ||
            before.manual.find((p) => keyOf(p) === key)?.label}{" "}
          · {key}
        </Typography>
      ))}
    </Stack>
  );
}

export function ImportDialog({ open, onClose, draft, onStage }) {
  const [text, setText] = useState("");
  const [checked, setChecked] = useState(null);
  const [mode, setMode] = useState("merge");
  const [choices, setChoices] = useState({});
  const [error, setError] = useState("");
  const [busy, setBusy] = useState(false);
  const collisions =
    checked?.config.manual.filter((p) =>
      draft.manual.some((item) => keyOf(item) === keyOf(p))
    ) || [];
  const proposed = useMemo(
    () =>
      checked
        ? mergeConfig(draft, checked.config, choices, mode === "replace")
        : draft,
    [checked, draft, choices, mode]
  );
  const validate = async () => {
    setBusy(true);
    setError("");
    try {
      const result = await geoApi("validate_geofence_document", {
        document: text,
      });
      setChecked(result);
      setChoices({});
    } catch (e) {
      setError(
        e.details?.length
          ? e.details.map((d) => `${d.path}: ${d.message}`).join("\n")
          : e.message
      );
    } finally {
      setBusy(false);
    }
  };
  const file = async (event) => {
    const input = event.target;
    const item = input.files?.[0];
    input.value = "";
    if (item) {
      if (item.size > 2 * 1024 * 1024) {
        setError("Maximum file size is 2 MiB.");
        return;
      }
      setText(await item.text());
      setChecked(null);
    }
  };
  return (
    <Dialog open={open} onClose={onClose} maxWidth="md" fullWidth>
      <DialogTitle>Import configuration</DialogTitle>
      <DialogContent>
        <Stepper activeStep={checked ? 1 : 0} sx={{ mb: 2 }}>
          <Step>
            <StepLabel>Validate JSON</StepLabel>
          </Step>
          <Step>
            <StepLabel>Review & stage</StepLabel>
          </Step>
        </Stepper>
        <Stack spacing={1.5}>
          {!checked ? (
            <>
              <Button
                component="label"
                size="small"
                startIcon={<UploadFileOutlined />}
                sx={{ alignSelf: "flex-start" }}
              >
                Choose JSON file
                <input
                  hidden
                  type="file"
                  accept=".json,application/json"
                  onChange={file}
                />
              </Button>
              <TextField
                label="Paste configuration JSON"
                multiline
                minRows={12}
                maxRows={20}
                fullWidth
                value={text}
                onChange={(e) => setText(e.target.value)}
                inputProps={{
                  style: { fontFamily: "monospace", fontSize: 13 },
                  "aria-label": "Import JSON",
                }}
              />
            </>
          ) : (
            <>
              <TextField
                label="Import operation"
                select
                size="small"
                value={mode}
                onChange={(e) => setMode(e.target.value)}
              >
                <MenuItem value="merge">
                  Import protections — keep this server's global settings
                </MenuItem>
                <MenuItem value="replace">Replace full configuration</MenuItem>
              </TextField>
              {checked.warnings.map((warning, i) => (
                <Alert key={i} severity="warning" sx={{ py: 0 }}>
                  {warning}
                </Alert>
              ))}
              {mode === "merge" &&
                collisions.map((p) => (
                  <Stack
                    key={keyOf(p)}
                    direction="row"
                    gap={1}
                    alignItems="center"
                  >
                    <Typography variant="body2" sx={{ flex: 1 }}>
                      {p.label} · ID already exists
                    </Typography>
                    <TextField
                      size="small"
                      select
                      value={choices[keyOf(p)] || ""}
                      sx={{ minWidth: 150 }}
                      label="Collision"
                      onChange={(e) =>
                        setChoices({ ...choices, [keyOf(p)]: e.target.value })
                      }
                    >
                      <MenuItem value="" disabled>
                        Choose action
                      </MenuItem>
                      <MenuItem value="replace">Replace existing</MenuItem>
                      <MenuItem value="copy">Copy as new</MenuItem>
                      <MenuItem value="skip">Skip</MenuItem>
                    </TextField>
                  </Stack>
                ))}
              <ChangeSummary before={draft} after={proposed} />
              <Alert severity="info" sx={{ py: 0 }}>
                Staging updates your local draft. Only Apply changes saves to
                the server.
              </Alert>
            </>
          )}
          {error && (
            <Alert severity="error" sx={{ whiteSpace: "pre-wrap" }}>
              {error}
            </Alert>
          )}
        </Stack>
      </DialogContent>
      <DialogActions>
        <Button size="small" onClick={onClose}>
          Cancel
        </Button>
        {checked ? (
          <>
            <Button size="small" onClick={() => setChecked(null)}>
              Back
            </Button>
            <Button
              size="small"
              variant="contained"
              disabled={
                mode === "merge" && collisions.some((p) => !choices[keyOf(p)])
              }
              onClick={() => {
                onStage(proposed);
                onClose();
              }}
            >
              Stage import
            </Button>
          </>
        ) : (
          <Button
            size="small"
            variant="contained"
            onClick={validate}
            disabled={!text || busy}
          >
            {busy ? "Validating…" : "Validate JSON"}
          </Button>
        )}
      </DialogActions>
    </Dialog>
  );
}

export function ExportDialog({ open, onClose, draft, saved, selected }) {
  const [kind, setKind] = useState("all");
  const [includeLocal, setIncludeLocal] = useState(false);
  const result =
    kind === "backup"
      ? saved
      : shareConfig(
          draft,
          kind === "selected" ? [selected] : null,
          includeLocal
        );
  return (
    <Dialog open={open} onClose={onClose} maxWidth="sm" fullWidth>
      <DialogTitle>Export configuration</DialogTitle>
      <DialogContent>
        <Stack spacing={1.5}>
          <TextField
            label="Export"
            select
            size="small"
            value={kind}
            onChange={(e) => setKind(e.target.value)}
          >
            <MenuItem value="all">Share all draft protections</MenuItem>
            <MenuItem value="selected" disabled={!selected}>
              Share selected draft protection
            </MenuItem>
            <MenuItem value="backup">Backup saved configuration</MenuItem>
          </TextField>
          {kind === "backup" ? (
            <Alert severity="warning">
              Exact saved settings, including enabled/dry-run controls and
              server-specific exemptions. Review before restoring elsewhere.
            </Alert>
          ) : (
            <>
              <Alert severity="info">
                Share exports are disabled, use dry-run, and remove round
                bindings. Runtime requests, overrides and activity are never
                included.
              </Alert>
              <FormControlLabel
                control={
                  <Checkbox
                    size="small"
                    checked={includeLocal}
                    onChange={(_, v) => setIncludeLocal(v)}
                  />
                }
                label={
                  <Typography variant="body2">
                    Include server-specific player-ID and flag exemptions
                  </Typography>
                }
              />
              {!includeLocal && (
                <Typography variant="caption" color="text.secondary">
                  Player IDs and flag exemptions are cleared. Roles and level
                  exemptions are preserved.
                </Typography>
              )}
            </>
          )}
          <Box
            component="pre"
            sx={{
              fontSize: 12,
              overflow: "auto",
              maxHeight: 260,
              m: 0,
              p: 1,
              bgcolor: "action.hover",
              borderRadius: 1,
            }}
          >
            {pretty(result)}
          </Box>
        </Stack>
      </DialogContent>
      <DialogActions>
        <Button size="small" onClick={onClose}>
          Cancel
        </Button>
        <Button
          size="small"
          variant="contained"
          startIcon={<Download />}
          onClick={() =>
            downloadJson(
              result,
              kind === "backup"
                ? "geofences-backup.json"
                : "geofences-share.json"
            )
          }
        >
          Download JSON
        </Button>
      </DialogActions>
    </Dialog>
  );
}
