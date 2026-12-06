import {
  lazy,
  Suspense,
  useCallback,
  useEffect,
  useMemo,
  useState,
} from "react";
import { useBeforeUnload, useBlocker, useSearchParams } from "react-router-dom";
import { useQuery, useQueryClient } from "@tanstack/react-query";
import {
  Alert,
  Box,
  Button,
  Checkbox,
  Chip,
  CircularProgress,
  Dialog,
  DialogActions,
  DialogContent,
  DialogTitle,
  Drawer,
  FormControlLabel,
  IconButton,
  List,
  ListItemButton,
  ListItemText,
  MenuItem,
  Paper,
  Stack,
  Tab,
  Tabs,
  TextField,
  ToggleButton,
  ToggleButtonGroup,
  Tooltip,
  Typography,
  useMediaQuery,
} from "@mui/material";
import Add from "@mui/icons-material/Add";
import ShieldOutlined from "@mui/icons-material/ShieldOutlined";
import SettingsOutlined from "@mui/icons-material/SettingsOutlined";
import FileUploadOutlined from "@mui/icons-material/FileUploadOutlined";
import FileDownloadOutlined from "@mui/icons-material/FileDownloadOutlined";
import Undo from "@mui/icons-material/Undo";
import Redo from "@mui/icons-material/Redo";
import ContentCopy from "@mui/icons-material/ContentCopy";
import DeleteOutline from "@mui/icons-material/DeleteOutline";
import Check from "@mui/icons-material/Check";
import Tune from "@mui/icons-material/Tune";
import Refresh from "@mui/icons-material/Refresh";
import { useAuth } from "@/hooks/useAuth";
import { geoApi } from "./api";
import {
  boundaryForPreview,
  clone,
  keyOf,
  newProtection,
  responseLabel,
  pretty,
  uid,
  unfinishedGeometry,
} from "./helpers.mjs";
import Inspector, {
  PendingFieldsContext,
  Section,
  TextInput,
} from "./Inspector";
import MapCanvas from "./MapCanvas";
import { ChangeSummary, ExportDialog, ImportDialog } from "./TransferDialogs";
import {
  Activity,
  labelState,
  OverrideDialog,
  ProtectionTable,
  protectionRows,
  StateChip,
} from "./LiveViews";
const JsonEditor = lazy(() => import("./JsonEditor"));
const queryKey = ["geofences", "config"];
const permit = (permissions, name) =>
  permissions?.is_superuser ||
  permissions?.permissions?.some(
    (p) => p.permission === name || p.permission === `api.${name}`
  );
function usePreview(protection, layer) {
  const boundary = boundaryForPreview(protection?.boundary);
  const context =
    protection && layer ? `${keyOf(protection)}:${layer.layer_id}` : null;
  const document = JSON.stringify(boundary);
  const [settled, setSettled] = useState({ context, document });
  useEffect(() => {
    const timer = setTimeout(() => setSettled({ context, document }), 180);
    return () => clearTimeout(timer);
  }, [context, document]);
  // Layer/selection changes are immediate; geometry edits are coalesced. Labels,
  // responses, exemptions and enforcement-team checkboxes cannot invalidate geometry.
  const snapshot =
    settled.context === context && settled.document !== "null"
      ? settled.document
      : document;
  const query = useQuery({
    queryKey: ["geofences", "preview", context, boundary ? snapshot : null],
    enabled: !!boundary && !!context,
    retry: false,
    staleTime: Infinity,
    refetchOnWindowFocus: false,
    placeholderData: (previous, previousQuery) =>
      boundary && previousQuery?.queryKey[2] === context ? previous : undefined,
    queryFn: ({ signal }) =>
      geoApi(
        "preview_geofence_boundary",
        { boundary: JSON.parse(snapshot), layer_id: layer.layer_id },
        { signal }
      ),
  });
  return {
    ...query,
    updating: !!boundary && (snapshot !== document || query.isFetching),
  };
}
function IconAction({ title, children, ...props }) {
  return (
    <Tooltip title={title}>
      <span>
        <IconButton size="small" aria-label={title} {...props}>
          {children}
        </IconButton>
      </span>
    </Tooltip>
  );
}
function ControlsDialog({ saved, onClose, onSaved }) {
  const [enabled, setEnabled] = useState(saved.config.enabled),
    [dryRun, setDryRun] = useState(saved.config.dry_run),
    [error, setError] = useState("");
  const [busy, setBusy] = useState(false);
  return (
    <Dialog open onClose={busy ? undefined : onClose} maxWidth="sm" fullWidth>
      <DialogTitle>Server GeoFence controls</DialogTitle>
      <DialogContent>
        <Stack spacing={1}>
          <FormControlLabel
            control={
              <Checkbox
                size="small"
                checked={enabled}
                onChange={(_, v) => setEnabled(v)}
              />
            }
            label="Enable GeoFence enforcement"
          />
          <FormControlLabel
            control={
              <Checkbox
                size="small"
                checked={dryRun}
                onChange={(_, v) => setDryRun(v)}
              />
            }
            label="Dry-run: simulate warnings and punishments"
          />
          <Alert severity={enabled && !dryRun ? "warning" : "info"}>
            {!enabled
              ? "Global disable stops all protections, including forced-on overrides."
              : dryRun
              ? "Records simulated outcomes without sending warnings or punishments."
              : "Live enforcement can kill players and kick repeat offenders when configured. Zero grace skips warnings."}
          </Alert>
          <Typography variant="body2" color="text.secondary">
            Updates saved server controls immediately. An open draft will need
            to review the new configuration revision.
          </Typography>
          {error && <Alert severity="error">{error}</Alert>}
        </Stack>
      </DialogContent>
      <DialogActions>
        <Button size="small" disabled={busy} onClick={onClose}>
          Cancel
        </Button>
        <Button
          size="small"
          variant="contained"
          disabled={busy}
          onClick={async () => {
            setBusy(true);
            try {
              await geoApi("set_geofence_controls", {
                enabled,
                dry_run: dryRun,
                revision: saved.revision,
              });
              onSaved();
              onClose();
            } catch (e) {
              setError(e.message);
              onSaved();
            } finally {
              setBusy(false);
            }
          }}
        >
          Apply controls
        </Button>
      </DialogActions>
    </Dialog>
  );
}
export function GeoFenceWorkspace({ permissions }) {
  const canView = !!permit(permissions, "can_view_geofences"),
    canEdit = !!permit(permissions, "can_change_geofences"),
    canControl = !!permit(permissions, "can_control_geofences");
  const client = useQueryClient();
  const [params, setParams] = useSearchParams();
  const tab = ["protections", "configure", "activity"].includes(
    params.get("view")
  )
    ? params.get("view")
    : "protections";
  const [mode, setMode] = useState("visual");
  const [base, setBase] = useState(null),
    [draft, setDraft] = useState(null),
    [text, setText] = useState(""),
    [pendingText, setPendingText] = useState(false);
  const [pendingFields, setPendingFields] = useState(new Set());
  const markPending = useCallback(
    (id, pending) =>
      setPendingFields((old) => {
        if (old.has(id) === pending) return old;
        const next = new Set(old);
        pending ? next.add(id) : next.delete(id);
        return next;
      }),
    []
  );
  const [history, setHistory] = useState({ past: [], future: [] });
  const [validation, setValidation] = useState(null),
    [validating, setValidating] = useState(false);
  const [error, setError] = useState(""),
    [notice, setNotice] = useState("");
  const [dialog, setDialog] = useState(null),
    [override, setOverride] = useState(null),
    [inspectorOpen, setInspectorOpen] = useState(false);
  const [zoneIndex, setZoneIndex] = useState(0),
    [team, setTeam] = useState("allies"),
    [layerId, setLayerId] = useState("");
  const [search, setSearch] = useState(""),
    [createName, setCreateName] = useState("Restricted area"),
    [preset, setPreset] = useState("custom");
  const [density, setDensity] = useState(
    () => localStorage.getItem("geofences-density") || "compact"
  );
  const narrow = useMediaQuery((theme) => theme.breakpoints.down("lg"));
  const dirty =
    !!base &&
    (pendingFields.size > 0 ||
      pendingText ||
      pretty(draft) !== pretty(base.config));
  const server = useQuery({
    queryKey,
    enabled: canView,
    queryFn: () => geoApi("get_geofence_config"),
    refetchInterval: 10000,
  });
  const reference = useQuery({
    queryKey: ["geofences", "reference"],
    enabled: canView,
    queryFn: () => geoApi("get_geofence_reference"),
    staleTime: Infinity,
  });
  const status = useQuery({
    queryKey: ["geofences", "status"],
    enabled: canView,
    queryFn: () => geoApi("get_geofence_status"),
    refetchInterval: 3000,
  });
  const conflict =
    !!base && !!server.data && base.revision !== server.data.revision;
  const sync = useCallback((data) => {
    setBase(data);
    setDraft(clone(data.config));
    setText(pretty(data.config));
    setPendingText(false);
    setHistory({ past: [], future: [] });
  }, []);
  useEffect(() => {
    if (
      server.data &&
      (!base || (!dirty && base.revision !== server.data.revision))
    )
      sync(server.data);
  }, [server.data, base, dirty, sync]);
  useBeforeUnload(
    useCallback(
      (event) => {
        if (dirty) {
          event.preventDefault();
          event.returnValue = "";
        }
      },
      [dirty]
    )
  );
  const blocker = useBlocker(
    ({ currentLocation, nextLocation }) =>
      dirty && currentLocation.pathname !== nextLocation.pathname
  );
  const changeParams = (patch) =>
    setParams(
      (previous) => {
        const next = new URLSearchParams(previous);
        Object.entries(patch).forEach(([key, value]) =>
          value ? next.set(key, value) : next.delete(key)
        );
        return next;
      },
      { replace: true }
    );
  const refresh = () => client.invalidateQueries({ queryKey: ["geofences"] });
  const edit = useCallback(
    (next) => {
      if (!canEdit || pretty(next) === pretty(draft)) return;
      setHistory((h) => ({
        past: [...h.past, clone(draft)].slice(-50),
        future: [],
      }));
      setDraft(next);
      setText(pretty(next));
      setPendingText(false);
      setError("");
      setNotice("");
    },
    [canEdit, draft]
  );
  const travel = (direction) => {
    const target =
      direction === "undo" ? history.past.at(-1) : history.future[0];
    if (!target) return;
    setHistory(
      direction === "undo"
        ? {
            past: history.past.slice(0, -1),
            future: [draft, ...history.future],
          }
        : { past: [...history.past, draft], future: history.future.slice(1) }
    );
    setDraft(target);
    setText(pretty(target));
    setPendingText(false);
  };
  useEffect(() => {
    if (!draft) return;
    let cancelled = false;
    if (!pendingText && unfinishedGeometry(draft).length) {
      setValidation({
        valid: false,
        document: text,
        errors: [],
        warnings: [],
        incomplete: true,
      });
      setValidating(false);
      return;
    }
    setValidating(true);
    const timer = setTimeout(async () => {
      try {
        const result = await geoApi("validate_geofence_document", {
          document: text,
        });
        if (!cancelled) setValidation({ ...result, document: text });
      } catch (e) {
        if (!cancelled)
          setValidation({
            valid: false,
            document: text,
            errors: e.details?.length
              ? e.details
              : [{ path: "$", message: e.message }],
            warnings: [],
          });
      } finally {
        if (!cancelled) setValidating(false);
      }
    }, 600);
    return () => {
      cancelled = true;
      clearTimeout(timer);
    };
  }, [text, !!draft, pendingText]);
  const valid =
    validation?.valid && validation.document === text && !validating;
  const stageText = () => {
    if (valid) {
      setHistory((h) => ({
        past: [...h.past, clone(draft)].slice(-50),
        future: [],
      }));
      setDraft(validation.config);
      setPendingText(false);
      setNotice("JSON validated and staged in the draft.");
    }
  };
  const layers = reference.data?.layers || [];
  const liveRows = useMemo(
    () =>
      base
        ? protectionRows(server.data?.config || base.config, status.data)
        : [],
    [base, server.data, status.data]
  );
  const selectedKey = params.get("selected");
  const selected =
    draft?.manual.find((p) => keyOf(p) === selectedKey) || draft?.manual[0];
  const liveRow = liveRows.find((r) => r.key === selectedKey) || liveRows[0];
  const displayed =
    tab === "configure"
      ? selected
      : liveRow?.effective ||
        liveRow?.requested ||
        liveRow?.override?.replacement;
  const preferredLayerId =
    layerId || (tab !== "configure" ? status.data?.runner?.layer_id : null);
  const layer =
    layers.find((l) => l.layer_id === preferredLayerId) ||
    layers.find(
      (l) =>
        (!displayed?.boundary.map_id ||
          l.map_id === displayed.boundary.map_id) &&
        (!displayed?.boundary.game_modes.length ||
          displayed.boundary.game_modes.includes(l.game_mode)) &&
        (!displayed?.boundary.layer_ids.length ||
          displayed.boundary.layer_ids.includes(l.layer_id))
    ) ||
    layers[0];
  const preview = usePreview(displayed, layer);
  const savedP = base?.config.manual.find(
    (p) => selected && keyOf(p) === keyOf(selected)
  );
  const savedPreview = usePreview(
    tab === "configure" &&
      selected &&
      pretty(savedP?.boundary) !== pretty(selected.boundary)
      ? savedP
      : null,
    layer
  );
  const actualZoneIndex = Math.min(
    zoneIndex,
    (displayed?.boundary.zones.length || 1) - 1
  );
  const select = (key) => {
    changeParams({ selected: key });
    setZoneIndex(0);
    setLayerId("");
  };
  const updateSelected = (p) => {
    edit({
      ...draft,
      manual: draft.manual.map((item) => (item === selected ? p : item)),
    });
    if (keyOf(p) !== keyOf(selected)) changeParams({ selected: keyOf(p) });
  };
  const duplicate = () => {
    const p = clone(selected);
    p.key.protection_id = uid();
    p.label += " (copy)";
    edit({ ...draft, manual: [...draft.manual, p] });
    select(keyOf(p));
  };
  const geometry = preview.data?.[team];
  const inspector = (
    <Inspector
      key={displayed ? keyOf(displayed) : "none"}
      protection={displayed}
      layer={layer}
      layers={layers}
      roles={reference.data?.roles}
      zoneIndex={actualZoneIndex}
      onSelectZone={setZoneIndex}
      onChange={updateSelected}
      readOnly={tab !== "configure" || !canEdit || pendingText}
      preview={preview.data}
      previewTeam={team}
    />
  );
  if (!canView)
    return (
      <Alert severity="warning">
        You need GeoFence view permission to open this workspace.
      </Alert>
    );
  if (!base)
    return server.error ? (
      <Alert severity="error">
        {server.error.message}
        <Button onClick={() => server.refetch()}>Retry</Button>
      </Alert>
    ) : (
      <Stack direction="row" gap={1}>
        <CircularProgress size={20} />
        <Typography>Loading GeoFence workspace…</Typography>
      </Stack>
    );
  const apiError = server.error || reference.error || status.error;
  const runner = status.data?.runner || {};
  const health =
    status.isError ||
    (runner.updated_at && Date.now() / 1000 - runner.updated_at > 15)
      ? "stale_data"
      : runner.state || "not_running";
  const scope = server.data?.scope || base.scope;
  const proposed = pendingText && valid ? validation.config : draft;
  const blockedByAuthority =
    !canControl &&
    (proposed.enabled !== base.config.enabled ||
      proposed.dry_run !== base.config.dry_run ||
      (proposed.enabled && !proposed.dry_run));
  const viewMap = (
    <Stack spacing={1} sx={{ minWidth: 0 }}>
      <Stack direction="row" gap={1} alignItems="center">
        <TextField
          size="small"
          select
          label="Preview layer"
          value={layer?.layer_id || ""}
          sx={{ flex: 1, minWidth: 0 }}
          onChange={(e) => setLayerId(e.target.value)}
        >
          {layers.map((l) => (
            <MenuItem key={l.layer_id} value={l.layer_id}>
              {l.name}
            </MenuItem>
          ))}
        </TextField>
        {narrow && displayed && (
          <Button
            size="small"
            startIcon={<Tune />}
            onClick={() => setInspectorOpen(true)}
          >
            Properties
          </Button>
        )}
      </Stack>
      {tab === "configure" && (
        <Typography variant="caption" color="text.secondary">
          Draft only · changes stay local until Apply. The preview layer does
          not change protection scope.
        </Typography>
      )}
      {preview.error && (
        <Alert severity="warning" sx={{ py: 0 }}>
          Preview unavailable. Check the boundary settings or try refreshing.
        </Alert>
      )}
      {geometry && !geometry.boundary && (
        <Alert severity="warning" sx={{ py: 0 }}>
          {labelState(geometry.reason)}
        </Alert>
      )}
      {displayed?.boundary.zones.some((z) => z.sectors.length) &&
        !displayed.teams.includes(team) && (
          <Alert severity="info" sx={{ py: 0 }}>
            This protection does not apply to the preview team.
          </Alert>
        )}
      <MapCanvas
        layer={layer}
        protection={displayed}
        saved={tab === "configure" && savedPreview.data ? savedP : null}
        resolved={geometry || { boundary: null }}
        savedResolved={savedPreview.data?.[team]}
        zoneIndex={actualZoneIndex}
        team={team}
        onTeam={setTeam}
        onSelectZone={setZoneIndex}
        readOnly={tab !== "configure" || !canEdit || pendingText}
        updating={preview.updating}
        onZone={(zone) =>
          updateSelected({
            ...selected,
            boundary: {
              ...selected.boundary,
              zones: selected.boundary.zones.map((z, i) =>
                i === actualZoneIndex ? zone : z
              ),
            },
          })
        }
      />
      {displayed && (
        <Typography variant="caption" color="text.secondary">
          {displayed.boundary.zones.length} zone(s) · tolerance{" "}
          {displayed.response.tolerance_cm / 100} m · allow areas limit
          movement; deny areas take precedence. Preview shows geometry before
          tolerance.
        </Typography>
      )}
    </Stack>
  );
  return (
    <PendingFieldsContext.Provider value={markPending}>
      <Box
        sx={{
          minWidth: 0,
          width: "100%",
          fontSize: 14,
          "& .MuiButton-root": {
            textTransform: "none",
            minHeight: density === "compact" ? 30 : 40,
          },
          "& .MuiTableCell-root": {
            py: density === "compact" ? 0.5 : 1.2,
            fontSize: 13,
          },
          "& .MuiToggleButton-root": {
            py: density === "compact" ? 0.45 : 1,
            px: 1,
          },
          "& .MuiIconButton-root": {
            minWidth: density === "compact" ? 28 : 40,
            minHeight: density === "compact" ? 28 : 40,
          },
          "& .MuiAlert-message": { fontSize: 13 },
          "& .MuiTab-root": { minHeight: 42, py: 1, textTransform: "none" },
        }}
      >
        <Paper
          variant="outlined"
          sx={{
            p: { xs: 1, md: 1.5 },
            mb: 1.5,
            position: "sticky",
            top: { xs: 64, lg: 0 },
            zIndex: 10,
          }}
        >
          <Stack direction="row" alignItems="center" gap={1} flexWrap="wrap">
            <ShieldOutlined color="primary" />
            <Typography variant="h6" fontWeight={600}>
              GeoFence
            </Typography>
            <Typography variant="body2" color="text.secondary">
              {scope.game === "hllv" ? "HLL Vietnam" : "HLL"} · Server{" "}
              {scope.server_number}
            </Typography>
            <Box sx={{ flex: 1 }} />
            <Chip
              size="small"
              label={server.data?.config.enabled ? "Enabled" : "Disabled"}
              color={server.data?.config.enabled ? "success" : "default"}
              variant="outlined"
            />
            <Chip
              size="small"
              label={server.data?.config.dry_run ? "Dry-run" : "Live responses"}
              color={server.data?.config.dry_run ? "info" : "warning"}
              variant="outlined"
            />
            <StateChip state={health} />
            <IconAction title="Refresh status" onClick={refresh}>
              <Refresh fontSize="small" />
            </IconAction>
            <IconAction
              title="Server controls"
              disabled={!canControl}
              onClick={() => setDialog("controls")}
            >
              <SettingsOutlined fontSize="small" />
            </IconAction>
          </Stack>
          <Stack direction="row" gap={1.5} flexWrap="wrap" sx={{ mt: 0.5 }}>
            <Typography variant="caption" color="text.secondary">
              Current layer:{" "}
              {layers.find((l) => l.layer_id === runner.layer_id)?.name ||
                runner.layer_id ||
                "No verified active layer"}
            </Typography>
            <Typography variant="caption" color="text.secondary">
              Sample:{" "}
              {runner.sample_at
                ? `${Math.max(0, Date.now() / 1000 - runner.sample_at).toFixed(
                    1
                  )}s ago`
                : "unavailable"}
            </Typography>
            <Box sx={{ flex: 1 }} />
            <TextField
              select
              variant="standard"
              value={density}
              onChange={(e) => {
                setDensity(e.target.value);
                localStorage.setItem("geofences-density", e.target.value);
              }}
              size="small"
              inputProps={{ "aria-label": "Display density" }}
              sx={{ "& .MuiInputBase-input": { fontSize: 12, py: 0 } }}
            >
              <MenuItem value="compact">Compact</MenuItem>
              <MenuItem value="comfortable">Comfortable</MenuItem>
            </TextField>
          </Stack>
        </Paper>
        <Tabs
          value={tab}
          onChange={(_, value) => changeParams({ view: value })}
          sx={{
            minHeight: 42,
            borderBottom: 1,
            borderColor: "divider",
            mb: 1.5,
          }}
        >
          <Tab value="protections" label={`Protections (${liveRows.length})`} />
          <Tab
            value="configure"
            label={
              <Stack direction="row" gap={0.75} alignItems="center">
                Configure
                {dirty && (
                  <Box component="span" sx={{ color: "warning.main" }}>
                    ●
                  </Box>
                )}
              </Stack>
            }
          />
          <Tab value="activity" label="Activity" />
        </Tabs>
        <Stack spacing={1} sx={{ mb: 1.5 }}>
          {apiError && (
            <Alert severity="error">
              Data could not be refreshed: {apiError.message}. Displayed status
              may be outdated.
            </Alert>
          )}
          {!["running", "disabled", "idle", "unrestricted"].includes(
            health
          ) && (
            <Alert severity="warning" sx={{ py: 0 }}>
              Enforcement health: {labelState(health)}
              {runner.error
                ? ` · ${runner.error}`
                : ". Active requests alone do not confirm that players are being checked."}
            </Alert>
          )}
          {error && (
            <Alert severity="error" onClose={() => setError("")}>
              {error}
            </Alert>
          )}
          {notice && (
            <Alert
              severity="success"
              sx={{ py: 0 }}
              onClose={() => setNotice("")}
            >
              {notice}
            </Alert>
          )}
          {conflict && (
            <Alert
              severity="warning"
              action={
                <Button size="small" onClick={() => setDialog("conflict")}>
                  Review current version
                </Button>
              }
            >
              Saved configuration changed while editing. Your draft is
              preserved; Apply is blocked until reviewed.
            </Alert>
          )}
        </Stack>
        {tab === "protections" && (
          <Stack spacing={1.5}>
            <ProtectionTable
              rows={liveRows}
              selected={liveRow?.key}
              onSelect={select}
              onOverride={setOverride}
              canControl={canControl}
              health={health}
            />
            {liveRow && (
              <>
                <Stack
                  direction="row"
                  alignItems="center"
                  gap={1}
                  flexWrap="wrap"
                >
                  <Typography fontWeight={600} variant="body2">
                    {displayed?.label}
                  </Typography>
                  <StateChip state={liveRow.state} />
                  <Typography variant="caption" color="text.secondary">
                    Requested by {displayed?.key.source}
                    {liveRow.expires_at
                      ? ` · lease expires ${new Date(
                          liveRow.expires_at * 1000
                        ).toLocaleTimeString()}`
                      : " · saved manual configuration"}
                  </Typography>
                </Stack>
                {liveRow.override && liveRow.override.mode !== "automatic" && (
                  <Alert severity="info" sx={{ py: 0 }}>
                    Override: {labelState(liveRow.override.mode)} · by{" "}
                    {liveRow.override.by} ·{" "}
                    {liveRow.round_unverified
                      ? "bound round is unverified"
                      : liveRow.override.round_id
                      ? "current bound round"
                      : "persistent"}
                  </Alert>
                )}
                <Box
                  sx={{
                    display: "grid",
                    gridTemplateColumns: {
                      xs: "minmax(0, 1fr)",
                      lg: "minmax(0, 1fr) 290px",
                    },
                    gap: 2,
                  }}
                >
                  {viewMap}
                  {!narrow && (
                    <Box
                      sx={{
                        minWidth: 0,
                        borderLeft: 1,
                        borderColor: "divider",
                        pl: 2,
                      }}
                    >
                      {inspector}
                    </Box>
                  )}
                </Box>
              </>
            )}
            {!liveRows.length && canEdit && (
              <Button
                size="small"
                startIcon={<Add />}
                sx={{ alignSelf: "flex-start" }}
                onClick={() => changeParams({ view: "configure" })}
              >
                Configure a protection
              </Button>
            )}
          </Stack>
        )}
        {tab === "configure" && (
          <Stack spacing={1.5}>
            <Stack
              direction="row"
              gap={0.75}
              flexWrap="wrap"
              alignItems="center"
            >
              <ToggleButtonGroup
                exclusive
                size="small"
                value={mode}
                onChange={(_, value) => value && setMode(value)}
                aria-label="Editor mode"
              >
                <ToggleButton value="visual">Visual</ToggleButton>
                <ToggleButton value="json">JSON</ToggleButton>
              </ToggleButtonGroup>
              <IconAction
                title="Undo"
                disabled={!canEdit || pendingText || !history.past.length}
                onClick={() => travel("undo")}
              >
                <Undo fontSize="small" />
              </IconAction>
              <IconAction
                title="Redo"
                disabled={!canEdit || pendingText || !history.future.length}
                onClick={() => travel("redo")}
              >
                <Redo fontSize="small" />
              </IconAction>
              <Box sx={{ flex: 1 }} />
              <Button
                size="small"
                startIcon={<FileUploadOutlined />}
                disabled={!canEdit || pendingText}
                onClick={() => setDialog("import")}
              >
                Import
              </Button>
              <Button
                size="small"
                startIcon={<FileDownloadOutlined />}
                onClick={() => setDialog("export")}
              >
                Export
              </Button>
              <Button
                size="small"
                disabled={!dirty}
                onClick={() => setDialog("revert")}
              >
                Revert
              </Button>
              <Tooltip
                title={
                  validation?.incomplete
                    ? "Draw an area or choose cells/sectors for each zone before applying."
                    : "Review and save this draft to the server"
                }
              >
                <span>
                  <Button
                    size="small"
                    variant="contained"
                    startIcon={<Check />}
                    disabled={
                      !canEdit ||
                      !dirty ||
                      !valid ||
                      conflict ||
                      blockedByAuthority
                    }
                    onClick={() => {
                      if (pendingText) stageText();
                      setDialog("apply");
                    }}
                  >
                    Apply changes
                  </Button>
                </span>
              </Tooltip>
            </Stack>
            {!canEdit && (
              <Alert severity="info" sx={{ py: 0 }}>
                View only. GeoFence edit permission is required to change
                configuration.
              </Alert>
            )}
            {blockedByAuthority && (
              <Alert severity="warning" sx={{ py: 0 }}>
                Saving live configuration or changing global controls requires
                GeoFence control permission.
              </Alert>
            )}
            {pendingText && (
              <Alert
                severity="info"
                action={
                  <Stack direction="row" gap={0.5}>
                    <Button size="small" disabled={!valid} onClick={stageText}>
                      Use JSON draft
                    </Button>
                    <Button
                      size="small"
                      onClick={() => setDialog("discard-text")}
                    >
                      Discard text changes
                    </Button>
                  </Stack>
                }
              >
                JSON changes pending. Preview shows the last staged draft; stage
                valid JSON before visual editing.
              </Alert>
            )}
            {!validating &&
              validation?.document === text &&
              validation?.errors?.length > 0 &&
              mode === "visual" && (
                <Alert severity="error">
                  {validation.errors.map((e, i) => (
                    <Typography key={i} variant="caption" display="block">
                      {e.path}: {e.message}
                    </Typography>
                  ))}
                </Alert>
              )}
            {validation?.warnings?.map((warning, i) => (
              <Alert severity="warning" sx={{ py: 0 }} key={i}>
                {warning}
              </Alert>
            ))}
            {mode === "json" ? (
              <Suspense fallback={<CircularProgress size={22} />}>
                <JsonEditor
                  value={text}
                  onChange={(value) => {
                    setText(value);
                    setPendingText(true);
                    setNotice("");
                  }}
                  schema={server.data?.schema}
                  errors={validation?.errors || []}
                  readOnly={!canEdit}
                />
              </Suspense>
            ) : (
              <Box
                sx={{
                  display: "grid",
                  gridTemplateColumns: {
                    xs: "minmax(0, 1fr)",
                    md: "185px minmax(0, 1fr)",
                    lg: "180px minmax(280px, 1fr) 285px",
                  },
                  gap: 1.5,
                  alignItems: "start",
                }}
              >
                <Stack spacing={1} sx={{ minWidth: 0 }}>
                  <Stack
                    direction="row"
                    alignItems="center"
                    justifyContent="space-between"
                  >
                    <Typography variant="body2" fontWeight={600}>
                      Manual · {draft.manual.length}
                    </Typography>
                    <IconAction
                      title="Create protection"
                      disabled={!canEdit || pendingText}
                      onClick={() => {
                        setCreateName("Restricted area");
                        setPreset("custom");
                        setDialog("create");
                      }}
                    >
                      <Add fontSize="small" />
                    </IconAction>
                  </Stack>
                  <TextField
                    size="small"
                    label="Find protection"
                    value={search}
                    onChange={(e) => setSearch(e.target.value)}
                  />
                  <List
                    dense
                    disablePadding
                    sx={{
                      maxHeight: { xs: 150, md: 440 },
                      overflow: "auto",
                      border: 1,
                      borderColor: "divider",
                      borderRadius: 1,
                    }}
                  >
                    {draft.manual
                      .filter((p) =>
                        `${p.label} ${keyOf(p)}`
                          .toLowerCase()
                          .includes(search.toLowerCase())
                      )
                      .map((p) => (
                        <ListItemButton
                          key={keyOf(p)}
                          selected={p === selected}
                          onClick={() => select(keyOf(p))}
                          sx={{
                            px: 1,
                            py: 0.25,
                            borderLeft: 2,
                            borderColor:
                              p === selected ? "primary.main" : "transparent",
                          }}
                        >
                          <ListItemText
                            primary={p.label}
                            secondary={responseLabel(p.response)}
                            primaryTypographyProps={{
                              fontSize: 13,
                              fontWeight: p === selected ? 600 : 400,
                            }}
                            secondaryTypographyProps={{ fontSize: 11 }}
                          />
                        </ListItemButton>
                      ))}
                    {!draft.manual.length && (
                      <Typography
                        variant="caption"
                        color="text.secondary"
                        sx={{ p: 1, display: "block" }}
                      >
                        Create an area, draw its boundary, then choose a
                        response.
                      </Typography>
                    )}
                  </List>
                  {selected && (
                    <Stack direction="row" gap={0.5}>
                      <IconAction
                        title="Duplicate protection"
                        disabled={!canEdit || pendingText}
                        onClick={duplicate}
                      >
                        <ContentCopy fontSize="small" />
                      </IconAction>
                      <IconAction
                        title="Delete protection"
                        disabled={!canEdit || pendingText}
                        onClick={() => {
                          edit({
                            ...draft,
                            manual: draft.manual.filter((p) => p !== selected),
                          });
                          changeParams({ selected: null });
                          setZoneIndex(0);
                        }}
                      >
                        <DeleteOutline fontSize="small" />
                      </IconAction>
                    </Stack>
                  )}
                </Stack>
                {viewMap}
                {!narrow && (
                  <Box
                    key={displayed ? keyOf(displayed) : "none"}
                    sx={{
                      minWidth: 0,
                      pl: 1.5,
                      borderLeft: 1,
                      borderColor: "divider",
                      maxHeight: 640,
                      pt: 1,
                      overflow: "auto",
                      pr: 0.5,
                    }}
                  >
                    {inspector}
                  </Box>
                )}
              </Box>
            )}
            <Section title="Advanced runtime settings">
              <Stack direction="row" gap={1} sx={{ maxWidth: 420 }}>
                <TextInput
                  label="Poll interval (s)"
                  type="number"
                  disabled={!canEdit || pendingText}
                  value={draft.poll_seconds}
                  onCommit={(v) =>
                    Number(v) !== draft.poll_seconds &&
                    edit({ ...draft, poll_seconds: Number(v) })
                  }
                />
                <TextInput
                  label="Maximum sample age (s)"
                  type="number"
                  disabled={!canEdit || pendingText}
                  value={draft.max_sample_age_seconds}
                  onCommit={(v) =>
                    Number(v) !== draft.max_sample_age_seconds &&
                    edit({ ...draft, max_sample_age_seconds: Number(v) })
                  }
                />
              </Stack>
            </Section>
            <Typography variant="caption" color="text.secondary">
              {validating
                ? "Validating draft…"
                : valid
                ? "Draft valid"
                : validation?.incomplete
                ? "Add geometry to unfinished zones before applying"
                : "Draft needs validation"}{" "}
              · {dirty ? "Unsaved changes" : "Matches saved configuration"} ·
              enforcement runs independently of this browser.
            </Typography>
          </Stack>
        )}
        {tab === "activity" && <Activity enabled={canView} />}
        <Drawer
          anchor="right"
          open={inspectorOpen && narrow}
          onClose={() => setInspectorOpen(false)}
          PaperProps={{ sx: { width: "min(340px, 92vw)", p: 2 } }}
        >
          <Stack
            direction="row"
            justifyContent="space-between"
            alignItems="center"
            sx={{ mb: 2 }}
          >
            <Typography fontWeight={600}>Properties</Typography>
            <Button size="small" onClick={() => setInspectorOpen(false)}>
              Close
            </Button>
          </Stack>
          {inspector}
        </Drawer>
        {dialog === "import" && (
          <ImportDialog
            open
            draft={draft}
            onClose={() => setDialog(null)}
            onStage={edit}
          />
        )}
        {dialog === "export" && (
          <ExportDialog
            open
            draft={draft}
            saved={server.data.config}
            selected={selected && keyOf(selected)}
            onClose={() => setDialog(null)}
          />
        )}
        {dialog === "controls" && (
          <ControlsDialog
            saved={server.data}
            onClose={() => setDialog(null)}
            onSaved={refresh}
          />
        )}
        {override && (
          <OverrideDialog
            key={override.key}
            row={override}
            roundId={runner.round_id}
            onClose={() => setOverride(null)}
            onSaved={refresh}
          />
        )}
        {dialog === "create" && (
          <Dialog open onClose={() => setDialog(null)} maxWidth="xs" fullWidth>
            <DialogTitle>Create protection</DialogTitle>
            <DialogContent>
              <Stack spacing={2} sx={{ pt: 1 }}>
                <TextField
                  size="small"
                  autoFocus
                  label="Name"
                  value={createName}
                  onChange={(e) => setCreateName(e.target.value)}
                />
                <TextField
                  select
                  size="small"
                  label="Starting boundary"
                  value={preset}
                  onChange={(e) => setPreset(e.target.value)}
                >
                  <MenuItem value="custom">Custom map area</MenuItem>
                  <MenuItem value="last">Enemy last sector</MenuItem>
                  <MenuItem value="mid">Beyond midcap (sectors 4 & 5)</MenuItem>
                </TextField>
                <Typography variant="body2" color="text.secondary">
                  Starts in Observe mode.{" "}
                  {preset === "custom"
                    ? "Draw your area or paint cells on the map."
                    : "Sectors adapt to each team's starting direction on compatible maps."}
                </Typography>
              </Stack>
            </DialogContent>
            <DialogActions>
              <Button size="small" onClick={() => setDialog(null)}>
                Cancel
              </Button>
              <Button
                size="small"
                variant="contained"
                disabled={!createName.trim() || !layer}
                onClick={() => {
                  const p = newProtection(scope.game, layer, preset);
                  p.label = createName.trim();
                  edit({ ...draft, manual: [...draft.manual, p] });
                  select(keyOf(p));
                  setDialog(null);
                }}
              >
                Create draft
              </Button>
            </DialogActions>
          </Dialog>
        )}
        {["apply", "revert", "conflict", "discard-text"].includes(dialog) && (
          <Dialog open maxWidth="sm" fullWidth onClose={() => setDialog(null)}>
            <DialogTitle>
              {
                {
                  apply: "Review & apply changes",
                  revert: "Discard draft changes?",
                  conflict: "Review concurrent changes",
                  "discard-text": "Discard pending JSON text?",
                }[dialog]
              }
            </DialogTitle>
            <DialogContent>
              <Stack spacing={1.5}>
                {dialog === "apply" && (
                  <>
                    <ChangeSummary before={base.config} after={draft} />
                    <Typography variant="body2">
                      Saves this draft for the selected server. Enforcement uses
                      the saved global enabled and dry-run controls.
                    </Typography>
                  </>
                )}
                {dialog === "conflict" && (
                  <>
                    <Alert severity="warning">
                      Another save changed this server's configuration. Review
                      what your draft would change against the current version
                      before adopting its revision.
                    </Alert>
                    <ChangeSummary before={server.data.config} after={draft} />
                    <Typography variant="body2">
                      Keep draft retains all proposed values. Reload discards
                      local edits and loads the current server configuration.
                    </Typography>
                  </>
                )}
                {dialog === "revert" && (
                  <Typography variant="body2">
                    Discard local edits and load the latest saved configuration?
                    Export raw text first if you want to keep it.
                  </Typography>
                )}
                {dialog === "discard-text" && (
                  <Typography variant="body2">
                    Restore JSON from the last staged draft? Pending text will
                    be removed.
                  </Typography>
                )}
              </Stack>
            </DialogContent>
            <DialogActions>
              <Button size="small" onClick={() => setDialog(null)}>
                Cancel
              </Button>
              {dialog === "conflict" && (
                <Button
                  size="small"
                  onClick={() => {
                    sync(server.data);
                    setDialog(null);
                  }}
                >
                  Reload current
                </Button>
              )}
              <Button
                size="small"
                variant="contained"
                disabled={
                  dialog === "apply" &&
                  (!valid ||
                    pendingFields.size > 0 ||
                    conflict ||
                    blockedByAuthority)
                }
                onClick={async () => {
                  if (dialog === "revert") {
                    sync(server.data);
                    setDialog(null);
                  } else if (dialog === "discard-text") {
                    setText(pretty(draft));
                    setPendingText(false);
                    setDialog(null);
                  } else if (dialog === "conflict") {
                    setBase(server.data);
                    setDialog(null);
                    setNotice(
                      "Current version adopted as the base. Review and Apply to save your draft."
                    );
                  } else {
                    setDialog(null);
                    try {
                      const result = await geoApi("set_geofence_config", {
                        document: text,
                        revision: base.revision,
                      });
                      sync(result);
                      client.setQueryData(queryKey, {
                        ...server.data,
                        ...result,
                      });
                      refresh();
                      setNotice("GeoFence configuration saved.");
                    } catch (e) {
                      setError(e.message);
                      if (e.status === 409) server.refetch();
                    }
                  }
                }}
              >
                {dialog === "apply"
                  ? "Apply configuration"
                  : dialog === "conflict"
                  ? "Keep draft against current"
                  : "Discard changes"}
              </Button>
            </DialogActions>
          </Dialog>
        )}
        {blocker.state === "blocked" && (
          <Dialog open>
            <DialogTitle>Leave with unsaved changes?</DialogTitle>
            <DialogContent>
              Your GeoFence draft has not been saved. Export it or stay to
              continue editing.
            </DialogContent>
            <DialogActions>
              <Button size="small" onClick={() => blocker.reset()}>
                Keep editing
              </Button>
              <Button
                size="small"
                color="warning"
                onClick={() => blocker.proceed()}
              >
                Discard & leave
              </Button>
            </DialogActions>
          </Dialog>
        )}
      </Box>
    </PendingFieldsContext.Provider>
  );
}
export default function GeoFencesPage() {
  const auth = useAuth();
  return <GeoFenceWorkspace permissions={auth?.permissions} />;
}
