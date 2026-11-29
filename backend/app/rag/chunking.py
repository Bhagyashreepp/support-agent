import re
from dataclasses import dataclass

from app.rag.models import PolicyChunk, PolicyDocument


def tokenize(text: str) -> list[str]:
    return re.findall(r"\S+", text)


@dataclass(frozen=True)
class Section:
    path: str
    text: str


def sections(markdown: str) -> list[Section]:
    headings: list[str] = []
    current: list[str] = []
    current_path = "Overview"
    output: list[Section] = []
    for line in markdown.splitlines():
        match = re.match(r"^(#{1,6})\s+(.+)$", line)
        if match:
            if current:
                output.append(Section(current_path, "\n".join(current).strip()))
            level = len(match.group(1))
            headings = headings[: level - 1] + [match.group(2).strip()]
            current_path = " > ".join(headings)
            current = [line]
        else:
            current.append(line)
    if current:
        output.append(Section(current_path, "\n".join(current).strip()))
    return [item for item in output if item.text]


def chunk_document(document: PolicyDocument, chunk_size: int, overlap: int) -> list[PolicyChunk]:
    if overlap >= chunk_size:
        raise ValueError("chunk overlap must be smaller than chunk size")
    output: list[PolicyChunk] = []
    index = 0
    for section in sections(document.body):
        words = tokenize(section.text)
        start = 0
        while start < len(words):
            piece = words[start : start + chunk_size]
            chunk_id = f"{document.metadata.policy_id}:{document.metadata.version}:{index}"
            output.append(
                PolicyChunk(
                    policy_id=document.metadata.policy_id,
                    chunk_id=chunk_id,
                    title=document.metadata.title,
                    text=" ".join(piece),
                    source=document.source_path,
                    tier=document.metadata.tier,
                    category=document.metadata.category,
                    version=document.metadata.version,
                    effective_date=document.metadata.effective_date,
                    expires_date=document.metadata.expires_date,
                    section_path=section.path,
                    token_count=len(piece),
                    chunk_size=chunk_size,
                    chunk_overlap=overlap,
                )
            )
            index += 1
            if start + chunk_size >= len(words):
                break
            start += chunk_size - overlap
    return output
