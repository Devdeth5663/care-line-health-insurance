"""Optional AI assistance (server side only).

The AI never decides the priority and never supplies facts. It only rewrites text that the
rule engine and database already produced. Any failure returns None and the caller
falls back to the rule-based text.
"""
import re

import config

SYSTEM_PROMPT = (
    "You are a writing assistant inside an insurance complaint tool. Rewrite the supplied "
    "text so it is clear and friendly for an employee. Use ONLY the facts in the text. "
    "Do not add company policies, deadlines, statistics, records or priority levels that "
    "are not in the text. Do not change any priority level. Keep it under 120 words."
)


def available() -> bool:
    return bool(config.ANTHROPIC_API_KEY)


def rephrase(facts: str, allowed_priority: str | None = None) -> str | None:
    if not available():
        return None
    try:
        import anthropic
        client = anthropic.Anthropic(api_key=config.ANTHROPIC_API_KEY, timeout=10.0, max_retries=0)
        msg = client.messages.create(
            model=config.ANTHROPIC_MODEL,
            max_tokens=300,
            system=SYSTEM_PROMPT,
            messages=[{"role": "user", "content": facts}],
        )
        text = "".join(b.text for b in msg.content if getattr(b, "type", "") == "text").strip()
        if not text:
            return None
        # Guard: the AI may not mention a priority other than the rule-based one.
        levels = set(re.findall(r"\bP[1-4]\b", text))
        if allowed_priority and not levels <= {allowed_priority}:
            return None
        return text
    except Exception:
        return None
