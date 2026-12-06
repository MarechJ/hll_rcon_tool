import { Box } from "@mui/material";
import { useThemedImages } from "@/hooks/useThemedImages";

export default function FactionLabel({ layer, team }) {
  const images = useThemedImages();
  const icon = layer?.team_icons?.[team];
  const name = layer?.team_names?.[team] || team;
  return (
    <Box
      component="span"
      sx={{ display: "inline-flex", alignItems: "center", gap: 0.6 }}
    >
      {icon && (
        <Box
          component="img"
          src={images.getFactionIconSrc(icon)}
          alt=""
          sx={{ width: 20, height: 20, objectFit: "contain" }}
        />
      )}
      {name}
    </Box>
  );
}
