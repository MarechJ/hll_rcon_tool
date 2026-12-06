import {
  Alert,
  AlertTitle,
  AppBar,
  Button,
  Dialog,
  DialogActions,
  DialogContent,
  IconButton,
  Toolbar,
  Typography,
  useMediaQuery,
  useTheme,
} from "@mui/material";
import { ActionForm } from "./ActionForm";
import { useActionDialog } from "@/hooks/useActionDialog";
import CloseIcon from "@mui/icons-material/Close";
import { ClientError } from "@/components/shared/ClientError";
import { useEffect, useRef, useState } from "react";
import ManageVipDialog from "./ManageVipDialog";

export const ActionDialog = () => {
  const { state, closeDialog } = useActionDialog();
  const submitRef = useRef();
  const [loading, setLoading] = useState(false);
  const [error, setError] = useState(null);
  const theme = useTheme();
  const fullScreen = useMediaQuery(theme.breakpoints.down("md"));
  const { open, action, recipients } = state;

  const handleLoading = (state) => {
    setLoading(state);
  };

  const handleClose = () => {
    setError(null);
    setLoading(false);
    closeDialog();
  };

  const handleConfirm = () => {
    submitRef.current.click();
  };

  useEffect(() => {
    return () => {
      setLoading(false);
    };
  }, []);

  const actionHandlers = {
    submitRef,
    setError,
    setLoading: handleLoading,
    closeDialog: handleClose,
  };

  if (!open) return null;
  if (action?.kind === "manage-vip") {
    return <ManageVipDialog recipients={recipients} onClose={handleClose} />;
  }

  return (
    <Dialog
      fullWidth
      fullScreen={fullScreen}
      open={open}
      onClose={handleClose}
      aria-labelledby="alert-dialog-title"
      aria-describedby="alert-dialog-description"
    >
      <AppBar sx={{ position: "relative" }}>
        <Toolbar>
          <IconButton
            edge="start"
            color="inherit"
            onClick={handleClose}
            aria-label="close"
          >
            <CloseIcon />
          </IconButton>
          <Typography sx={{ ml: 2, flex: 1 }} variant="h6" component="div">
            {action.name}
          </Typography>
          <Button
            variant="outlined"
            color="primary"
            disabled={loading || !action || !recipients}
            onClick={handleConfirm}
            autoFocus
          >
            {loading ? "Processing..." : "Confirm"}
          </Button>
        </Toolbar>
      </AppBar>
      <DialogContent dividers>
        {error && <ClientError error={error} />}
        {action.deprecated && (
          <Alert severity="warning" sx={{ mb: 1 }}>
            <AlertTitle>Action deprecated</AlertTitle>
            {action.deprecationNote}
          </Alert>
        )}
        <Typography variant="subtitle1" sx={{ mb: 1 }}>
          {action.description}
        </Typography>
        <ActionForm actionHandlers={actionHandlers} state={state} />
      </DialogContent>
      <DialogActions>
        <Button variant="outlined" color="secondary" onClick={handleClose}>
          Cancel
        </Button>
        <Button
          variant="outlined"
          color="primary"
          disabled={loading || !action || !recipients}
          onClick={handleConfirm}
          autoFocus
        >
          {loading ? "Processing..." : "Confirm"}
        </Button>
      </DialogActions>
    </Dialog>
  );
};
