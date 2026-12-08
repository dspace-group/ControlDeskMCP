# Customer API Artifacts

Generated MCP API artifacts for the ControlDesk MCP server. Do not edit by hand.

## Update

From the repository root:

```
python scripts/generate_customer_api_docs.py
```

CI runs it with `--check` and fails when these files differ from the code.

The files show the complete API: every toolset (`CONTROLDESK_TOOLSETS=all`)
and output schemas (`MCP_OUTPUT_SCHEMAS=true`), as returned by the MCP list
methods. A client sees fewer tools with the default settings: only the
`core` toolset, without output schemas, and only read-only tools in
read-only mode. `controldesk_toolset_enable` is listed only for clients that
subscribe to tool-list changes, so it does not appear here.

## Generated Files

| File | Top-level field | Item count |
| --- | --- | ---: |
| tools_list.json | tools | 79 |
| resources_list.json | resources | 6 |
| resources_templates_list.json | resourceTemplates | 2 |
| prompts_list.json | prompts | 27 |
