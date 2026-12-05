"""Generate docs/customer-api/*.json from the server, or check that they are current.

The files document the complete API: every toolset, with output schemas,
as the MCP list methods return it. They are built in-process, so no
ControlDesk, MCP Inspector or Windows is needed, and local settings
(CONTROLDESK_TOOLSETS, CONTROLDESK_READ_ONLY, MCP_OUTPUT_SCHEMAS) do not
change the result.

    python scripts/generate_customer_api_docs.py          # write the files
    python scripts/generate_customer_api_docs.py --check  # exit 1 if they differ
"""

from __future__ import annotations

import argparse
import asyncio
import json
import sys
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[1]
OUTPUT_DIR = ROOT / "docs" / "customer-api"

# File name -> (top-level field, Client method).
FILES = {
    "tools_list.json": ("tools", "list_tools"),
    "resources_list.json": ("resources", "list_resources"),
    "resources_templates_list.json": ("resourceTemplates", "list_resource_templates"),
    "prompts_list.json": ("prompts", "list_prompts"),
}

README = """# Customer API Artifacts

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
{rows}
"""


def _render() -> dict[str, str]:
    """Return file name -> content for every generated file."""
    sys.path.insert(0, str(ROOT))
    from mcp import Client

    import controldesk_mcp.server.registry  # noqa: F401  (registers tools, resources and prompts)
    from controldesk_mcp.config.toolsets import ALL_TOOLSETS
    from controldesk_mcp.server.app import mcp

    mcp.toolsets = ALL_TOOLSETS
    mcp.read_only = False
    mcp.output_schemas = True

    async def collect() -> dict[str, list[dict[str, Any]]]:
        async with Client(mcp) as client:
            documents = {}
            for file_name, (field, method) in FILES.items():
                result = await getattr(client, method)()
                dumped = result.model_dump(mode="json", by_alias=True, exclude_none=True)
                documents[file_name] = dumped[field]
            return documents

    documents = asyncio.run(collect())
    contents = {
        name: json.dumps({FILES[name][0]: items}, indent=2, ensure_ascii=False) + "\n"
        for name, items in documents.items()
    }
    rows = "\n".join(f"| {name} | {FILES[name][0]} | {len(items)} |" for name, items in documents.items())
    contents["README.md"] = README.format(rows=rows)
    return contents


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--check", action="store_true", help="Exit 1 if the committed files differ.")
    args = parser.parse_args()

    contents = _render()
    if args.check:
        stale = [
            name
            for name, text in contents.items()
            if not (OUTPUT_DIR / name).exists() or (OUTPUT_DIR / name).read_text(encoding="utf-8") != text
        ]
        if stale:
            print(f"docs/customer-api is out of date: {', '.join(stale)}", file=sys.stderr)  # noqa: T201
            print("Run: python scripts/generate_customer_api_docs.py", file=sys.stderr)  # noqa: T201
            return 1
        print("docs/customer-api is up to date.")  # noqa: T201
        return 0

    OUTPUT_DIR.mkdir(parents=True, exist_ok=True)
    for name, text in contents.items():
        (OUTPUT_DIR / name).write_text(text, encoding="utf-8", newline="\n")
        print(f"wrote {(OUTPUT_DIR / name).relative_to(ROOT)}")  # noqa: T201
    return 0


if __name__ == "__main__":
    sys.exit(main())
