import { useEffect, useId, useRef, useState } from "react";
import {
  Alert,
  Box,
  Chip,
  Stack,
  ToggleButton,
  ToggleButtonGroup,
  Tooltip,
  Typography,
  IconButton,
} from "@mui/material";
import PanToolOutlined from "@mui/icons-material/PanToolOutlined";
import CropSquare from "@mui/icons-material/CropSquare";
import GridOn from "@mui/icons-material/GridOn";
import AutoFixOff from "@mui/icons-material/AutoFixOff";
import ZoomIn from "@mui/icons-material/ZoomIn";
import ZoomOut from "@mui/icons-material/ZoomOut";
import RestartAlt from "@mui/icons-material/RestartAlt";
import FactionLabel from "./FactionLabel";
import { columnName, hasGeometry } from "./helpers.mjs";

export default function MapCanvas({
  layer,
  protection,
  saved,
  zoneIndex = 0,
  team = "allies",
  onTeam,
  onZone,
  onSelectZone,
  readOnly = false,
  resolved,
  savedResolved,
  updating = false,
}) {
  const patternId = useId().replaceAll(":", "");
  const [dragEnd, setDragEnd] = useState(null);
  const [tool, setTool] = useState("pan");
  const [zoom, setZoom] = useState(1);
  const [panning, setPanning] = useState(false);
  const [drag, setDrag] = useState(null);
  const [imageFailed, setImageFailed] = useState(false);
  const svg = useRef();
  const viewport = useRef();
  const gesture = useRef(null);
  const [spaceHeld, setSpaceHeld] = useState(false);
  const zone = protection?.boundary.zones[zoneIndex];
  const shapes = (z, result) =>
    hasGeometry(z)
      ? result?.boundary?.zones.find((item) => item.id === z.id)?.rectangles ||
        []
      : [];
  const isPan = readOnly || tool === "pan" || spaceHeld;
  const relative = protection?.boundary.zones.some((z) => z.sectors.length);
  useEffect(() => {
    setTool(!hasGeometry(zone) && !readOnly ? "rectangle" : "pan");
    gesture.current = null;
    setDrag(null);
  }, [
    protection?.key.source,
    protection?.key.protection_id,
    zone?.id,
    readOnly,
  ]);
  useEffect(() => {
    const down = (event) => {
      if (
        event.defaultPrevented ||
        event.code !== "Space" ||
        !viewport.current?.matches(":hover") ||
        event.target.closest?.(
          "input, textarea, select, [contenteditable=true]"
        )
      )
        return;
      event.preventDefault();
      setSpaceHeld(true);
    };
    const up = (event) => event.code === "Space" && setSpaceHeld(false);
    const blur = () => {
      setSpaceHeld(false);
      gesture.current = null;
      setDrag(null);
      setPanning(false);
    };
    window.addEventListener("keydown", down);
    window.addEventListener("keyup", up);
    window.addEventListener("blur", blur);
    return () => {
      window.removeEventListener("keydown", down);
      window.removeEventListener("keyup", up);
      window.removeEventListener("blur", blur);
    };
  }, []);
  useEffect(() => {
    setZoom(1);
    setImageFailed(false);
    setDrag(null);
    gesture.current = null;
    viewport.current?.scrollTo(0, 0);
  }, [layer?.layer_id]);
  if (!layer?.grid)
    return (
      <Alert severity="info">
        Select a supported map layer to preview its geometry.
      </Alert>
    );
  const g = layer.grid;
  const width = g.columns * g.cell_width_cm,
    height = g.rows * g.cell_height_cm;
  const bounds = layer.image_bounds || {
    x_min: g.origin_x,
    y_min: g.origin_y,
    x_max: g.origin_x + width,
    y_max: g.origin_y + height,
  };
  const font = Math.min(width, height) / 48;
  const point = (event) => {
    const p = svg.current.createSVGPoint();
    p.x = event.clientX;
    p.y = event.clientY;
    const result = p.matrixTransform(svg.current.getScreenCTM().inverse());
    return {
      x: Math.max(g.origin_x, Math.min(g.origin_x + width, result.x)),
      y: Math.max(g.origin_y, Math.min(g.origin_y + height, result.y)),
    };
  };
  const rectProps = (r) => ({
    x: r.x_min,
    y: r.y_min,
    width: r.x_max - r.x_min,
    height: r.y_max - r.y_min,
  });
  const changeZoom = (next) => {
    const node = viewport.current;
    const x = (node.scrollLeft + node.clientWidth / 2) / zoom;
    const y = (node.scrollTop + node.clientHeight / 2) / zoom;
    setZoom(next);
    requestAnimationFrame(() => {
      node.scrollLeft = x * next - node.clientWidth / 2;
      node.scrollTop = y * next - node.clientHeight / 2;
    });
  };
  const start = (event) => {
    if (event.isPrimary === false || ![0, 1].includes(event.button)) return;
    const pan = isPan || event.button === 1;
    if (!pan && !(zone && tool === "rectangle")) return;
    event.preventDefault();
    svg.current.setPointerCapture(event.pointerId);
    gesture.current = {
      kind: pan ? "pan" : "rectangle",
      pointer: event.pointerId,
      x: event.clientX,
      y: event.clientY,
      left: viewport.current.scrollLeft,
      top: viewport.current.scrollTop,
      moved: false,
    };
    if (pan) setPanning(true);
    else {
      const p = point(event);
      setDrag(p);
      setDragEnd(p);
    }
  };
  const move = (event) => {
    const current = gesture.current;
    if (!current || current.pointer !== event.pointerId) return;
    if (Math.hypot(event.clientX - current.x, event.clientY - current.y) > 4)
      current.moved = true;
    if (current.kind === "pan") {
      viewport.current.scrollLeft = current.left - (event.clientX - current.x);
      viewport.current.scrollTop = current.top - (event.clientY - current.y);
    } else setDragEnd(point(event));
  };
  const cancel = () => {
    gesture.current = null;
    setDrag(null);
    setPanning(false);
  };
  const finish = (event) => {
    const current = gesture.current;
    if (!current || current.pointer !== event.pointerId) return;
    if (current.kind === "rectangle" && drag) {
      const end = point(event);
      const r = {
        x_min: Math.min(drag.x, end.x),
        y_min: Math.min(drag.y, end.y),
        x_max: Math.max(drag.x, end.x),
        y_max: Math.max(drag.y, end.y),
      };
      if (r.x_max - r.x_min > width / 1000 && r.y_max - r.y_min > height / 1000)
        onZone({ ...zone, rectangles: [...zone.rectangles, r] });
    } else if (!current.moved) {
      const target = document
        .elementFromPoint(event.clientX, event.clientY)
        ?.closest("[data-zone-index]");
      if (target && svg.current.contains(target))
        onSelectZone?.(Number(target.dataset.zoneIndex));
    }
    if (svg.current.hasPointerCapture(event.pointerId))
      svg.current.releasePointerCapture(event.pointerId);
    cancel();
  };
  const editCell = (cell) => {
    if (readOnly || !zone) return;
    const present = zone.cells.includes(cell);
    onZone({
      ...zone,
      cells:
        tool === "erase" || present
          ? zone.cells.filter((c) => c !== cell)
          : [...zone.cells, cell],
    });
  };
  return (
    <Stack spacing={0.75} sx={{ minWidth: 0 }}>
      <Stack direction="row" alignItems="center" gap={0.5} flexWrap="wrap">
        {!readOnly && (
          <ToggleButtonGroup
            size="small"
            exclusive
            value={tool}
            onChange={(_, v) => v && setTool(v)}
            aria-label="Map tools"
          >
            {[
              ["pan", PanToolOutlined, "Move map / select zone", "Move"],
              ["rectangle", CropSquare, "Draw rectangle", "Draw"],
              ["cell", GridOn, "Paint cells", "Cells"],
              ["erase", AutoFixOff, "Erase cells", null],
            ].map(([value, Icon, label, text]) => (
              <Tooltip key={value} title={label}>
                <ToggleButton value={value} aria-label={label}>
                  <Icon fontSize="small" />
                  {text && (
                    <Typography
                      component="span"
                      variant="caption"
                      sx={{ ml: 0.5 }}
                    >
                      {text}
                    </Typography>
                  )}
                </ToggleButton>
              </Tooltip>
            ))}
          </ToggleButtonGroup>
        )}
        <Box sx={{ flex: 1 }} />
        <Stack direction="row" flexWrap="nowrap">
          <Tooltip title="Zoom out">
            <span>
              <IconButton
                size="small"
                disabled={zoom <= 1}
                onClick={() => changeZoom(Math.max(1, zoom - 0.5))}
                aria-label="Zoom out"
              >
                <ZoomOut fontSize="small" />
              </IconButton>
            </span>
          </Tooltip>
          <Tooltip title="Zoom in">
            <IconButton
              size="small"
              onClick={() => changeZoom(Math.min(4, zoom + 0.5))}
              aria-label="Zoom in"
            >
              <ZoomIn fontSize="small" />
            </IconButton>
          </Tooltip>
          <Tooltip title="Reset zoom">
            <IconButton
              size="small"
              onClick={() => changeZoom(1)}
              aria-label="Reset zoom"
            >
              <RestartAlt fontSize="small" />
            </IconButton>
          </Tooltip>
        </Stack>
      </Stack>
      {relative && (
        <Stack direction="row" alignItems="center" gap={1} flexWrap="wrap">
          <Typography variant="caption" color="text.secondary">
            Preview sectors for
          </Typography>
          <ToggleButtonGroup
            size="small"
            exclusive
            value={team}
            onChange={(_, v) => v && onTeam?.(v)}
            aria-label="Preview team"
          >
            {["allies", "axis"].map((t) => (
              <ToggleButton key={t} value={t}>
                <FactionLabel layer={layer} team={t} />
              </ToggleButton>
            ))}
          </ToggleButtonGroup>
          <Typography variant="caption" color="text.secondary">
            Changes the view only
          </Typography>
        </Stack>
      )}
      <Typography
        variant="caption"
        color="text.secondary"
        aria-live="polite"
        sx={{ minHeight: 20 }}
      >
        {!readOnly && zone && !hasGeometry(zone)
          ? "This zone is empty. Draw a rectangle, paint cells, or choose sectors."
          : isPan
          ? "Drag to move the map after zooming. Click an area to select its zone."
          : tool === "rectangle"
          ? "Drag to draw. Hold Space or use the middle mouse button to move the map."
          : "Click cells to edit this zone. Hold Space or use the middle mouse button to move the map."}
        {updating && " Updating preview…"}
      </Typography>
      <Box
        ref={viewport}
        role="region"
        aria-label="Boundary map"
        tabIndex={0}
        onKeyDown={(event) => {
          if (event.target !== event.currentTarget) return;
          if (event.code === "Space") {
            event.preventDefault();
            setSpaceHeld(true);
          }
          const offsets = {
            ArrowLeft: [-60, 0],
            ArrowRight: [60, 0],
            ArrowUp: [0, -60],
            ArrowDown: [0, 60],
          };
          if (offsets[event.key]) {
            event.preventDefault();
            viewport.current.scrollBy(...offsets[event.key]);
          }
        }}
        onKeyUp={(event) => event.code === "Space" && setSpaceHeld(false)}
        onBlur={() => setSpaceHeld(false)}
        sx={{
          overflow: "auto",
          border: 1,
          borderColor: "divider",
          borderRadius: 1,
          background: "#101b24",
          height: { xs: 350, md: 490 },
          position: "relative",
        }}
      >
        <svg
          ref={svg}
          viewBox={`${g.origin_x} ${g.origin_y} ${width} ${height}`}
          style={{
            display: "block",
            width: `${zoom * 100}%`,
            height: `${zoom * 100}%`,
            minHeight: "100%",
            touchAction: isPan || tool === "rectangle" ? "none" : "auto",
            userSelect: "none",
            cursor: isPan
              ? panning
                ? "grabbing"
                : "grab"
              : tool === "rectangle"
              ? "crosshair"
              : "pointer",
          }}
          onPointerDown={start}
          onPointerMove={move}
          onPointerUp={finish}
          onPointerCancel={cancel}
          onLostPointerCapture={cancel}
        >
          <defs>
            <pattern
              id={patternId}
              width={width / 80}
              height={width / 80}
              patternUnits="userSpaceOnUse"
              patternTransform="rotate(45)"
            >
              <line
                x1="0"
                y1="0"
                x2="0"
                y2={width / 80}
                stroke="#ff766d"
                strokeWidth={width / 350}
              />
            </pattern>
          </defs>
          <rect
            x={g.origin_x}
            y={g.origin_y}
            width={width}
            height={height}
            fill="#182a35"
          />
          {!imageFailed && (
            <image
              href={layer.image_url}
              {...rectProps(bounds)}
              preserveAspectRatio="none"
              opacity="0.82"
              onError={() => setImageFailed(true)}
            />
          )}
          {saved?.boundary.zones.flatMap((z) =>
            shapes(z, savedResolved).map((r, i) => (
              <rect
                key={`${z.id}-${i}`}
                {...rectProps(r)}
                fill="none"
                stroke="#f3d88b"
                strokeWidth={width / 450}
                strokeDasharray={`${width / 100} ${width / 160}`}
                pointerEvents="none"
              />
            ))
          )}
          {protection &&
            protection.boundary.zones.flatMap((z, index) =>
              shapes(z, resolved).map((r, i) => (
                <g
                  key={`${z.id}-${i}`}
                  data-zone-index={index}
                  role={isPan && !readOnly ? "button" : undefined}
                  tabIndex={isPan && !readOnly ? 0 : undefined}
                  aria-label={`Select zone ${z.id} on map`}
                  onKeyDown={(event) => {
                    if (isPan && ["Enter", " "].includes(event.key)) {
                      event.preventDefault();
                      onSelectZone?.(index);
                    }
                  }}
                >
                  <rect
                    {...rectProps(r)}
                    fill={z.mode === "deny" ? "#f5656538" : "#32cf9a38"}
                    stroke={z.mode === "deny" ? "#ff857c" : "#58e2b1"}
                    strokeWidth={
                      index === zoneIndex ? width / 260 : width / 600
                    }
                  />
                  {z.mode === "deny" && (
                    <rect
                      {...rectProps(r)}
                      fill={`url(#${patternId})`}
                      opacity="0.35"
                      pointerEvents="none"
                    />
                  )}
                </g>
              ))
            )}
          {Array.from({ length: g.rows }, (_, row) =>
            Array.from({ length: g.columns }, (_, col) => {
              const cell = `${columnName(col)}${row + 1}`;
              const editable = !readOnly && ["cell", "erase"].includes(tool);
              return (
                <g key={cell}>
                  <rect
                    x={g.origin_x + col * g.cell_width_cm}
                    y={g.origin_y + row * g.cell_height_cm}
                    width={g.cell_width_cm}
                    height={g.cell_height_cm}
                    fill="transparent"
                    stroke="#ffffff38"
                    strokeWidth={width / 1400}
                    pointerEvents={editable ? "all" : "none"}
                    role={editable ? "button" : undefined}
                    tabIndex={editable ? 0 : undefined}
                    aria-label={editable ? `Grid ${cell}` : undefined}
                    onClick={() => editable && !spaceHeld && editCell(cell)}
                    onKeyDown={(e) => {
                      if (editable && ["Enter", " "].includes(e.key)) {
                        e.preventDefault();
                        editCell(cell);
                      }
                    }}
                  />
                  <text
                    x={g.origin_x + (col + 0.08) * g.cell_width_cm}
                    y={g.origin_y + (row + 0.2) * g.cell_height_cm}
                    fill="#fff"
                    fontSize={font}
                    opacity="0.8"
                    pointerEvents="none"
                    style={{
                      paintOrder: "stroke",
                      stroke: "#0008",
                      strokeWidth: font / 8,
                    }}
                  >
                    {cell}
                  </text>
                </g>
              );
            })
          )}
          {drag && dragEnd && (
            <rect
              x={Math.min(drag.x, dragEnd.x)}
              y={Math.min(drag.y, dragEnd.y)}
              width={Math.abs(dragEnd.x - drag.x)}
              height={Math.abs(dragEnd.y - drag.y)}
              fill="#ffffff20"
              stroke="#fff"
              strokeWidth={width / 400}
              pointerEvents="none"
            />
          )}
          {drag && (
            <circle
              cx={drag.x}
              cy={drag.y}
              r={width / 150}
              fill="#fff"
              pointerEvents="none"
            />
          )}
        </svg>
      </Box>
      <Stack direction="row" gap={1} alignItems="center" flexWrap="wrap">
        <Chip
          size="small"
          variant="outlined"
          color="error"
          label="Hatched: denied"
        />
        <Chip
          size="small"
          variant="outlined"
          color="success"
          label="Green: allowed"
        />
        {saved && (
          <Typography variant="caption">Dashed gold: saved geometry</Typography>
        )}
        {!readOnly && zone && (
          <Tooltip title="Draw into this zone, or use Move to click another area">
            <Chip
              size="small"
              variant="outlined"
              color="primary"
              label={`Editing: ${
                zone.id.length > 24 ? `Zone ${zoneIndex + 1}` : zone.id
              }`}
            />
          </Tooltip>
        )}
        <Typography variant="caption" color="text.secondary">
          {g.columns} × {g.rows} grid · {layer.sectors.length} sectors ·{" "}
          {readOnly ? "Preview" : "Draft only"}
        </Typography>
      </Stack>
      {!readOnly && tool === "rectangle" && (
        <Typography variant="caption" color="text.secondary">
          Drag to add a rectangle. Use coordinate fields in the inspector for
          precise or keyboard editing.
        </Typography>
      )}
      {imageFailed && (
        <Typography variant="caption" color="text.secondary">
          Map image unavailable; calibrated grid and boundaries remain visible.
        </Typography>
      )}
    </Stack>
  );
}
