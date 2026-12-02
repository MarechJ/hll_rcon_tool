import Table from "@/components/table/Table";
import {
  Stack,
  Typography,
  Button,
  FormControl,
  InputLabel,
  MenuItem,
  Select,
  Divider,
  Box,
} from "@mui/material";
import { memo, useState } from "react";
import {
  useReactTable,
  getCoreRowModel,
  getPaginationRowModel,
  getSortedRowModel,
  getFilteredRowModel,
} from "@tanstack/react-table";
import { TableToolbar } from "@/components/table/TableToolbar";
import { DebouncedSearchInput } from "@/components/shared/DebouncedSearchInput";
import { TablePagination } from "@/components/table/TablePagination";
import ConfirmButton from "@/components/shared/ConfirmButton";

const VipTable = memo(
  ({
    data,
    columns,
    isLoading,
    isFetching,
    handleBulkRemove,
    editSelected,
    readOnly = false,
    canImport = false,
    rowSelection: controlledSelection,
    onRowSelectionChange,
    onImportSelected,
  }) => {
    const [selection, setSelection] = useState({});
    const [pagination, setPagination] = useState({
      pageIndex: 0,
      pageSize: 50,
    });
    const [globalFilter, setGlobalFilter] = useState("");
    const [columnVisibility, setColumnVisibility] = useState({
      player_id: false,
    });
    const [columnFilters, setColumnFilters] = useState([
      { id: "status", value: "" },
    ]);

    const table = useReactTable({
      data: data || [],
      columns,
      getRowId: (row) => row.player_id,
      onRowSelectionChange: onRowSelectionChange ?? setSelection,
      getCoreRowModel: getCoreRowModel(),
      getPaginationRowModel: getPaginationRowModel(),
      getSortedRowModel: getSortedRowModel(),
      getFilteredRowModel: getFilteredRowModel(),
      onPaginationChange: setPagination,
      onGlobalFilterChange: setGlobalFilter,
      onColumnVisibilityChange: setColumnVisibility,
      onColumnFiltersChange: setColumnFilters,
      globalFilterFn: "includesString",
      state: {
        pagination,
        globalFilter,
        columnVisibility,
        columnFilters,
        rowSelection: controlledSelection ?? selection,
      },
    });

    const selectedRows = table.getSelectedRowModel().rows.length;

    return (
      <Stack
        component="section"
        sx={{ width: "100%", bgcolor: "background.paper" }}
      >
        {!readOnly && (
          <Stack
            direction="row"
            alignItems="center"
            spacing={1}
            sx={{ width: "100%", p: 1 }}
          >
            <Button
              disabled={selectedRows === 0 || isFetching}
              variant="contained"
              color="primary"
              size="small"
              onClick={() => editSelected(table)}
            >
              Edit Selected
            </Button>
            <ConfirmButton
              buttonText="Remove Selected"
              title="Remove Selected VIPs?"
              description={`Are you sure you want to remove ${selectedRows} selected VIP(s)?`}
              onConfirm={() => handleBulkRemove(table)}
              disabled={selectedRows === 0 || isFetching}
              buttonProps={{
                variant: "contained",
                color: "error",
                size: "small",
              }}
            />
          </Stack>
        )}
        {readOnly && canImport && selectedRows > 0 && (
          <Stack direction="row" alignItems="center" gap={2} sx={{ p: 1 }}>
            <Button
              variant="contained"
              size="small"
              onClick={onImportSelected}
              disabled={!selectedRows || isFetching}
            >
              Import selected VIPs
            </Button>
            <Typography variant="body2">{selectedRows} selected</Typography>
          </Stack>
        )}
        <TableToolbar>
          <Stack
            direction="row"
            alignItems="center"
            spacing={1}
            sx={{ width: "100%", p: 1 }}
          >
            <DebouncedSearchInput
              placeholder={"Search player"}
              onChange={(value) => {
                setGlobalFilter(value);
              }}
            />
            <Box sx={{ flexGrow: 1 }} />
            <StatusFilter
              value={table.getColumn("status")?.getFilterValue()}
              onChange={(value) => {
                table.setColumnFilters([{ id: "status", value }]);
              }}
            />
          </Stack>
          <Divider orientation="horizontal" flexItem sx={{ width: "100%" }} />
          <Stack
            direction="row"
            alignItems="center"
            flexWrap="wrap"
            spacing={2}
            sx={{ width: "100%", p: 1 }}
          >
            {!readOnly && (
              <Typography variant="body2">{selectedRows} selected</Typography>
            )}
            {readOnly && (
              <Typography variant="body2" color="text.secondary">
                {table.getFilteredRowModel().rows.length} of {data?.length ?? 0}{" "}
                VIPs shown
              </Typography>
            )}
            <Box sx={{ flexGrow: 1 }} />
            <TablePagination table={table} />
          </Stack>
        </TableToolbar>
        <Table table={table} isLoading={isLoading} isFetching={isFetching} />
      </Stack>
    );
  }
);

export const StatusFilter = ({ value, onChange }) => {
  return (
    <FormControl sx={{ minWidth: 120 }} size="small">
      <InputLabel id="status-filter-label">Membership</InputLabel>
      <Select
        labelId="status-filter-label"
        id="status-filter"
        value={value || ""}
        label="Membership"
        onChange={(event) => onChange(event.target.value)}
      >
        <MenuItem value="">
          <em>All VIPs</em>
        </MenuItem>
        <MenuItem value="Managed">Managed</MenuItem>
        <MenuItem value="Server only">Server only</MenuItem>
        <MenuItem value="Not checked">Not checked</MenuItem>
      </Select>
    </FormControl>
  );
};

export default VipTable;
