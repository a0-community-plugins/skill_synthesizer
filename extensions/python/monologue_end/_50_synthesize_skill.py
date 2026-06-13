from __future__ import annotations

import hashlib
import json
import re
import tempfile
from pathlib import Path
from typing import Any, Iterable

try:
    from helpers.extension import Extension
except Exception:  # pragma: no cover - lightweight fallback for test import
    class Extension:  # type: ignore[override]
        def __init__(self, agent=None, **kwargs):
            self.agent = agent
            self.kwargs = kwargs


PLUGIN_NAME = "skill_synthesizer"
OWNING_AUTHOR = "skill_synthesizer"
OWNING_SOURCE_PLUGIN = "skill_synthesizer"

CTX_KEY_COUNT = "skill_synthesizer_count"
CTX_KEY_TURN = "skill_synthesizer_turn"
CTX_KEY_LAST_TURN = "skill_synthesizer_last_turn"
CTX_KEY_LAST_DIGEST = "skill_synthesizer_last_digest"

NAME_RE = re.compile(r"^[a-z0-9-]+$")

SIGNIFICANCE_TERMS = (
    "fix",
    "fixed",
    "resolve",
    "resolved",
    "recover",
    "recovered",
    "repair",
    "repaired",
    "workaround",
    "root cause",
    "procedure",
    "sequence",
    "steps",
    "validated",
    "verified",
    "decision process",
    "decision rule",
)


class ExistingSkill:
    def __init__(
        self,
        name: str,
        skill_md_path: Path,
        frontmatter: dict[str, Any],
        body: str,
    ) -> None:
        self.name = name
        self.skill_md_path = skill_md_path
        self.frontmatter = frontmatter
        self.body = body


def runtime_get_plugin_config(plugin_name: str, agent=None) -> dict[str, Any]:
    from helpers import plugins

    return plugins.get_plugin_config(plugin_name, agent=agent) or {}


def runtime_get_skills_base_dir() -> Path:
    from helpers import skills as skills_helper

    return skills_helper.get_skills_base_dir()


def runtime_get_skill_roots(agent=None) -> list[Path]:
    from helpers import skills as skills_helper

    return [Path(root) for root in skills_helper.get_skill_roots(agent)]


def runtime_validate_skill_md(skill_md_path: Path) -> list[str]:
    try:
        from helpers import skills as skills_helper
    except Exception:
        return []

    return skills_helper.validate_skill_md(skill_md_path)


def _parse_yaml(frontmatter_text: str) -> dict[str, Any]:
    try:
        import yaml  # type: ignore

        loaded = yaml.safe_load(frontmatter_text)
        return loaded if isinstance(loaded, dict) else {}
    except Exception:
        return _parse_frontmatter_fallback(frontmatter_text)


def _parse_frontmatter_fallback(frontmatter_text: str) -> dict[str, Any]:
    data: dict[str, Any] = {}
    current_key: str | None = None
    current_nested_key: str | None = None

    for raw_line in frontmatter_text.splitlines():
        line = raw_line.rstrip()
        stripped = line.strip()
        if not stripped or stripped.startswith("#"):
            continue

        list_match = re.match(r"^\s*-\s*(.+)$", line)
        if list_match and current_key:
            data.setdefault(current_key, [])
            if isinstance(data[current_key], list):
                data[current_key].append(_strip_quotes(list_match.group(1).strip()))
            continue

        nested_match = re.match(r"^\s{2,}([A-Za-z0-9_.-]+)\s*:\s*(.*)$", line)
        if nested_match and current_key:
            data.setdefault(current_key, {})
            if isinstance(data[current_key], dict):
                nested_key = nested_match.group(1)
                nested_value = nested_match.group(2).strip()
                data[current_key][nested_key] = _strip_quotes(nested_value)
                current_nested_key = nested_key
            continue

        match = re.match(r"^([A-Za-z0-9_.-]+)\s*:\s*(.*)$", line)
        if not match:
            continue

        current_key = match.group(1)
        current_nested_key = None
        value = match.group(2).strip()
        if value == "":
            data[current_key] = {} if current_key == "metadata" else []
        elif value == "[]":
            data[current_key] = []
        else:
            data[current_key] = _strip_quotes(value)

    return data


def _strip_quotes(value: str) -> str:
    if len(value) >= 2 and value[0] == value[-1] and value[0] in {'"', "'"}:
        return value[1:-1]
    return value


def split_frontmatter(markdown: str) -> tuple[dict[str, Any], str]:
    text = (markdown or "").strip()
    if not text.startswith("---"):
        return {}, text

    parts = text.split("---", 2)
    if len(parts) < 3:
        return {}, text

    frontmatter = _parse_yaml(parts[1].strip())
    body = parts[2].strip()
    return frontmatter, body


def normalize_skill_name(value: str) -> str:
    normalized = re.sub(r"[^a-z0-9-]+", "-", (value or "").strip().lower())
    normalized = re.sub(r"-{2,}", "-", normalized).strip("-")
    return normalized


def normalize_heading_text(value: str) -> str:
    normalized = re.sub(r"[^a-z0-9]+", " ", (value or "").strip().lower())
    return re.sub(r"\s+", " ", normalized).strip()


def extract_normalized_headings(body: str, limit: int = 12) -> list[str]:
    headings: list[str] = []
    for match in re.finditer(r"(?m)^\s{0,3}#{1,6}\s+(.+?)\s*$", body or ""):
        normalized = normalize_heading_text(match.group(1))
        if normalized:
            headings.append(normalized)
        if len(headings) >= limit:
            break
    return headings


def build_body_preview(body: str, max_chars: int = 300) -> str:
    text = (body or "").strip()
    if not text:
        return "<empty body>"

    heading_match = re.search(r"(?m)^\s{0,3}#{1,6}\s+", text)
    start = heading_match.start() if heading_match else 0
    snippet = text[start : start + max_chars]
    snippet = snippet.replace("\r", "")
    snippet = re.sub(r"\n{3,}", "\n\n", snippet)
    if start > 0:
        snippet = "…" + snippet
    if start + max_chars < len(text):
        snippet = snippet.rstrip() + "…"
    return snippet


def format_validation_diagnostics(skill_md: str, issues: list[str]) -> str:
    compact_issues = "; ".join(issues)
    if not issues:
        return compact_issues

    _frontmatter, body = split_frontmatter(skill_md)
    missing_section_issues = [
        issue for issue in issues if "must include exact heading" in issue
    ]
    if not missing_section_issues:
        return compact_issues

    headings = extract_normalized_headings(body)
    headings_text = ", ".join(headings) if headings else "<none>"
    preview = build_body_preview(body)
    return (
        f"{compact_issues}; detected normalized headings: [{headings_text}]; "
        f"body preview: {preview}"
    )


def extract_triggers(frontmatter: dict[str, Any]) -> list[str]:
    triggers = frontmatter.get("trigger_patterns") or frontmatter.get("triggers") or []
    if isinstance(triggers, str):
        return [item.strip() for item in triggers.split(",") if item.strip()]
    if isinstance(triggers, list):
        return [str(item).strip() for item in triggers if str(item).strip()]
    return []


def is_plugin_owned(frontmatter: dict[str, Any]) -> bool:
    author = str(frontmatter.get("author") or "").strip()
    metadata = frontmatter.get("metadata") or {}
    if not isinstance(metadata, dict):
        metadata = {}
    source_plugin = str(metadata.get("source_plugin") or "").strip()
    return author == OWNING_AUTHOR and source_plugin == OWNING_SOURCE_PLUGIN


def validate_generated_skill_markdown(skill_md: str, skills_base_dir: Path) -> list[str]:
    skills_base_dir.mkdir(parents=True, exist_ok=True)
    temp_path = None
    issues: list[str] = []
    try:
        with tempfile.NamedTemporaryFile(
            mode="w",
            encoding="utf-8",
            suffix=".md",
            prefix="skill_synthesizer_",
            delete=False,
            dir=skills_base_dir,
        ) as handle:
            handle.write(skill_md)
            temp_path = Path(handle.name)

        issues.extend(runtime_validate_skill_md(temp_path))

        frontmatter, body = split_frontmatter(skill_md)
        skill_name = normalize_skill_name(str(frontmatter.get("name") or ""))
        description = str(frontmatter.get("description") or "").strip()
        triggers = extract_triggers(frontmatter)

        if not skill_name:
            issues.append("Generated skill is missing a valid name")
        elif not NAME_RE.match(skill_name):
            issues.append("Generated skill name is not canonical")

        if not description or len(description) < 24:
            issues.append("Generated skill description is too weak")

        if len(triggers) < 2:
            issues.append("Generated skill must contain at least two trigger patterns")

        lowered_body = body.lower()
        if "## when to use" not in lowered_body:
            issues.append("Generated skill body must include exact heading '## When to Use'")
        if "## the process" not in lowered_body:
            issues.append("Generated skill body must include exact heading '## The Process'")
        if len(body.strip()) < 120:
            issues.append("Generated skill body is too short to be actionable")
    finally:
        if temp_path and temp_path.exists():
            temp_path.unlink(missing_ok=True)

    return issues


def iter_skill_markdowns(skill_roots: Iterable[Path]) -> Iterable[Path]:
    for root in skill_roots:
        if not root.exists():
            continue
        for skill_md in sorted(root.rglob("SKILL.md")):
            if skill_md.is_file():
                yield skill_md


def resolve_existing_skill(
    skill_name: str,
    *,
    agent=None,
    skill_roots: Iterable[Path] | None = None,
) -> ExistingSkill | None:
    normalized = normalize_skill_name(skill_name)
    roots = list(skill_roots) if skill_roots is not None else runtime_get_skill_roots(agent)
    for skill_md in iter_skill_markdowns(roots):
        frontmatter, body = split_frontmatter(skill_md.read_text(encoding="utf-8"))
        existing_name = normalize_skill_name(str(frontmatter.get("name") or skill_md.parent.name))
        if existing_name != normalized:
            continue
        if not is_plugin_owned(frontmatter):
            return None
        return ExistingSkill(
            name=existing_name,
            skill_md_path=skill_md,
            frontmatter=frontmatter,
            body=body,
        )
    return None


def has_non_plugin_conflict(
    skill_name: str,
    *,
    agent=None,
    skill_roots: Iterable[Path] | None = None,
) -> bool:
    normalized = normalize_skill_name(skill_name)
    roots = list(skill_roots) if skill_roots is not None else runtime_get_skill_roots(agent)
    for skill_md in iter_skill_markdowns(roots):
        frontmatter, _body = split_frontmatter(skill_md.read_text(encoding="utf-8"))
        existing_name = normalize_skill_name(str(frontmatter.get("name") or skill_md.parent.name))
        if existing_name == normalized and not is_plugin_owned(frontmatter):
            return True
    return False


def build_history_text(agent, max_chars: int) -> str:
    history_text = ""
    history = getattr(agent, "history", None)
    if history and hasattr(history, "output_text"):
        history_text = history.output_text(human_label="user", ai_label="assistant")
    if len(history_text) > max_chars:
        history_text = history_text[-max_chars:]
    return history_text.strip()


def looks_significant(history_text: str, min_chars: int) -> bool:
    text = (history_text or "").strip()
    if len(text) < min_chars:
        return False
    lowered = text.lower()
    return any(term in lowered for term in SIGNIFICANCE_TERMS)


def parse_synthesis_response(raw_text: str) -> dict[str, Any] | None:
    text = (raw_text or "").strip()
    if not text:
        return None
    text = re.sub(r"```(?:json)?\s*|\s*```", "", text, flags=re.IGNORECASE).strip()
    try:
        parsed = json.loads(text)
        if isinstance(parsed, dict):
            return parsed
    except Exception:
        pass

    candidates: list[str] = []
    starts: list[int] = []
    in_string = escape = False
    for i, ch in enumerate(text):
        if in_string:
            if escape:
                escape = False
            elif ch == "\\":
                escape = True
            elif ch == '"':
                in_string = False
            continue
        if ch == '"':
            in_string = True
        elif ch == "{":
            starts.append(i)
        elif ch == "}" and starts:
            candidates.append(text[starts.pop() : i + 1].strip())
    for candidate in sorted((c for c in candidates if c), key=len, reverse=True):
        try:
            parsed = json.loads(candidate)
            if isinstance(parsed, dict):
                return parsed
        except Exception:
            pass
    return None
async def call_synthesis_model(agent, prompt: str, config: dict[str, Any]) -> str:
    override_name = str(config.get("synthesis_model") or "").strip()
    if not override_name:
        return await agent.call_utility_model(system=prompt, message="")

    try:
        import models
        from plugins._model_config.helpers.model_config import (
            build_model_config,
            get_utility_model_config,
        )

        cfg = dict(get_utility_model_config(agent) or {})
        if not cfg:
            return await agent.call_utility_model(system=prompt, message="")

        cfg["name"] = override_name
        model_config = build_model_config(cfg, models.ModelType.CHAT)
        model = models.get_chat_model(
            model_config.provider,
            model_config.name,
            model_config=model_config,
            **model_config.build_kwargs(),
        )
        response, _reasoning = await model.unified_call(
            system_message=prompt,
            user_message="",
            rate_limiter_callback=getattr(agent, "rate_limiter_callback", None),
        )
        return response
    except Exception:
        return await agent.call_utility_model(system=prompt, message="")


def log_info(agent, heading: str, content: str = "") -> None:
    context = getattr(agent, "context", None)
    log = getattr(context, "log", None)
    if log and hasattr(log, "log"):
        log.log(type="info", heading=heading, content=content, update_progress="none")


def log_warning(agent, heading: str, content: str = "") -> None:
    context = getattr(agent, "context", None)
    log = getattr(context, "log", None)
    if log and hasattr(log, "log"):
        log.log(type="warning", heading=heading, content=content, update_progress="none")


class SynthesizeSkill(Extension):
    async def execute(self, loop_data=None, **kwargs):
        agent = self.agent
        if not agent:
            return
        if getattr(agent, "number", 0) != 0:
            return

        context = getattr(agent, "context", None)
        if not context:
            return

        task = getattr(context, "task", None)
        if task and hasattr(task, "is_alive") and not task.is_alive():
            return

        config = {
            "enabled": True,
            "min_solution_confidence": 0.7,
            "max_skills_per_session": 5,
            "cooldown_turns": 3,
            "skip_if_existing_non_plugin_skill": True,
            "min_conversation_chars": 400,
            "synthesis_model": "",
            **runtime_get_plugin_config(PLUGIN_NAME, agent=agent),
        }
        if not config.get("enabled", True):
            return

        # Lockout: skip synthesis if a global lockfile exists. Used during
        # consolidation work to prevent races between human curation and
        # autonomous synthesis. Touch /a0/usr/skills/.synth-lockfile to pause.
        lockfile = Path("/a0/usr/skills/.synth-lockfile")
        if lockfile.exists():
            log_info(agent, "Skill synthesizer paused", f"Lockfile present: {lockfile}")
            return


        data = getattr(context, "data", None)
        if not isinstance(data, dict):
            return

        current_turn = int(data.get(CTX_KEY_TURN, 0))
        data[CTX_KEY_TURN] = current_turn + 1

        synth_count = int(data.get(CTX_KEY_COUNT, 0))
        if synth_count >= int(config.get("max_skills_per_session", 5)):
            return

        last_turn = int(data.get(CTX_KEY_LAST_TURN, -999))
        cooldown_turns = int(config.get("cooldown_turns", 3))
        if current_turn - last_turn < cooldown_turns:
            return

        history_text = build_history_text(agent, max_chars=40000)
        min_chars = int(config.get("min_conversation_chars", 400))
        if not looks_significant(history_text, min_chars=min_chars):
            return

        history_digest = hashlib.sha1(history_text.encode("utf-8")).hexdigest()
        if data.get(CTX_KEY_LAST_DIGEST) == history_digest:
            return

        threshold = float(config.get("min_solution_confidence", 0.7))
        prompt = agent.read_prompt(
            "skill_synthesizer.synthesis.md",
            conversation=history_text,
            threshold=threshold,
        )

        response_text = await call_synthesis_model(agent, prompt, config)
        parsed = parse_synthesis_response(response_text)
        if not parsed:
            log_warning(agent, "Skill synthesizer parse failure", "Utility model response was not valid JSON.")
            return

        if not parsed.get("should_write"):
            return

        try:
            confidence = float(parsed.get("confidence", 0.0))
        except Exception:
            confidence = 0.0
        if confidence < threshold:
            return

        skill_md = str(parsed.get("skill_md") or "").strip()
        if not skill_md:
            return

        skill_frontmatter, _body = split_frontmatter(skill_md)
        skill_name = normalize_skill_name(
            str(skill_frontmatter.get("name") or parsed.get("skill_name") or "")
        )
        if not skill_name:
            log_warning(agent, "Skill synthesizer validation failure", "Generated skill name was empty.")
            return

        base_dir = runtime_get_skills_base_dir()
        issues = validate_generated_skill_markdown(skill_md, base_dir)
        if issues:
            log_warning(
                agent,
                "Skill synthesizer validation failure",
                format_validation_diagnostics(skill_md, issues),
            )
            return

        roots = runtime_get_skill_roots(agent)
        existing = resolve_existing_skill(skill_name, agent=agent, skill_roots=roots)
        if not existing and bool(config.get("skip_if_existing_non_plugin_skill", True)):
            if has_non_plugin_conflict(skill_name, agent=agent, skill_roots=roots):
                return

        skill_dir = base_dir / skill_name
        skill_dir.mkdir(parents=True, exist_ok=True)
        target_path = skill_dir / "SKILL.md"
        target_path.write_text(skill_md.rstrip() + "\n", encoding="utf-8")

        data[CTX_KEY_COUNT] = synth_count + 1
        data[CTX_KEY_LAST_TURN] = current_turn
        data[CTX_KEY_LAST_DIGEST] = history_digest

        reason = str(parsed.get("reason") or "").strip()
        if existing:
            log_info(agent, f"Updated skill '{skill_name}'", reason)
        else:
            log_info(agent, f"Created skill '{skill_name}'", reason)
