"""
agent_builder — Meta-agent that creates and updates other agents on disk.
Receives a task object from the Orchestrator and produces real files.
"""

import json
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from agents.base_agent import BaseAgent


class AgentBuilderAgent(BaseAgent):

    NAME        = "agent_builder"
    DESCRIPTION = "Scaffolds new agents and updates existing ones based on task objects."
    VERSION     = "1.0.0"
    TOOLS       = ["write_file", "registry_write"]
    TRIGGER     = "manual"

    AGENTS_DIR  = Path("agents")

    def _execute(self, task: dict) -> Any:
        self.validate_payload(task, ["action", "agent_name", "description"])

        action = task["action"]
        name   = task["agent_name"]

        if action == "create":
            return self._create_agent(task)
        elif action == "update":
            return self._update_agent(task)
        elif action == "delete":
            return self._delete_agent(name)
        else:
            raise ValueError(f"Unknown action: '{action}'")

    # ── Create ──────────────────────────────────────────────────────────────────

    def _create_agent(self, task: dict) -> dict:
        name      = task["agent_name"]
        agent_dir = self.AGENTS_DIR / name
        agent_dir.mkdir(parents=True, exist_ok=True)

        class_name = self._class_name(name)

        self._write_agent_py(agent_dir, name, class_name, task)
        self._write_spec_md(agent_dir, name, class_name, task)
        self._write_config_json(agent_dir, name, task)
        (agent_dir / "__init__.py").write_text("")

        entry = self._registry_entry(name, task, version="1.0.0", status="draft")
        self.use_tool("registry_write", entry=entry)

        return {
            "created": name,
            "path":    str(agent_dir),
            "version": "1.0.0",
            "status":  "draft",
            "note":    f"Implement _execute() in {agent_dir}/agent.py then set status=active",
        }

    # ── Update ──────────────────────────────────────────────────────────────────

    def _update_agent(self, task: dict) -> dict:
        name      = task["agent_name"]
        agent_dir = self.AGENTS_DIR / name

        if not agent_dir.exists():
            raise FileNotFoundError(
                f"Cannot update '{name}': directory not found. Create it first."
            )

        # Load existing config to compute version bump
        config_path = agent_dir / "config.json"
        old_config  = json.loads(config_path.read_text()) if config_path.exists() else {}
        new_version = self._bump_version(
            old_version   = old_config.get("version", "1.0.0"),
            old_tools     = set(old_config.get("tools", [])),
            new_tools     = set(task.get("tools", [])),
            description_changed = (
                old_config.get("notes", "") != task.get("description", "")
            ),
        )

        class_name = self._class_name(name)
        self._write_agent_py(agent_dir, name, class_name, task, version=new_version)
        self._patch_spec_md(agent_dir, task, new_version)
        self._write_config_json(agent_dir, name, task, version=new_version)

        entry = self._registry_entry(name, task, version=new_version, status="draft")
        self.use_tool("registry_write", entry=entry)

        changes = []
        old_tools = set(old_config.get("tools", []))
        new_tools = set(task.get("tools", []))
        if new_tools - old_tools:
            changes.append(f"Added tools: {list(new_tools - old_tools)}")
        if old_tools - new_tools:
            changes.append(f"Removed tools: {list(old_tools - new_tools)}")

        return {
            "updated": name,
            "path":    str(agent_dir),
            "version": new_version,
            "changes": changes or ["description or config updated"],
        }

    # ── Delete ──────────────────────────────────────────────────────────────────

    def _delete_agent(self, name: str) -> dict:
        """Soft delete — sets status=inactive in registry, does not remove files."""
        reg   = self.use_tool("registry_read")
        entry = next((a for a in reg["agents"] if a["agent_name"] == name), None)
        if not entry:
            raise FileNotFoundError(f"Agent '{name}' not in registry.")
        entry["status"] = "inactive"
        self.use_tool("registry_write", entry=entry)
        return {"disabled": name, "note": "Files preserved. Status set to inactive."}

    # ── File writers ─────────────────────────────────────────────────────────────

    def _write_agent_py(
        self,
        agent_dir: Path,
        name: str,
        class_name: str,
        task: dict,
        version: str = "1.0.0",
    ):
        inputs  = task.get("inputs", [])
        outputs = task.get("outputs", [])
        tools   = task.get("tools", [])
        trigger = task.get("trigger", "manual")
        desc    = task["description"]

        code = f'''"""
{name} — {desc}
Auto-generated by AgentBuilderAgent v{self.VERSION}
"""

from agents.base_agent import BaseAgent
from typing import Any


class {class_name}(BaseAgent):

    NAME        = "{name}"
    DESCRIPTION = "{desc}"
    VERSION     = "{version}"
    TOOLS       = {json.dumps(tools)}
    TRIGGER     = "{trigger}"

    def _execute(self, payload: dict) -> Any:
        """
        Inputs expected : {inputs}
        Outputs expected: {outputs}
        """
        self.validate_payload(payload, {json.dumps(inputs[:1])})  # enforce first input

        # ── TODO: implement agent logic ──────────────────────────────────────
        # Example tool call:
        # result = self.use_tool("web_search", query=payload["topic"])

        raise NotImplementedError(
            f"Implement _execute() in {name}/agent.py"
        )
'''
        (agent_dir / "agent.py").write_text(code)

    def _write_spec_md(
        self,
        agent_dir: Path,
        name: str,
        class_name: str,
        task: dict,
        version: str = "1.0.0",
    ):
        inputs   = task.get("inputs", [])
        outputs  = task.get("outputs", [])
        tools    = task.get("tools", [])
        deps     = ", ".join(task.get("depends_on", [])) or "none"
        trigger  = task.get("trigger", "manual")

        spec = f"""# {class_name} — Spec

| Field       | Value                             |
|-------------|-----------------------------------|
| Name        | {name}                            |
| Version     | {version}                         |
| Status      | draft                             |
| Trigger     | {trigger}                         |
| Created     | {self.now()}                      |

## Purpose
{task["description"]}

## Inputs
{chr(10).join(f"- `{i}`" for i in inputs) or "- none defined"}

## Outputs
{chr(10).join(f"- `{o}`" for o in outputs) or "- none defined"}

## Tools used
{chr(10).join(f"- `{t}`" for t in tools) or "- none"}

## Dependencies
{deps}

## Example payload in
```json
{json.dumps({k: "<value>" for k in inputs}, indent=2)}
```

## Example payload out
```json
{json.dumps({k: "<value>" for k in outputs}, indent=2)}
```

---
*Auto-generated. Update this file as you implement the agent.*
"""
        (agent_dir / "spec.md").write_text(spec)

    def _patch_spec_md(self, agent_dir: Path, task: dict, new_version: str):
        """Patch only the version and updated date in an existing spec.md."""
        spec_path = agent_dir / "spec.md"
        if not spec_path.exists():
            class_name = self._class_name(task["agent_name"])
            self._write_spec_md(agent_dir, task["agent_name"], class_name, task, new_version)
            return
        content = spec_path.read_text()
        # Patch version line
        import re
        content = re.sub(r"\| Version\s+\|.*\|", f"| Version     | {new_version:<35}|", content)
        spec_path.write_text(content)

    def _write_config_json(
        self,
        agent_dir: Path,
        name: str,
        task: dict,
        version: str = "1.0.0",
    ):
        config = {
            "agent_name":       name,
            "version":          version,
            "enabled":          True,
            "next_agent":       "",
            "retry_on_failure": True,
            "max_retries":      2,
            "timeout_seconds":  60,
            "tools":            task.get("tools", []),
            "env_vars":         [],
            "notes":            task["description"],
        }
        (agent_dir / "config.json").write_text(json.dumps(config, indent=2))

    # ── Helpers ──────────────────────────────────────────────────────────────────

    def _class_name(self, agent_name: str) -> str:
        return "".join(w.title() for w in agent_name.split("_")) + "Agent"

    def _registry_entry(
        self, name: str, task: dict, version: str, status: str
    ) -> dict:
        return {
            "agent_name":  name,
            "description": task["description"],
            "status":      status,
            "version":     version,
            "tools":       task.get("tools", []),
            "trigger":     task.get("trigger", "manual"),
            "inputs":      task.get("inputs", []),
            "outputs":     task.get("outputs", []),
            "depends_on":  task.get("depends_on", []),
            "file_path":   f"agents/{name}/agent.py",
        }

    def _bump_version(
        self,
        old_version: str,
        old_tools: set,
        new_tools: set,
        description_changed: bool,
    ) -> str:
        parts = [int(x) for x in old_version.split(".")]
        while len(parts) < 3:
            parts.append(0)
        major, minor, patch = parts

        if description_changed and (old_tools != new_tools):
            major += 1; minor = 0; patch = 0          # major: purpose changed
        elif old_tools != new_tools:
            minor += 1; patch = 0                      # minor: tools changed
        else:
            patch += 1                                 # patch: config/description tweak

        return f"{major}.{minor}.{patch}"
