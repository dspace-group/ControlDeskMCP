"""Load the versioned workflow prompt templates bundled with the server."""

from importlib.resources import files
from string import Template


def load_workflow_template(name: str) -> Template:
    path = files("controldesk_mcp.prompts").joinpath("templates", "v1", f"{name}.md")
    return Template(path.read_text(encoding="utf-8").removesuffix("\n"))
