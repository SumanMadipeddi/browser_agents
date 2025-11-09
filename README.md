# Browser Agents

Automated UI workflow agent powered by Model Context Protocol (MCP) and Playwright. The agent accepts a natural-language task, plans a set of browser actions, executes them, and saves evidence as screenshots.

## Installation
1. Clone or download this repository.
2. Create a virtual environment (examples below use `uv`, but `python -m venv` or `conda` works too):
   ```bash
   uv sync
   ```
   If you do not use `uv`, install the dependencies from `pyproject.toml` manually.
3. Provide credentials in a `.env` file located at the project root:
   ```ini
   ANTHROPIC_API_KEY=sk-your-key
   MCP_USE_ARTIFACTS_DIR=./screenshots  # Optional override for screenshot storage
   ```

## MCP Servers
This project relies on MCP servers
- `playwright`: launches the Playwright MCP server via `npx @playwright/mcp@latest`. The agent starts it with the `--extension` flag so you can use the official Playwright browser extension, which opens in your default browser for interactive debugging when required.

Add the extension using this https://github.com/microsoft/playwright-mcp/releases

```
This opens a page in your system’s default browser with instructions to add the extension; follow the prompts and allow the extension to run.

## Running the Agent
Execute the main script and supply the task you want automated:
```bash
uv run python main.py
```
When prompted, enter a task (e.g., “Create a new project in Linear named Demo”).

During execution the agent:
- Plans the steps it intends to perform.
- Interacts with live web apps through the Playwright MCP server.
- Captures screenshots for every significant UI transition.

Artifacts are saved under `screenshots/<task-slug>/<timestamp>/`, including a `summary.json` containing the recorded steps.

## Troubleshooting
- **Playwright MCP server fails to start:** ensure Node.js is installed and accessible via `npx`, and re-run `npx @playwright/mcp@latest --extension` to reinstall the extension if necessary.