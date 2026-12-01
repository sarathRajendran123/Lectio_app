"""
LECTIO - Agent pool

Decides which language model each agent uses. Nothing in the agents has to change:
the pool gives an agent its own model object when its setting differs from the built-in one.

Settings (in .env, all optional):
    LLM_DEFAULT=groq:openai/gpt-oss-120b            model for every agent without its own setting
    LLM_CONTENT_DELIVERY_AGENT=anthropic:claude-haiku-5-5
    LLM_METADATA_ASSESSMENT_AGENT=openai:<model name>

The setting name is LLM_ + the agent's name in capitals (see GET /api/v1/agent-pool for the names).
Format: provider:model with provider = groq | anthropic | openai. A bare model name means groq.
Keys: GROQ_API_KEY, ANTHROPIC_API_KEY, OPENAI_API_KEY. Anthropic and OpenAI also need their
langchain package (langchain-anthropic / langchain-openai). If a key or package is missing, the
agent falls back to the built-in model and the pool says so.
"""

import importlib.util
import logging
import os
from typing import Dict, List

logger = logging.getLogger(__name__)

PROVIDERS = ("groq", "anthropic", "openai")
KEY_ENV = {"groq": "GROQ_API_KEY", "anthropic": "ANTHROPIC_API_KEY", "openai": "OPENAI_API_KEY"}
PACKAGE = {"groq": "langchain_groq", "anthropic": "langchain_anthropic", "openai": "langchain_openai"}

_cache: Dict[str, object] = {}
_applied: Dict[str, dict] = {}


def normalise(spec: str) -> str:
    spec = (spec or "").strip()
    head = spec.split(":", 1)[0].lower()
    if ":" in spec and head in PROVIDERS:
        return f"{head}:{spec.split(':', 1)[1].strip()}"
    return f"groq:{spec}"


def builtin_spec() -> str:
    """The model the agents use when the pool is not configured."""
    from config import settings
    return f"groq:{settings.groq_model}"


def default_spec() -> str:
    env = os.environ.get("LLM_DEFAULT", "").strip()
    return normalise(env) if env else builtin_spec()


def spec_for(agent_name: str) -> str:
    env = os.environ.get("LLM_" + agent_name.upper().replace("-", "_"), "").strip()
    return normalise(env) if env else default_spec()


def _problem(spec: str):
    """Why this spec cannot be used right now, or None."""
    provider = spec.split(":", 1)[0]
    if provider not in PROVIDERS:
        return f"unknown provider '{provider}'"
    if not os.environ.get(KEY_ENV[provider]):
        from config import settings
        if not (provider == "groq" and getattr(settings, "groq_api_key", "")):
            return f"{KEY_ENV[provider]} is not set"
    if importlib.util.find_spec(PACKAGE[provider]) is None:
        return f"package {PACKAGE[provider].replace('_', '-')} is not installed"
    return None


def build_llm(spec: str):
    """Create (and cache) the chat model for 'provider:model'."""
    if spec in _cache:
        return _cache[spec]
    provider, model = spec.split(":", 1)
    if provider == "groq":
        from config import settings
        from langchain_groq import ChatGroq
        llm = ChatGroq(model=model, groq_api_key=os.environ.get("GROQ_API_KEY") or settings.groq_api_key,
                       temperature=0.0, max_tokens=4000, timeout=90)
    elif provider == "anthropic":
        from langchain_anthropic import ChatAnthropic
        llm = ChatAnthropic(model=model, api_key=os.environ["ANTHROPIC_API_KEY"],
                            temperature=0.0, max_tokens=4000, timeout=90)
    else:
        from langchain_openai import ChatOpenAI
        llm = ChatOpenAI(model=model, api_key=os.environ["OPENAI_API_KEY"], max_tokens=4000, timeout=90)
    _cache[spec] = llm
    return llm


def apply_pool(agent) -> str:
    """Give the agent its model. Returns the spec that is actually used."""
    wanted = spec_for(agent.name)
    used, note = wanted, "ok"
    if wanted != builtin_spec():
        why = _problem(wanted)
        if why:
            logger.warning(f"[AgentPool] {agent.name}: {wanted} unavailable ({why}); using {builtin_spec()}")
            used, note = builtin_spec(), f"fallback ({why})"
        else:
            agent._get_llm = lambda spec=wanted: build_llm(spec)
    else:
        used = builtin_spec()
    agent.model_spec = used
    _applied[agent.name] = {
        "agent": agent.name,
        "model": used,
        "requested": wanted,
        "setting": "LLM_" + agent.name.upper().replace("-", "_"),
        "status": note,
    }
    return used


def describe() -> List[dict]:
    return list(_applied.values())
