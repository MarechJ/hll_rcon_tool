import {
  Box,
  Button,
  Dialog,
  DialogActions,
  DialogContent,
  DialogTitle,
  FormControl,
  InputLabel,
  Link,
  MenuItem,
  Select,
  useMediaQuery,
  useTheme,
} from "@mui/material";
import ReactMarkdown from "react-markdown";
import { useRef } from "react";

const topicId = (guideId, title) =>
  `${guideId}-topic-${String(title)
    .toLowerCase()
    .replace(/[^a-z0-9]+/g, "-")}`;

export default function RecordGuideDialog({
  onClose,
  title,
  content,
  guideId,
}) {
  const topics = [...content.matchAll(/^## (.+)$/gm)].map((match) => match[1]);
  const theme = useTheme();
  const fullScreen = useMediaQuery(theme.breakpoints.down("sm"));
  const pendingTopic = useRef(null);
  const jumpToTopic = () => {
    const heading =
      pendingTopic.current &&
      document.getElementById(topicId(guideId, pendingTopic.current));
    pendingTopic.current = null;
    heading?.focus({ preventScroll: true });
    heading?.scrollIntoView({ block: "start" });
  };
  return (
    <Dialog
      open
      fullWidth
      maxWidth="md"
      fullScreen={fullScreen}
      onClose={onClose}
      aria-labelledby={`${guideId}-title`}
    >
      <DialogTitle id={`${guideId}-title`}>{title}</DialogTitle>
      <Box sx={{ px: 3, pb: 2 }}>
        <FormControl fullWidth size="small" sx={{ mb: 1 }}>
          <InputLabel id={`${guideId}-topic-label`} shrink>
            Jump to a topic
          </InputLabel>
          <Select
            labelId={`${guideId}-topic-label`}
            label="Jump to a topic"
            value=""
            displayEmpty
            onChange={(event) => {
              pendingTopic.current = event.target.value;
            }}
            MenuProps={{ TransitionProps: { onExited: jumpToTopic } }}
          >
            <MenuItem value="" disabled>
              Choose a topic
            </MenuItem>
            {topics.map((topic) => (
              <MenuItem value={topic} key={topic}>
                {topic}
              </MenuItem>
            ))}
          </Select>
        </FormControl>
      </Box>
      <DialogContent dividers>
        <Box
          sx={{
            "& h1": { display: "none" },
            "& h2": { fontSize: "1.15rem", mt: 3 },
            "& p, & li": { lineHeight: 1.7 },
            "& ul, & ol": { pl: 3 },
            "& code": { bgcolor: "action.hover", px: 0.5, borderRadius: 0.5 },
            overflowWrap: "anywhere",
          }}
        >
          <ReactMarkdown
            components={{
              h2: ({ children }) => (
                <h2 id={topicId(guideId, children)} tabIndex={-1}>
                  {children}
                </h2>
              ),
              a: ({ href, children }) => (
                <Link href={href} target="_blank" rel="noopener noreferrer">
                  {children}
                </Link>
              ),
            }}
          >
            {content}
          </ReactMarkdown>
        </Box>
      </DialogContent>
      <DialogActions>
        <Button onClick={onClose}>Close guide</Button>
      </DialogActions>
    </Dialog>
  );
}
