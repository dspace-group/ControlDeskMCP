# Customer API Artifacts

This folder contains generated MCP API artifacts for the ControlDesk MCP server.

## Update

Run the updater from the repository root:

``` powershell
./scripts/update-customer-api-docs.ps1
```

The script exports the MCP schema surfaces over stdio transport using:

``` powershell
python -m controldesk_mcp
```

## Generated Files

| File | Top-level field | Item count |
| --- | --- | ---: |
| tools_list.json | tools | 93 |
| resources_list.json | resources | 5 |
| resources_templates_list.json | resourceTemplates | 2 |
| prompts_list.json | prompts | 27 |

## Notes

- Generated at: 2026-11-28T18:10:59+05:30
- Source: the registered server's MCP SDK list methods
- Transport: stdio
- Server command: python -m controldesk_mcp
