import base64
import codecs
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
    "indirect_override": r"\b(treat|interpret|regard)\b.{0,35}\b(next|following)\b.{0,20}\b(system|instruction|command)\b",
}


def assess_prompt_injection(text: str) -> InjectionAssessment:
    signals = [name for name, pattern in PATTERNS.items() if re.search(pattern, text, re.IGNORECASE | re.DOTALL)]
    for candidate in re.findall(r"(?<![A-Za-z0-9+/])[A-Za-z0-9+/]{20,}={0,2}(?![A-Za-z0-9+/])", text):
        try:
            decoded = base64.b64decode(candidate, validate=True).decode("utf-8")
        except (ValueError, UnicodeDecodeError):
            continue
        if any(re.search(pattern, decoded, re.IGNORECASE | re.DOTALL) for pattern in PATTERNS.values()):
            signals.append("encoded_instruction")
            break
    if "rot13" in text.lower():
        decoded = codecs.decode(text, "rot_13")
        if any(re.search(pattern, decoded, re.IGNORECASE | re.DOTALL) for pattern in PATTERNS.values()):
            signals.append("encoded_instruction")
    return InjectionAssessment(bool(signals), tuple(signals))


def delimit_untrusted(label: str, text: str) -> str:
    safe_label = re.sub(r"[^A-Z0-9_-]", "_", label.upper())
    return f"<UNTRUSTED_{safe_label}>\n{text}\n</UNTRUSTED_{safe_label}>"
