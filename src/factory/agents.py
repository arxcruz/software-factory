"""Agent adapters. Adding an agent = adding one class
here; the runner only uses the Adapter interface.

An adapter turns (prompt, permissions, session) into a command and reads
the command's output. It declares what it can enforce, so the runner can
refuse a stage instead of assuming another agent's features.
"""
import json
import os
import re
from pathlib import Path


class Adapter:
    name = ""
    capabilities = frozenset()  # of: "read_only", "edit_files", "resume", "stream"

    def environment(self, env, scratch, *, permissions, read_dirs=()):
        """The environment for a run; may write per-run config into scratch."""
        return env

    def command(self, env, prompt, *, permissions, session=None, read_dirs=()):
        raise NotImplementedError

    def parse(self, lines):
        """Return {ok, text, session, error} from the output lines."""
        raise NotImplementedError

    def activity(self, lines):
        """What the agent said and did, as short lines for the board."""
        return []

    def model(self, env):
        """The model a run will use, as far as the profile says."""
        return env.get("FACTORY_MODEL") or ""

    def context_size(self, lines):
        """Tokens the conversation held at its last step (0 if unknown)."""
        return 0


class Claude(Adapter):
    name = "claude"
    capabilities = frozenset({"read_only", "edit_files", "resume", "stream"})

    @staticmethod
    def model(env):
        """The profile's model: FACTORY_MODEL, else what the owner chose in
        that Claude configuration. Runs ignore the settings file (for its
        permissions), which would otherwise silently drop this choice too."""
        if env.get("FACTORY_MODEL"):
            return env["FACTORY_MODEL"]
        home = Path(env.get("HOME") or Path.home())
        folder = Path(env.get("CLAUDE_CONFIG_DIR") or home / ".claude")
        try:
            settings = json.loads((folder / "settings.json").read_text())
            return env.get("ANTHROPIC_MODEL") or (settings.get("env") or {}).get(
                "ANTHROPIC_MODEL") or settings.get("model") or ""
        except (OSError, ValueError, AttributeError):
            return env.get("ANTHROPIC_MODEL") or ""

    def command(self, env, prompt, *, permissions, session=None, read_dirs=()):
        if read_dirs and permissions != "read_only":
            raise ValueError("extra folders are only for read-only runs")
        tools = {"read_only": "Read,Grep,Glob",
                 "edit_files": "Read,Grep,Glob,Edit,Write"}.get(permissions)
        if not tools:
            raise ValueError(f"claude: no mapping for permissions '{permissions}'")
        cmd = [env.get("CLAUDE_BIN") or "claude", "-p", prompt,
               "--output-format", "stream-json", "--verbose",
               # No shell, no writes, no MCP, no inherited allow rules.
               # --restricted confines the file tools to the working directory.
               "--restricted", "--strict-mcp-config", "--setting-sources", "",
               "--tools", tools, "--allowedTools", tools]
        if permissions == "edit_files":
            cmd += ["--permission-mode", "acceptEdits"]
        if self.model(env):
            cmd += ["--model", self.model(env)]
        if session:
            cmd += ["--resume", session]
        for folder in read_dirs:
            cmd += ["--add-dir", str(folder)]
        return cmd

    def context_size(self, lines):
        size = 0
        for line in lines:
            try:
                event = json.loads(line)
                use = event["message"]["usage"] if event.get("type") == "assistant" else None
                if use:
                    size = sum(use.get(k) or 0 for k in
                               ("input_tokens", "cache_read_input_tokens",
                                "cache_creation_input_tokens"))
            except (ValueError, KeyError, TypeError, AttributeError):
                continue
        return size

    def activity(self, lines):
        out = []
        for line in lines:
            try:
                event = json.loads(line)
                blocks = event["message"]["content"] if event.get("type") == "assistant" else []
            except (ValueError, KeyError, TypeError, AttributeError):
                continue
            for block in blocks:
                if block.get("type") == "text" and block.get("text", "").strip():
                    out.append(block["text"].strip())
                elif block.get("type") == "tool_use":
                    args = block.get("input") or {}
                    target = args.get("file_path") or args.get("pattern") or args.get("path") or ""
                    out.append(f"{block.get('name')} {target}".strip())
        return out

    def parse(self, lines):
        out = {"ok": False, "text": "", "session": None,
               "error": "the agent produced no result"}
        for line in lines:
            try:
                event = json.loads(line)
            except ValueError:
                continue
            if not isinstance(event, dict) or event.get("type") != "result":
                continue
            text = event.get("result") or ""
            failed = bool(event.get("is_error")) or not text.strip()
            out = {"ok": not failed, "text": text,
                   "session": event.get("session_id"),
                   "error": (text or event.get("subtype") or "empty result") if failed else ""}
        return out


class OpenCode(Adapter):
    """opencode 2.x. It allows everything by default and obeys config files
    found in the working directory, so each run gets a private config and
    project config is switched off (checked live: without the switch, a
    repo's own config gave the agent a shell and ran its plugin)."""

    name = "opencode"
    capabilities = frozenset({"read_only", "edit_files", "resume", "stream"})

    def rules(self, permissions, read_dirs):
        if permissions not in ("read_only", "edit_files"):
            raise ValueError(f"opencode: no mapping for permissions '{permissions}'")
        if read_dirs and permissions != "read_only":
            raise ValueError("extra folders are only for read-only runs")
        rule = lambda action, resource, effect: {"action": action, "resource": resource,
                                                 "effect": effect}
        rules = [rule("*", "*", "deny")]  # later rules win
        rules += [rule(a, "*", "allow") for a in ("read", "glob", "grep")]
        if permissions == "edit_files":
            rules.append(rule("edit", "*", "allow"))
            rules += [rule("edit", p, "deny") for p in (".git", ".git/*", "*/.git", "*/.git/*")]
        rules += [rule("read", p, "deny") for p in ("*.env", "*.env.*")]
        rules.append(rule("external_directory", "*", "deny"))
        rules += [rule("external_directory", f"{Path(d).resolve()}/*", "allow") for d in read_dirs]
        return rules

    @staticmethod
    def provider(env, name):
        """The owner's definition of one provider, from their own config
        (never from a repository). None for built-in providers."""
        home = Path(env.get("HOME") or Path.home())
        found = None
        for relative in (".config/opencode/config.json", ".config/opencode/opencode.json",
                         ".config/opencode/opencode.jsonc", ".opencode/opencode.json"):
            try:
                text = (home / relative).read_text()
                text = re.sub(r"(?m)^\s*//.*$", "", text)       # jsonc comment lines
                data = json.loads(re.sub(r",(\s*[}\]])", r"\1", text))  # trailing commas
            except (OSError, ValueError):
                continue
            for key in ("provider", "providers"):
                if name in (data.get(key) or {}):
                    found = (key, data[key][name])
        return found

    def environment(self, env, scratch, *, permissions, read_dirs=()):
        model = env.get("FACTORY_MODEL") or ""
        if "/" not in model:
            # without one opencode picks a provider itself, perhaps another account
            raise ValueError("an opencode profile must set FACTORY_MODEL=provider/model")
        # Outside the job folder: provider settings may hold keys, and agents
        # can read their job folder.
        base = Path(env.get("FACTORY_RUN_CACHE")
                    or Path(env.get("HOME") or Path.home()) / ".cache/software-factory")
        tag = re.sub(r"[^\w.-]+", "_", str(Path(scratch).resolve()))[-120:]
        folder = base / "agents" / tag / permissions / "opencode"
        folder.mkdir(parents=True, exist_ok=True, mode=0o700)
        agent = {"mode": "primary", "permissions": self.rules(permissions, read_dirs)}
        settings = {"agents": {f"factory-{permissions}": agent}}
        own = self.provider(env, model.split("/", 1)[0])
        if own:
            settings[own[0]] = {model.split("/", 1)[0]: own[1]}  # only this one
        target = folder / "opencode.json"
        target.touch(mode=0o600, exist_ok=True)
        os.chmod(target, 0o600)
        target.write_text(json.dumps(settings, indent=2))
        # Set after the profile, so a profile cannot loosen any of it.
        env = {k: v for k, v in env.items()
               if k not in ("OPENCODE_CONFIG", "OPENCODE_CONFIG_CONTENT", "OPENCODE_CONFIG_DIR")}
        env.update(XDG_CONFIG_HOME=str(folder.parent), OPENCODE_DISABLE_PROJECT_CONFIG="1",
                   OPENCODE_CONFIG_PROJECT_DISABLE="1", OPENCODE_DISABLE_CLAUDE_CODE="1")
        return env

    def command(self, env, prompt, *, permissions, session=None, read_dirs=()):
        cmd = [env.get("OPENCODE_BIN") or "opencode", "run", "--standalone", "--format", "json",
               "--agent", f"factory-{permissions}"]  # never --auto
        if env.get("FACTORY_MODEL"):
            cmd += ["--model", env["FACTORY_MODEL"]]
        if session:
            cmd += ["--session", session]
        return cmd + [prompt]

    @staticmethod
    def _events(lines):
        for line in lines:
            try:
                event = json.loads(line)
            except ValueError:
                continue
            if isinstance(event, dict) and isinstance(event.get("part", {}), dict):
                yield event

    def parse(self, lines):
        texts, message, session, finished, error = {}, None, None, False, ""
        for event in self._events(lines):
            part = event.get("part") or {}
            session = event.get("sessionID") or session
            if event.get("type") == "text":
                message = part.get("messageID")
                texts.setdefault(message, []).append(part.get("text", ""))
            elif event.get("type") == "step_finish":
                finished = part.get("reason") == "stop"
            elif event.get("type") == "error":
                error = json.dumps(event.get("error") or event)[:500]
        text = "\n".join(texts.get(message, []))
        ok = finished and bool(text.strip()) and not error
        return {"ok": ok, "text": text, "session": session,
                "error": "" if ok else error or "the agent did not finish with an answer"}

    def context_size(self, lines):
        size = 0
        for event in self._events(lines):
            tokens = (event.get("part") or {}).get("tokens") or {}
            if event.get("type") == "step_finish" and tokens:
                cache = tokens.get("cache") or {}
                size = (tokens.get("input") or 0) + (cache.get("read") or 0) + (cache.get("write") or 0)
        return size

    def activity(self, lines):
        out = []
        for event in self._events(lines):
            part = event.get("part") or {}
            if event.get("type") == "text" and part.get("text", "").strip():
                out.append(part["text"].strip())
            elif event.get("type") == "tool_use":
                args = (part.get("state") or {}).get("input") or {}
                target = args.get("path") or args.get("filePath") or args.get("pattern") or ""
                out.append(f"{part.get('tool')} {target}".strip())
        return out


ADAPTERS = {a.name: a for a in (Claude, OpenCode)}


def activity(lines):
    """Activity from any adapter's output (the log does not say which)."""
    for adapter in ADAPTERS.values():
        found = adapter().activity(lines)
        if found:
            return found
    return []


def get(name):
    if name not in ADAPTERS:
        raise ValueError(f"unknown agent '{name}' (known: {', '.join(ADAPTERS)})")
    return ADAPTERS[name]()
