# Customer API Artifacts

This folder contains generated MCP API artifacts for the ControlDesk MCP server.

## Update

Run the updater from the repository root:

``` powershell
./scripts/update-customer-api-docs.ps1
```

The script exports the MCP schema surfaces over stdio transport using:

``` powershell
.\.venv\Scripts\python.exe -m controldesk_mcp
```

## Generated Files

| File | Top-level field | Item count |
| --- | --- | ---: |
| tools_list.json | tools | 93 |
| resources_list.json | resources | 5 |
| resources_templates_list.json | resourceTemplates | 2 |
| prompts_list.json | prompts | 27 |

## Notes

- Tool, resource, and resource-template catalogs refreshed on 2026-12-01
  from the registered server's MCP list methods.
- Transport: stdio
- Server command: .\.venv\Scripts\python.exe -m controldesk_mcp
