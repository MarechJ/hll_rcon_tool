import Editor, { loader } from "@monaco-editor/react";
import * as monaco from "monaco-editor/esm/vs/editor/editor.api";
import "monaco-editor/esm/vs/language/json/monaco.contribution";
import EditorWorker from "monaco-editor/esm/vs/editor/editor.worker?worker";
import JsonWorker from "monaco-editor/esm/vs/language/json/json.worker?worker";
import { useRef } from "react";
import { Box, Button, Stack, Typography, useTheme } from "@mui/material";
import FormatAlignLeft from "@mui/icons-material/FormatAlignLeft";
import FileDownloadOutlined from "@mui/icons-material/FileDownloadOutlined";
import ContentCopy from "@mui/icons-material/ContentCopy";
import { downloadJson } from "./helpers.mjs";

self.MonacoEnvironment = {
  getWorker: (_, label) =>
    label === "json" ? new JsonWorker() : new EditorWorker(),
};
loader.config({ monaco });
export default function JsonEditor({
  value,
  onChange,
  schema,
  errors,
  readOnly,
}) {
  const editor = useRef();
  const theme = useTheme();
  return (
    <Stack spacing={1}>
      <Stack direction="row" gap={1} flexWrap="wrap" alignItems="center">
        <Button
          size="small"
          startIcon={<FormatAlignLeft />}
          onClick={() =>
            editor.current?.getAction("editor.action.formatDocument").run()
          }
          disabled={readOnly}
        >
          Format
        </Button>
        <Button
          size="small"
          startIcon={<ContentCopy />}
          onClick={() => {
            editor.current?.focus();
            editor.current?.trigger("keyboard", "editor.action.selectAll");
            document.execCommand("copy");
          }}
        >
          Copy text
        </Button>
        <Button
          size="small"
          startIcon={<FileDownloadOutlined />}
          onClick={() => downloadJson(value, "geofences-draft.json")}
        >
          Export raw text
        </Button>
        <Typography variant="caption" color="text.secondary">
          Draft text · not applied · may be unvalidated
        </Typography>
      </Stack>
      <Box
        sx={{
          border: 1,
          borderColor: "divider",
          borderRadius: 1,
          overflow: "hidden",
        }}
      >
        <Editor
          height="540px"
          language="json"
          path="crcon-geofences.json"
          value={value}
          theme={theme.palette.mode === "dark" ? "vs-dark" : "light"}
          onChange={(v) => onChange(v ?? "")}
          beforeMount={(m) =>
            m.languages.json.jsonDefaults.setDiagnosticsOptions({
              validate: true,
              allowComments: false,
              schemas: [
                {
                  uri: "crcon://geofences/schema",
                  fileMatch: ["*crcon-geofences.json"],
                  schema,
                },
              ],
            })
          }
          onMount={(instance) => {
            editor.current = instance;
          }}
          options={{
            readOnly,
            fontSize: 13,
            tabSize: 2,
            minimap: { enabled: false },
            scrollBeyondLastLine: false,
            automaticLayout: true,
            padding: { top: 12 },
            wordWrap: "on",
          }}
        />
      </Box>
      {errors.map((error, i) => (
        <Button
          key={i}
          size="small"
          color="error"
          sx={{
            justifyContent: "flex-start",
            textTransform: "none",
            textAlign: "left",
          }}
          onClick={() => {
            if (error.line) {
              editor.current?.revealLineInCenter(error.line);
              editor.current?.setPosition({
                lineNumber: error.line,
                column: error.column || 1,
              });
              editor.current?.focus();
            }
          }}
        >
          {error.path}
          {error.line ? ` · ${error.line}:${error.column}` : ""}:{" "}
          {error.message}
        </Button>
      ))}
    </Stack>
  );
}
