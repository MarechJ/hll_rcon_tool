import { lazy, Suspense, useState } from "react";
import { Box, Button, Tab, Tabs } from "@mui/material";
import HelpOutlineIcon from "@mui/icons-material/HelpOutline";
import { Link, useLocation } from "react-router-dom";
const VipGuideDialog = lazy(() => import("./VipGuideDialog"));

const VipManagementTabs = () => {
  const { pathname } = useLocation();
  const [guideOpen, setGuideOpen] = useState(false);

  return (
    <Box
      component="nav"
      aria-label="VIP management sections"
      sx={{
        borderBottom: 1,
        borderColor: "divider",
        display: "flex",
        alignItems: "center",
        flexWrap: "wrap",
        gap: 1,
      }}
    >
      <Tabs
        sx={{ flex: 1, minWidth: { xs: "100%", sm: 0 } }}
        value={pathname === "/records/vips" ? "gameserver" : "lists"}
      >
        <Tab
          label="VIP Lists"
          value="lists"
          component={Link}
          to="/records/vip-lists"
        />
        <Tab
          label="Gameserver Status"
          value="gameserver"
          component={Link}
          to="/records/vips"
        />
      </Tabs>
      <Button
        size="small"
        startIcon={<HelpOutlineIcon />}
        onClick={() => setGuideOpen(true)}
      >
        How VIP works
      </Button>
      {guideOpen && (
        <Suspense fallback={null}>
          <VipGuideDialog onClose={() => setGuideOpen(false)} />
        </Suspense>
      )}
    </Box>
  );
};

export default VipManagementTabs;
