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
import guide from "../../../docs/vip-guide.md?raw";

const topicId = (title) =>
  `vip-guide-topic-${String(title)
    .toLowerCase()
    .replace(/[^a-z0-9]+/g, "-")}`;
const topics = [...guide.matchAll(/^## (.+)$/gm)].map((match) => match[1]);

export default function VipGuideDialog({ onClose }) {
  const theme = useTheme();
  const fullScreen = useMediaQuery(theme.breakpoints.down("sm"));
  const pendingTopic = useRef(null);
  const jumpToTopic = () => {
    const heading =
      pendingTopic.current &&
      document.getElementById(topicId(pendingTopic.current));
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
      aria-labelledby="vip-guide-title"
    >
      <DialogTitle id="vip-guide-title">How VIP works</DialogTitle>
      <Box sx={{ px: 3, pb: 2 }}>
        <FormControl fullWidth size="small" sx={{ mb: 1 }}>
          <InputLabel id="vip-guide-topic-label" shrink>
            Jump to a topic
          </InputLabel>
          <Select
            labelId="vip-guide-topic-label"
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
                <h2 id={topicId(children)} tabIndex={-1}>
                  {children}
                </h2>
              ),
              a: ({ href, children }) => (
                <Link
                  href={
                    href?.endsWith(".md")
                      ? `https://github.com/MarechJ/hll_rcon_tool/blob/HEAD/docs/${href}`
                      : href
                  }
                  target="_blank"
                  rel="noopener noreferrer"
                >
                  {children}
                </Link>
              ),
            }}
          >
            {guide}
          </ReactMarkdown>
        </Box>
      </DialogContent>
      <DialogActions>
        <Button onClick={onClose}>Close guide</Button>
      </DialogActions>
    </Dialog>
  );
}
