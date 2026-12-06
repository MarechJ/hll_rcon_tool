import { useState } from "react";
import { Alert, Button, Stack, Typography } from "@mui/material";
import FileDownloadIcon from "@mui/icons-material/FileDownload";
import dayjs from "dayjs";
import { cmd } from "@/utils/fetchUtils";

export default function VipDownload() {
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState(null);
  async function download() {
    setBusy(true);
    setError(null);
    try {
      const text = await cmd.DOWNLOAD_VIP_FILE();
      const url = URL.createObjectURL(new Blob([text], { type: "text/plain" }));
      const link = document.createElement("a");
      link.href = url;
      link.download = `gameserver-vips-${dayjs().format("YYYY-MM-DD")}.txt`;
      document.body.appendChild(link);
      link.click();
      link.remove();
      window.setTimeout(() => URL.revokeObjectURL(url), 1000);
    } catch (err) {
      setError(err.message || "Could not download gameserver VIPs.");
    } finally {
      setBusy(false);
    }
  }
  return (
    <Stack spacing={2} sx={{ pt: 1 }}>
      <Typography variant="body2" color="text.secondary">
        Download this server’s VIP roster as a text file. Known CRCON dates are
        included; entries without a recorded date use the legacy indefinite
        marker. For a portable list backup, use Export list in VIP Lists.
      </Typography>
      {error && <Alert severity="error">{error}</Alert>}
      <Button
        variant="contained"
        onClick={download}
        disabled={busy}
        startIcon={<FileDownloadIcon />}
      >
        {busy ? "Downloading…" : "Download text file"}
      </Button>
    </Stack>
  );
}
