import {
  Alert,
  FormControl,
  FormHelperText,
  FormControlLabel,
  InputLabel,
  MenuItem,
  Select,
  Stack,
  Switch,
} from "@mui/material";
import {
  and,
  rankWith,
  schemaMatches,
  scopeEndsWith,
  uiTypeIs,
} from "@jsonforms/core";
import { withJsonFormsControlProps } from "@jsonforms/react";
import { useQuery } from "@tanstack/react-query";

import { vipListQueryOptions } from "@/queries/vip-list-query";

const DEFAULT_VALUE = "";

const SeedVipListRenderer = ({
  data,
  handleChange,
  path,
  label,
  description,
  errors,
  enabled,
  schema,
}) => {
  const {
    data: vipLists = [],
    isLoading: listsLoading,
    isError: listsFailed,
  } = useQuery(vipListQueryOptions.applicableLists());

  const {
    data: defaultList,
    isLoading: defaultLoading,
    isError: defaultFailed,
  } = useQuery(vipListQueryOptions.defaultList());

  const vipListPath = `${path}.vip_list_id`;
  const selectedValue = data?.vip_list_id;
  const selectedId = selectedValue == null ? null : Number(selectedValue);
  const editableLists = vipLists.filter((vipList) => !vipList.is_imported);
  const selectedList =
    selectedId === null
      ? null
      : editableLists.find((vipList) => Number(vipList.id) === selectedId);
  const invalidSelection = selectedId !== null && !selectedList;
  const loading = listsLoading || defaultLoading;
  const failed = listsFailed || defaultFailed;
  const fieldLabel = "Seed VIP reward list";
  const fieldDescription =
    schema?.properties?.vip_list_id?.description || description;

  return (
    <Stack spacing={1.25} sx={{ mt: 1 }}>
      <FormControl
        fullWidth
        error={Boolean(errors) || invalidSelection || failed}
        disabled={!enabled || loading}
      >
        <InputLabel id="seed-vip-list-label">{fieldLabel}</InputLabel>
        <Select
          labelId="seed-vip-list-label"
          label={fieldLabel}
          value={selectedId ?? DEFAULT_VALUE}
          onChange={(event) =>
            handleChange(
              vipListPath,
              event.target.value === DEFAULT_VALUE
                ? null
                : Number(event.target.value)
            )
          }
        >
          <MenuItem value={DEFAULT_VALUE}>
            Use server default VIP list
            {defaultList?.name ? ` (${defaultList.name})` : ""}
          </MenuItem>

          {invalidSelection && (
            <MenuItem value={selectedId}>
              Invalid list ID {selectedId} — default fallback will be used
            </MenuItem>
          )}

          {editableLists.map((vipList) => (
            <MenuItem key={vipList.id} value={Number(vipList.id)}>
              {vipList.name}
              {Number(defaultList?.id) === Number(vipList.id)
                ? " — server default"
                : ""}
            </MenuItem>
          ))}
        </Select>

        {fieldDescription && (
          <FormHelperText>{fieldDescription}</FormHelperText>
        )}
        {errors && <FormHelperText error>{errors}</FormHelperText>}
      </FormControl>

      {schema?.properties?.extend_existing_vip && (
        <FormControl disabled={!enabled}>
          <FormControlLabel
            label="Extend existing finite VIP time"
            control={
              <Switch
                checked={Boolean(data?.extend_existing_vip)}
                onChange={(_, checked) =>
                  handleChange(`${path}.extend_existing_vip`, checked)
                }
              />
            }
          />
          <FormHelperText>
            {schema.properties.extend_existing_vip.description}
          </FormHelperText>
        </FormControl>
      )}

      {invalidSelection && (
        <Alert severity="warning">
          VIP list ID {selectedId} no longer exists or does not apply to this
          server. Seed rewards will fall back to the server default list.
        </Alert>
      )}

      {failed && (
        <Alert severity="error">
          The available VIP lists could not be loaded. The stored value has not
          been changed.
        </Alert>
      )}

      {!loading && !failed && editableLists.length === 0 && (
        <Alert severity="warning">
          No VIP list applies to this server. Seed VIP rewards cannot be granted
          until a default VIP list is configured.
        </Alert>
      )}
    </Stack>
  );
};

export const seedVipListTester = rankWith(
  20,
  and(
    uiTypeIs("Control"),
    scopeEndsWith("reward"),
    schemaMatches(
      (schema) =>
        schema?.type === "object" &&
        Object.hasOwn(schema.properties ?? {}, "vip_list_id")
    )
  )
);

export const renderer = withJsonFormsControlProps(SeedVipListRenderer);
