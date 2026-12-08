Manage ControlDesk layouts.

**Parameters:**
- Layout name: ${layout_name}

**Prerequisite:** `controldesk_app_start_or_attach` must have been called and an experiment must be open.

**Steps — execute in order:**

1. Call `controldesk_layout_list` to see all layouts in the active experiment    (name, file path, open/active state, editing mode).
2. To create a new layout: call `controldesk_layout_manage` with    `action='create', ${name_arg}`.
3. To open an existing layout: call `controldesk_layout_manage` with    `action='open', ${name_arg}`.
4. To make a layout active (bring to foreground): call `controldesk_layout_manage` with    `action='activate', ${name_arg}`.
5. To set the editing mode (Design / Runtime / Hybrid): call `controldesk_layout_manage`    with `action='configure', ${name_arg}, editing_mode='Runtime'`.
6. To get full metadata of a layout: call `controldesk_layout_manage` with    `action='get_info', ${name_arg}`.
7. To save a layout: call `controldesk_layout_manage` with `action='save', ${name_arg}`.
8. To close a layout: call `controldesk_layout_manage` with    `action='close', ${name_arg}, save_before_close=True`.
9. For export/import operations (layouts and connection files),    use `controldesk_layout_io_manage`:
   - Export active layout: `controldesk_layout_io_manage with action='export',      export_path='C:/exports/my_layout.lax'`
   - Import layout: `controldesk_layout_io_manage with action='import',      import_path='C:/exports/my_layout.lax'`
   - Export connection file: `controldesk_layout_io_manage with      action='export_connection_file',      connection_file_path='C:/exports/connections.cdx'`
   - Import connection file: `controldesk_layout_io_manage with      action='import_connection_file',      connection_file_path='C:/exports/connections.cdx'`
10. Report: final layout state (name, is_open, is_active, editing_mode).
