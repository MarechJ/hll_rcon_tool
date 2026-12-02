import { useId, useState } from "react";
import { IconButton, Popover, Tooltip, Typography } from "@mui/material";
import HelpOutlineIcon from "@mui/icons-material/HelpOutline";

export default function VipHelpHint({ label, children }) {
  const [anchor, setAnchor] = useState(null);
  const id = useId();
  return (
    <>
      <Tooltip title={children} disableHoverListener={Boolean(anchor)}>
        <IconButton
          size="small"
          aria-label={label}
          aria-expanded={Boolean(anchor)}
          aria-controls={anchor ? id : undefined}
          onClick={(event) => setAnchor(event.currentTarget)}
          sx={{ color: "text.secondary", p: 0.5 }}
        >
          <HelpOutlineIcon sx={{ fontSize: 17 }} />
        </IconButton>
      </Tooltip>
      <Popover
        id={id}
        open={Boolean(anchor)}
        anchorEl={anchor}
        onClose={() => setAnchor(null)}
        anchorOrigin={{ vertical: "bottom", horizontal: "right" }}
        transformOrigin={{ vertical: "top", horizontal: "right" }}
      >
        <Typography sx={{ p: 2, maxWidth: 340 }} variant="body2">
          {children}
        </Typography>
      </Popover>
    </>
  );
}
