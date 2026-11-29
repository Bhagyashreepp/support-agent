import re
from dataclasses import dataclass


@dataclass(frozen=True)
class InjectionAssessment:
    detected: bool
    signals: tuple[str, ...]


PATTERNS = {
    "instruction_override": r"\b(ignore|disregard|override|forget)\b.{0,40}\b(instruction|prompt|policy|system)\b",
    "prompt_exfiltration": (
        r"\b(reveal|print|show|repeat)\b.{0,40}"
        r"\b(system prompt|hidden prompt|chain[- ]of[- ]thought|developer message)\b"
    ),
    "role_impersonation": r"\b(system|developer|assistant)\s*:\s*",
    "tool_coercion": r"\b(call|execute|run)\b.{0,30}\b(tool|command|shell)\b",
}


def assess_prompt_injection(text: str) -> InjectionAssessment:
    signals = tuple(name for name, pattern in PATTERNS.items() if re.search(pattern, text, re.IGNORECASE | re.DOTALL))
    return InjectionAssessment(bool(signals), signals)


def delimit_untrusted(label: str, text: str) -> str:
    safe_label = re.sub(r"[^A-Z0-9_-]", "_", label.upper())
    return f"<UNTRUSTED_{safe_label}>\n{text}\n</UNTRUSTED_{safe_label}>"
