Manage instruments on a ControlDesk layout.

**Parameters:**
- Layout name: ${layout_name}
- Instrument name: ${instrument_name}

**Prerequisite:** `controldesk_app_start_or_attach` must have been called. ${layout_hint}

**Steps — execute in order:**

1. Call `controldesk_instrument_list` to see all instruments on the active layout    (name, type, position, size, main_variable).
2. To discover available instrument types before adding: call    `controldesk_instrument_list with list_types=True` — returns type strings,    category, and signal connection mode.
3. To add a new instrument: call `controldesk_instrument_manage` with    `action='add', instrument_type='Time Plotter',    instrument_name='MyPlotter', x=10, y=10, width=400, height=300`.
4. To get detailed info (including signal connections): call    `controldesk_instrument_manage` with `action='get_info', ${instr_arg}`.
5. To reposition or resize: call `controldesk_instrument_manage` with    `action='move', ${instr_arg}, x=50, y=50, width=500, height=350`.
6. To set caption, colors, or border: call `controldesk_instrument_manage` with    `action='configure', ${instr_arg}, caption='Speed',    back_color='#FFFFFF', fore_color='#000000', show_border=True`.
7. To align or group multiple instruments: call `controldesk_instrument_manage` with    `action='arrange', instrument_names=['Inst1', 'Inst2'],    arrange_action='align_top'`.    Valid arrange_action values: align_top, align_bottom, align_left,    align_right, center_horizontally, center_vertically,    space_evenly_horizontal, space_evenly_vertical, group, ungroup.
8. To connect a variable/signal to an instrument:    call `controldesk_instrument_signal_manage` with `action='connect', ${instr_arg},    variable_path='XCP(5ms)://Engine_Speed', signal_color='#0000FF'`.    Connection mode is resolved automatically by instrument type:
   - Simple controls (Knob, Slider, etc.): sets MainVariable directly.
   - Time/Index Plotter: omitting axis_index adds a Y-axis; an existing zero-based axis_index reuses that axis.
   - XY Plotter: signal operations are unsupported; configure X/Y curves in ControlDesk.
   - variable Array: adds a row.
   - Table Editor: uses SubInstrument.
9. To disconnect a signal: call `controldesk_instrument_signal_manage` with `action='disconnect', ${instr_arg},    variable_path='XCP(5ms)://Engine_Speed'`.
   Omit variable_path to clear all connections.
10. To remove an instrument: call `controldesk_instrument_manage` with     `action='remove', ${instr_arg}`.
11. Report: final instrument state (name, type, position, signal connections).
