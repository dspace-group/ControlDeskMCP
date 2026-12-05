# Copilot instructions for ControlDesk MCP

## Phased development and commits

Split work into small, reviewable phases. Each phase addresses one concern (for
example, one COM domain, one safety guard, or one contract change) and contains
its code and the tests that would fail without it.

For each phase:

1. Inspect `git status` and `git --no-pager log --oneline -5` first. The worktree
   may contain intentionally uncommitted local documents; never stage, revert,
   or discard changes that are not part of the phase.
2. Stage files explicitly by path (`git add <path>` or `git add -p`). Do not use
   `git add -A` or `git add .`.
3. Validate the staged snapshot, not the worktree, when other changes remain
   unstaged:

   ```powershell
   $ErrorActionPreference = 'Stop'
   $repo = (git rev-parse --show-toplevel) -replace '/', '\'
   $py = Join-Path $repo '.venv\Scripts\python.exe'
   $snap = Join-Path $env:TEMP ("cdmcp-snap-" + [guid]::NewGuid().ToString('N'))
   New-Item -ItemType Directory -Path $snap | Out-Null
   try {
       git checkout-index -a --prefix="$snap\"
       if ($LASTEXITCODE -ne 0) { throw 'git checkout-index failed' }
       Push-Location $snap
       try {
           Remove-Item Env:\CONTROLDESK_VERSION -ErrorAction SilentlyContinue
           $module = & $py -c "import controldesk_mcp; print(controldesk_mcp.__file__)"
           if (-not $module.StartsWith($snap)) { throw "Imports resolve outside the snapshot: $module" }
           & $py -m pytest tests -m 'not integration' -q --tb=short -o log_cli=false -p no:cacheprovider
           if ($LASTEXITCODE -ne 0) { throw "Snapshot tests failed: $LASTEXITCODE" }
       } finally {
           Pop-Location
       }
   } finally {
       Remove-Item -LiteralPath $snap -Recurse -Force
   }
   ```
4. When the worktree contains only the phase, run the standard checks instead:

   ```powershell
   Remove-Item Env:\CONTROLDESK_VERSION -ErrorAction SilentlyContinue
   uv run --no-sync pytest tests -m 'not integration' -q --tb=short -o log_cli=false -p no:cacheprovider
   uv run --no-sync ruff check controldesk_mcp tests
   uv run --no-sync ruff format --check controldesk_mcp tests
   uv run --no-sync python scripts/generate_customer_api_docs.py --check
   git diff --cached --check
   ```

   The offline tests include the layer check, the tool-decorator validator,
   the tool-description and prompt contracts, the `tools/list` size budget,
   and the error-code docs check.

   Clear `CONTROLDESK_VERSION` only for the test process; a machine-level value
   makes the default-version settings test fail.
5. Commit with a Conventional Commit subject (`fix:`, `feat:`, `test:`,
   `refactor:`, `docs:`) and record the commit ID and test count in the phase
   notes. Do not push unless explicitly requested.

## MCP tool contracts

- All tools are registered at startup; a tool's `MetaInfo` domain decides
  its toolset (`controldesk_mcp/config/toolsets.py`), and only enabled
  toolsets are listed. Changing a tool's name, description, input model, or
  output model changes the public contract; cover it with MCP wire tests in
  both supported protocol modes (`tests/test_protocol_layer.py`) and
  regenerate `docs/customer-api` with
  `python scripts/generate_customer_api_docs.py`.
- Descriptions follow the template that
  `tests/unit/test_server/test_tool_contract.py` enforces; name other tools
  in full (`controldesk_x` with action='y'), never in call syntax. If a
  description grows, the `tools/list` budget test may need a deliberate
  update.
- `read_only=True` annotations matter: read-only mode and the flat-argument
  tolerance rely on them. Only tools that never change ControlDesk state may
  carry it; `_query` and `_list` tools must.
- Tool input models inherit the shared `ToolInput` configuration that forbids
  unknown fields.
- Errors are `ErrorEnvelope` results with a machine-readable code and an
  explicit `retryable` flag. When a COM mutation may have taken effect before a
  failure, return a non-retryable unknown-outcome error rather than a
  retryable one.
- Annotations are hints, not authorization. Mutating tools must not claim to be
  idempotent or non-destructive without evidence.

## Live ControlDesk testing

Offline tests (`-m 'not integration'`) are the CI gate. Live checks need a
running ControlDesk and are run manually with
[`controldesk-live-validation.prompt.md`](prompts/controldesk-live-validation.prompt.md).
The machine may be shared: attach with `attach_only=true` and
`make_visible=false`, and obtain explicit approval for each state-changing
action. Never implicitly save, discard, close, launch, or switch a project.
