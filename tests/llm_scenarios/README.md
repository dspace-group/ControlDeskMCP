# LLM scenarios

Natural-language scenarios for evaluating how well a model drives the tools
(right tool chosen, valid arguments, success). They are not collected by
pytest and have no runner yet; they are input for the planned model
evaluation harness.

Previously these lived, duplicated, in `tests/unit/__init__.py` and
`tests/unit/test_com_bridge/__init__.py`, where nothing used them.
