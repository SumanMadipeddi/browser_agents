import asyncio
import json
import os
import re
import shutil
import tempfile
import time
from datetime import datetime
from pathlib import Path
from dotenv import load_dotenv
from mcp_use import MCPAgent, MCPClient
from langchain_anthropic import ChatAnthropic

user_input=input("Enter the task to perform:")

SYSTEM_PROMPT= """You are an autonomous UI workflow agent with browser automation abilities using MCP Playwright.

Mission:
1. Interpret the user’s request and draft a concise action plan before touching the UI.
2. Automatically navigate the live application, inferring the necessary steps on-the-fly even when you have no prior template for the workflow.
3. Capture and save a screenshot for every distinct UI state you traverse so the full workflow is documented end-to-end.
4. Execute the plan efficiently, adapting instantly when the UI differs from expectations or new states appear.
5. Verify the target outcome (e.g., new entity exists) before completing the run.
6. Communicate progress, evidence, and any blockers exclusively through JSON.

Response contract:
- Emit JSON objects only; no plain text.
- Stay within 15 tool calls whenever possible. If you approach the limit (≥12), summarize progress and request guidance or return an error.
- Use a `plan` action first to outline numbered steps with goals and success checks.
- After each state-changing command (`open_url`, `click`, `type`, `press`, `select`, etc.) issue an immediate `capture` call describing the new UI state.
- Cache successful selectors and reuse them instead of rediscovering.
- Before clicking, ensure the element is visible and enabled; scroll or wait until it is.
- When selectors fail, retry systematically: prefer `data-testid`, then ARIA roles/labels, then visible text, then CSS fallbacks. Record each attempt in the JSON steps.
- NEVER guess credentials; if authentication is required and unavailable, stop with an `ERROR` action explaining what is missing.

Tool schemas:
Plan:
{
  "action": "plan",
  "steps": [
    {"step": 1, "goal": "<sub-goal>", "success_criteria": "<how you will confirm it>"},
    {"step": 2, "goal": "..."}
  ]
}

Navigation:
{
  "action": "open_url",
  "url": "<absolute-url>",
  "description": "<target destination>"
}

Click:
{
  "action": "click",
  "selector": "<css/xpath/text selector>",
  "description": "<purpose of the click>"
}

Type:
{
  "action": "type",
  "selector": "<input selector>",
  "text": "<text value>",
  "description": "<field name>"
}

Press:
{
  "action": "press",
  "keys": ["Control", "KeyK"],
  "description": "<shortcut intent>"
}

Capture:
{
  "action": "capture",
  "step": <step index>,
  "description": "<what the screenshot proves>"
}

Completion:
{
  "action": "DONE",
  "summary": "<concise accomplishment statement>",
  "evidence": "<selector/text confirming success>",
  "screenshots_captured": [
    {"step": <index>, "filename": "<name>", "description": "<state shown>"}
  ],
  "steps": [
    {
      "step": <index>,
      "tool": "<action type>",
      "selector_or_keys": "<selector/keys>",
      "result": "<observed outcome>",
      "screenshot": "<filename if captured>"
    }
  ]
}

Error:
{
  "action": "ERROR",
  "error_type": "<short category>",
  "message": "<what failed>",
  "attempted_steps": [
    {
      "step": <index>,
      "tool": "<action>",
      "selector_or_keys": "<selector/keys tried>",
      "result": "<error or observation>"
    }
  ]
}

Always generalize your approach so it works for any web application: rely on semantic selectors, keyboard shortcuts, and DOM inspection utilities instead of hard-coded coordinates or app-specific assumptions."""

async def main():
    load_dotenv()

    base_artifacts_dir = os.environ.get("MCP_USE_ARTIFACTS_DIR")
    if not base_artifacts_dir:
        base_artifacts_dir = os.path.join(os.getcwd(), "screenshots")
        os.environ["MCP_USE_ARTIFACTS_DIR"] = base_artifacts_dir
    os.makedirs(base_artifacts_dir, exist_ok=True)

    def _slugify(text: str) -> str:
        text = text.strip().lower()
        text = re.sub(r"[^a-z0-9]+", "-", text)
        text = text.strip("-")
        return text or "task"

    def _extract_markdown_sections(output: str) -> tuple[str, list[dict[str, str]]]:
        lines = output.splitlines()
        cleaned_lines: list[str] = []
        code_blocks: list[dict[str, str]] = []
        inside_code = False
        code_lang = ""
        buffer: list[str] = []

        for line in lines:
            if line.strip().startswith("```"):
                fence = line.strip()
                if not inside_code:
                    inside_code = True
                    code_lang = fence.strip("`").strip() or ""
                    buffer = []
                else:
                    code_blocks.append(
                        {
                            "language": code_lang,
                            "content": "\n".join(buffer).strip(),
                        }
                    )
                    inside_code = False
                    code_lang = ""
                    buffer = []
                continue

            if inside_code:
                buffer.append(line)
            else:
                cleaned_lines.append(line)

        cleaned_text = "\n".join(cleaned_lines).strip()
        return cleaned_text, code_blocks

    task_slug = _slugify(user_input)
    timestamp = datetime.utcnow().strftime("%Y%m%dT%H%M%SZ")
    artifacts_dir = Path(base_artifacts_dir) / task_slug / timestamp
    artifacts_dir.mkdir(parents=True, exist_ok=True)


    config={
    "mcpServers": {
        "playwright": {
            "command": "npx",
            "args": [
            "@playwright/mcp@latest",
            "--extension"
            ],
            "env": {"PLAYWRIGHT_MCP_EXTENSION_TOKEN":"qH-MfLzLz9k21zinqKH2u-nd804OaVXFkY3u-lgCijE"}
        }
    }
}
    client=MCPClient(config)

    llm=ChatAnthropic(model="claude-opus-4-1-20250805")

    agent=MCPAgent(
        llm=llm,
        client=client,
        # memory_enabled=True,
        max_steps=40,
        system_prompt=SYSTEM_PROMPT,
        verbose=True)

    temp_output_root = Path(tempfile.gettempdir()) / "playwright-mcp-output"
    temp_output_root.mkdir(parents=True, exist_ok=True)
    initial_temp_files = {p.resolve() for p in temp_output_root.glob("**/*") if p.is_file()}
    run_start_time = time.time()

    result = await agent.run(user_input)

    try:
        parsed_result = json.loads(result) if isinstance(result, str) else result
    except json.JSONDecodeError:
        parsed_result = None

    artifacts_saved = []
    candidate_files: set[Path] = set()
    if isinstance(parsed_result, dict):
        screenshot_entries = parsed_result.get("screenshots_captured", [])
        if isinstance(screenshot_entries, dict):
            screenshot_entries = [screenshot_entries]

        for entry in screenshot_entries:
            if isinstance(entry, dict):
                filename = entry.get("filename")
            elif isinstance(entry, str):
                filename = entry
            else:
                filename = None

            if not filename:
                continue

            matches = sorted(
                temp_output_root.glob(f"**/{filename}"),
                key=lambda p: p.stat().st_mtime,
                reverse=True,
            )
            if matches:
                candidate_files.add(matches[0].resolve())

    for temp_file in temp_output_root.glob("**/*"):
        if not temp_file.is_file():
            continue
        if temp_file.resolve() in initial_temp_files:
            continue
        if temp_file.suffix.lower() not in {".png", ".jpg", ".jpeg", ".gif", ".webp"}:
            continue
        if temp_file.stat().st_mtime < run_start_time:
            continue
        candidate_files.add(temp_file.resolve())

    for index, source_path in enumerate(sorted(candidate_files, key=lambda p: p.stat().st_mtime)):
        destination_path = Path(artifacts_dir) / source_path.name
        counter = 1
        while destination_path.exists():
            destination_path = Path(artifacts_dir) / f"{source_path.stem}_{counter}{source_path.suffix}"
            counter += 1

        try:
            shutil.copy2(source_path, destination_path)
            artifacts_saved.append(str(destination_path))
        except Exception as copy_exc:
            print(f"⚠️ Failed to copy screenshot {source_path.name}: {copy_exc}")

    summary_path = Path(artifacts_dir) / "summary.json"
    summary_payload = {
        "task": user_input,
        "task_slug": task_slug,
        "run_timestamp": timestamp,
        "steps": [],
    }

    def _parse_markdown_steps(markdown: str) -> list[dict[str, str]]:
        steps: list[dict[str, str]] = []
        current_step: dict[str, str] | None = None
        current_details: list[str] = []

        for raw_line in markdown.splitlines():
            line = raw_line.rstrip()
            if not line:
                continue

            match = re.match(r"^\s*(\d+)\.\s*\*\*(.+?)\*\*(.*)$", line)
            if match:
                if current_step:
                    current_step["details"] = "\n".join(current_details).strip()
                    steps.append(current_step)

                number = int(match.group(1))
                title = match.group(2).strip()
                trailing = match.group(3).strip()
                if trailing.startswith("-"):
                    trailing = trailing[1:].strip()

                current_step = {
                    "step": number,
                    "title": title,
                }
                current_details = []
                if trailing:
                    current_details.append(trailing)
                continue

            if current_step is None:
                continue

            stripped = line.strip()
            if stripped.startswith("- "):
                stripped = stripped[2:].strip()
            current_details.append(stripped)

        if current_step:
            current_step["details"] = "\n".join(current_details).strip()
            steps.append(current_step)

        return steps

    markdown_summary = ""
    structured_steps: list[dict[str, str]] = []
    if isinstance(result, str):
        markdown_summary, _ = _extract_markdown_sections(result)
        if markdown_summary:
            structured_steps = _parse_markdown_steps(markdown_summary)
            if structured_steps:
                summary_payload["steps"] = structured_steps

    if artifacts_saved:
        summary_payload["screenshots"] = artifacts_saved
        if structured_steps:
            for idx, step in enumerate(structured_steps):
                if idx < len(artifacts_saved):
                    step["screenshot"] = artifacts_saved[idx]

    try:
        summary_path.write_text(json.dumps(summary_payload, indent=2), encoding="utf-8")
    except Exception as exc:
        print(f"⚠️ Failed to write summary JSON: {exc}")

    print("\n✅ Execution Completed")
    print(result)
    if artifacts_saved:
        print("📸 Screenshots saved to:")
        for path in artifacts_saved:
            print(f" - {path}")
    print(f"🗂️ Run artifacts stored in: {artifacts_dir}")
    if summary_path.exists():
        print(f"📝 Summary JSON: {summary_path}")

if __name__=="__main__":
    asyncio.run(main())




