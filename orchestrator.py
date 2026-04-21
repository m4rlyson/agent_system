"""
orchestrator.py — Layer 2 Runtime Engine
-----------------------------------------
Receives directives (natural language or task objects), applies the
decision pipeline defined in AGENTS.md, and delegates execution to agents.

Usage:
    # Interactive mode (Telegram or CLI)
    python orchestrator.py

    # Single directive
    python orchestrator.py --directive "Create an agent that summarises Telegram messages daily"

    # Built-in commands
    python orchestrator.py --command "list agents"
    python orchestrator.py --command "status research_agent"
    python orchestrator.py --command "pipeline research_agent,presentation_agent,telegram_agent"
"""

import json
import argparse
import importlib
import os
import sys
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Optional

from dotenv import load_dotenv
import anthropic

# Load .env from the same directory as this file so keys are available
# whether orchestrator.py is run directly or imported by agent_telegram.py
load_dotenv(Path(__file__).parent / ".env")

# ── Config ─────────────────────────────────────────────────────────────────────
ANTHROPIC_KEY  = os.environ.get("ANTHROPIC_API_KEY", "")
MODEL          = "claude-sonnet-4-6"
REGISTRY_PATH  = Path("agents/registry.json")
AGENTS_DIR     = Path("agents")
client         = anthropic.Anthropic(api_key=ANTHROPIC_KEY)

# ── Registry helpers ────────────────────────────────────────────────────────────

def registry_load() -> dict:
    if not REGISTRY_PATH.exists():
        return {"schema_version": "1.0.0", "agents": []}
    return json.loads(REGISTRY_PATH.read_text())


def registry_save(data: dict):
    REGISTRY_PATH.write_text(json.dumps(data, indent=2))


def registry_get(agent_name: str) -> Optional[dict]:
    reg = registry_load()
    return next((a for a in reg["agents"] if a["agent_name"] == agent_name), None)


def registry_upsert(entry: dict):
    reg = registry_load()
    agents = reg["agents"]
    idx = next((i for i, a in enumerate(agents)
                if a["agent_name"] == entry["agent_name"]), None)
    if idx is not None:
        agents[idx] = {**agents[idx], **entry, "updated_at": now()}
    else:
        entry.setdefault("created_at", now())
        entry["updated_at"] = now()
        agents.append(entry)
    reg["agents"] = agents
    registry_save(reg)


def now() -> str:
    return datetime.now(timezone.utc).isoformat()


# ── Step 1: Parse directive → task object ──────────────────────────────────────

PARSE_SYSTEM = """
You are the Orchestrator of an agent factory system.
Parse the user's directive and return ONLY a valid JSON array of task objects.
No explanation, no markdown — just the JSON array.

Each task object must have:
{
  "action": "create | update | delete | list",
  "agent_name": "snake_case_name",
  "description": "one sentence",
  "inputs": ["field1", "field2"],
  "outputs": ["field1", "field2"],
  "tools": ["web_search", "create_presentation", "create_chart", "telegram_send", "read_file", "write_file", "registry_read", "registry_write"],
  "trigger": "manual | telegram | schedule | webhook | event",
  "depends_on": ["agent_name"] 
}

Available tools: web_search, create_presentation, create_chart, telegram_send,
read_file, write_file, registry_read, registry_write.

If the directive requires multiple agents, return multiple task objects.
Apply decomposition: one agent = one job. Split on "and" between distinct actions.
"""

def parse_directive(directive: str) -> list:
    """Use Claude to parse a natural language directive into task objects."""
    resp = client.messages.create(
        model=MODEL,
        max_tokens=2048,
        system=PARSE_SYSTEM,
        messages=[{"role": "user", "content": directive}],
    )
    raw = resp.content[0].text.strip()
    # Strip accidental markdown fences
    raw = raw.replace("```json", "").replace("```", "").strip()
    return json.loads(raw)


# ── Step 2: Resolve — create or update? ────────────────────────────────────────

def resolve(task: dict) -> dict:
    """Determine if this is a create or update operation."""
    existing = registry_get(task["agent_name"])
    if existing and task["action"] == "create":
        task["action"] = "update"
        task["_existing"] = existing
    return task


# ── Step 3: Sequence — build execution order ───────────────────────────────────

def sequence(tasks: list) -> list:
    """
    Topological sort based on depends_on.
    Agents with no dependencies come first.
    """
    ordered = []
    remaining = tasks.copy()
    resolved_names = set()

    max_iterations = len(tasks) * 2
    i = 0
    while remaining and i < max_iterations:
        for task in remaining[:]:
            deps = set(task.get("depends_on", []))
            if deps.issubset(resolved_names):
                ordered.append(task)
                resolved_names.add(task["agent_name"])
                remaining.remove(task)
        i += 1

    # Append any remaining (circular or unresolvable) at the end
    ordered.extend(remaining)
    return ordered


# ── Step 4: Delegate — run the agent_builder ───────────────────────────────────

def delegate(task: dict) -> dict:
    """Hand a task to the agent_builder agent for execution."""
    try:
        builder_module = importlib.import_module("agents.agent_builder.agent")
        builder_class  = getattr(builder_module, "AgentBuilderAgent")
        builder        = builder_class()
        result         = builder.run(task)
        return result
    except (ModuleNotFoundError, AttributeError):
        # Fallback: scaffold directly if agent_builder doesn't exist yet
        return _scaffold_agent(task)


def _scaffold_agent(task: dict) -> dict:
    """
    Bootstrap scaffolding — used when agent_builder itself doesn't exist.
    Generates agent.py, spec.md, and config.json from templates.
    """
    name       = task["agent_name"]
    class_name = "".join(w.title() for w in name.split("_")) + "Agent"
    agent_dir  = AGENTS_DIR / name
    agent_dir.mkdir(parents=True, exist_ok=True)

    # ── agent.py ────────────────────────────────────────────────────────────
    agent_code = f'''"""
{name} — {task["description"]}
Auto-scaffolded by orchestrator.py
"""

from agents.base_agent import BaseAgent
from typing import Any


class {class_name}(BaseAgent):

    NAME        = "{name}"
    DESCRIPTION = "{task["description"]}"
    VERSION     = "1.0.0"
    TOOLS       = {json.dumps(task.get("tools", []))}
    TRIGGER     = "{task.get("trigger", "manual")}"

    def _execute(self, payload: dict) -> Any:
        # TODO: implement agent logic
        # Inputs expected: {task.get("inputs", [])}
        # Outputs expected: {task.get("outputs", [])}
        raise NotImplementedError(
            "Implement _execute() in {name}/agent.py"
        )
'''
    (agent_dir / "agent.py").write_text(agent_code)
    (agent_dir / "__init__.py").write_text("")

    # ── spec.md ──────────────────────────────────────────────────────────────
    spec = f"""# {class_name} — Spec

| Field       | Value                        |
|-------------|------------------------------|
| Name        | {name}                       |
| Version     | 1.0.0                        |
| Status      | draft                        |
| Trigger     | {task.get("trigger", "manual")} |
| Created     | {now()}                      |

## Purpose
{task["description"]}

## Inputs
{chr(10).join(f"- {i}" for i in task.get("inputs", []))}

## Outputs
{chr(10).join(f"- {o}" for o in task.get("outputs", []))}

## Tools used
{chr(10).join(f"- {t}" for t in task.get("tools", []))}

## Dependencies
{", ".join(task.get("depends_on", [])) or "none"}
"""
    (agent_dir / "spec.md").write_text(spec)

    # ── config.json ──────────────────────────────────────────────────────────
    config = {
        "agent_name":       name,
        "version":          "1.0.0",
        "enabled":          True,
        "next_agent":       "",
        "retry_on_failure": True,
        "max_retries":      2,
        "timeout_seconds":  60,
        "tools":            task.get("tools", []),
        "env_vars":         [],
        "notes":            f"Auto-scaffolded. Implement _execute() before activating.",
    }
    (agent_dir / "config.json").write_text(json.dumps(config, indent=2))

    # ── registry ─────────────────────────────────────────────────────────────
    registry_entry = {
        "agent_name":  name,
        "description": task["description"],
        "status":      "draft",
        "version":     "1.0.0",
        "tools":       task.get("tools", []),
        "trigger":     task.get("trigger", "manual"),
        "inputs":      task.get("inputs", []),
        "outputs":     task.get("outputs", []),
        "depends_on":  task.get("depends_on", []),
        "file_path":   f"agents/{name}/agent.py",
    }
    registry_upsert(registry_entry)

    return {
        "from":      "orchestrator",
        "to":        "directive",
        "payload":   {"created": name, "path": str(agent_dir), "status": "draft"},
        "status":    "success",
        "timestamp": now(),
    }


# ── Step 5: Report ──────────────────────────────────────────────────────────────

def report(results: list) -> str:
    """Format orchestration results for the user."""
    lines = []
    for r in results:
        p = r.get("payload", {})
        if r["status"] == "success":
            if "created" in p:
                lines.append(f"✅ Created: {p['created']} → {p.get('path', '')}")
            elif "updated" in p:
                lines.append(f"🔄 Updated: {p['updated']} → v{p.get('version', '?')}")
            else:
                lines.append(f"✅ {p}")
        else:
            lines.append(f"❌ Error from {r.get('from', '?')}: {p.get('error', r)}")
    return "\n".join(lines)


# ── Built-in commands ───────────────────────────────────────────────────────────

def run_command(command: str) -> str:
    parts = command.strip().split()
    cmd   = parts[0].lower()

    if cmd == "list":
        reg = registry_load()
        if not reg["agents"]:
            return "No agents registered yet."
        lines = [f"{'NAME':<30} {'STATUS':<10} {'VERSION':<8} {'TRIGGER'}"]
        lines.append("─" * 65)
        for a in reg["agents"]:
            lines.append(
                f"{a['agent_name']:<30} {a['status']:<10} "
                f"{a['version']:<8} {a['trigger']}"
            )
        return "\n".join(lines)

    elif cmd == "status" and len(parts) > 1:
        agent = registry_get(parts[1])
        if not agent:
            return f"Agent '{parts[1]}' not found in registry."
        return json.dumps(agent, indent=2)

    elif cmd == "disable" and len(parts) > 1:
        entry = registry_get(parts[1])
        if not entry:
            return f"Agent '{parts[1]}' not found."
        entry["status"] = "inactive"
        registry_upsert(entry)
        return f"Agent '{parts[1]}' disabled."

    elif cmd == "pipeline" and len(parts) > 1:
        agent_names = [n.strip() for n in parts[1].split(",")]
        return run_pipeline(agent_names, payload={})

    elif cmd == "rebuild" and len(parts) > 1:
        entry = registry_get(parts[1])
        if not entry:
            return f"Agent '{parts[1]}' not found."
        result = _scaffold_agent(entry)
        return f"Rebuilt '{parts[1]}' → {result['payload'].get('path', '')}"

    return f"Unknown command: '{command}'. Try: list, status <name>, disable <name>, pipeline <n1,n2>, rebuild <name>"


# ── Pipeline runner ─────────────────────────────────────────────────────────────

def run_pipeline(agent_names: list[str], payload: dict) -> str:
    """Run a list of agents in sequence, piping output to the next input."""
    current_payload = payload
    results = []

    for name in agent_names:
        entry = registry_get(name)
        if not entry:
            return f"❌ Agent '{name}' not found in registry."
        if entry["status"] != "active":
            return f"❌ Agent '{name}' is not active (status={entry['status']})."

        try:
            module      = importlib.import_module(f"agents.{name}.agent")
            class_name  = "".join(w.title() for w in name.split("_")) + "Agent"
            agent_class = getattr(module, class_name)
            config      = json.loads((AGENTS_DIR / name / "config.json").read_text())
            agent       = agent_class(config=config)
            result      = agent.run(current_payload)
            results.append(result)

            if result["status"] == "error":
                return f"❌ Pipeline stopped at '{name}': {result['payload'].get('error')}"

            current_payload = result["payload"]
        except Exception as e:
            return f"❌ Failed to load or run '{name}': {e}"

    return f"✅ Pipeline complete.\n" + "\n".join(
        f"  {r['from']} → {r['status']}" for r in results
    )


# ── Main orchestration flow ─────────────────────────────────────────────────────

def orchestrate(directive: str) -> str:
    """Full 6-step pipeline: parse → resolve → decompose → sequence → delegate → report."""
    print(f"\n📥 Directive: {directive}\n")

    # 1. Parse
    print("🔍 Parsing directive...")
    tasks = parse_directive(directive)
    print(f"   → {len(tasks)} task(s) identified")

    # 2. Resolve
    tasks = [resolve(t) for t in tasks]

    # 3+4. Decompose + Sequence
    tasks = sequence(tasks)
    print(f"   → Execution order: {[t['agent_name'] for t in tasks]}")

    # 5. Delegate
    results = []
    for task in tasks:
        print(f"🔧 {'Creating' if task['action'] == 'create' else 'Updating'}: {task['agent_name']}...")
        result = delegate(task)
        results.append(result)
        if result["status"] == "error":
            print(f"   ❌ Error: {result['payload'].get('error')}")
            break
        else:
            print(f"   ✅ Done")

    # 6. Report
    output = report(results)
    print(f"\n📋 Result:\n{output}\n")
    return output


# ── CLI entry point ─────────────────────────────────────────────────────────────

def main():
    parser = argparse.ArgumentParser(description="Agent Orchestrator")
    parser.add_argument("--directive", type=str, help="Natural language directive")
    parser.add_argument("--command",   type=str, help="Built-in command (list, status, pipeline...)")
    args = parser.parse_args()

    if args.command:
        print(run_command(args.command))
    elif args.directive:
        orchestrate(args.directive)
    else:
        # Interactive mode
        print("🤖 Orchestrator ready. Type a directive or command (Ctrl+C to exit).\n")
        print("   Commands: list, status <name>, disable <name>, pipeline <n1,n2>, rebuild <name>")
        print("   Directives: natural language, e.g. 'Create an agent that...')\n")
        while True:
            try:
                user_input = input("→ ").strip()
                if not user_input:
                    continue
                # Detect command vs directive
                first_word = user_input.split()[0].lower()
                if first_word in ("list", "status", "disable", "pipeline", "rebuild"):
                    print(run_command(user_input))
                else:
                    orchestrate(user_input)
            except KeyboardInterrupt:
                print("\n\nBye.")
                sys.exit(0)


if __name__ == "__main__":
    main()
