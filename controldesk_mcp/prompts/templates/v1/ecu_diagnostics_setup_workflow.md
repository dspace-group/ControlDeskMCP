Set up an ECU Diagnostics session in ControlDesk.

**Parameters:**
- Platform name: ${platform_name}
- ODX directory: ${odx_arg}
- Vehicle: ${vehicle_arg}
- Logical link: ${link_arg}
- Protocol: ${protocol}
- Physical connection: ${physical_connection}
- Vendor: ${vendor_name} / Interface: ${interface_name} / Channel: ${channel_index}

**Steps — execute in order:**

1. Create the Diagnostic2 platform:
   `controldesk_platform_manage with action='add', platform_type='Diagnostic2'`
   → note the returned platform name (e.g. '${platform_name}').

2. Load the ODX database:
   `controldesk_ecu_diagnostics_setup` with `action='add_odx_directory', platform_name='${platform_name}', directory_path='${odx_arg}'`
   → this also sets DisplayStatusInformation=False to suppress UI dialogs.

3. List available vehicles:
   `controldesk_ecu_diagnostics_vehicle_manage` with `action='list_vehicles', platform_name='${platform_name}'`
   → pick a vehicle short_name from the response.

4. Select the vehicle:
   `controldesk_ecu_diagnostics_vehicle_manage` with `action='select_vehicle', platform_name='${platform_name}', vehicle_name='${vehicle_arg}'`

5. List logical links:
   `controldesk_ecu_diagnostics_link_manage` with `action='list_links', platform_name='${platform_name}'`
   → pick a link short_name from the response.

6. Configure the logical link (protocol + physical connection):
   `controldesk_ecu_diagnostics_link_manage` with `action='configure_link', platform_name='${platform_name}', link_name='${link_arg}', protocol='${protocol}', physical_connection='${physical_connection}'`
   → verify with `controldesk_ecu_diagnostics_link_query` with `platform_name='${platform_name}', link_name='${link_arg}'`; it reads the configured protocol and physical connection without selecting the link.

7. List available interfaces for the link:
   `controldesk_ecu_diagnostics_link_manage` with `action='list_interfaces', platform_name='${platform_name}', link_name='${link_arg}'`
   → pick vendor_name and interface_name from the response.

8. Select the interface channel:
   `controldesk_ecu_diagnostics_link_manage` with `action='select_interface', platform_name='${platform_name}', link_name='${link_arg}', vendor_name='${vendor_name}', interface_name='${interface_name}', channel_index=${channel_index}`

9. Connect the platform:
   `controldesk_platform_connect` with `platform_name='${platform_name}'`

10. Report: platform name, ODX files loaded, selected vehicle, configured link, interface selection, and connection state.
