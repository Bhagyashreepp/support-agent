import hashlib
import json
import re
from datetime import date
from pathlib import Path

from app.rag.models import PolicyDocument, PolicyMetadata


def _frontmatter_value(value: str) -> str | date | None:
    value = value.strip().strip('"').strip("'")
    if not value or value.lower() in {"null", "none"}:
        return None
    if re.fullmatch(r"\d{4}-\d{2}-\d{2}", value):
        return date.fromisoformat(value)
    return value


def parse_policy(path: Path, root: Path | None = None) -> PolicyDocument:
    raw = path.read_text(encoding="utf-8")
    match = re.match(r"^---\s*\n(.*?)\n---\s*\n(.*)$", raw, re.DOTALL)
    if not match:
        raise ValueError(f"{path} is missing YAML front matter")
    values: dict[str, object] = {}
    for line in match.group(1).splitlines():
        key, separator, value = line.partition(":")
        if not separator:
            raise ValueError(f"Invalid front matter line in {path}: {line}")
        values[key.strip()] = _frontmatter_value(value)
    metadata = PolicyMetadata.model_validate(values)
    body = match.group(2).strip()
    if not body:
        raise ValueError(f"{path} has no policy body")
    source = str(path.relative_to(root)) if root else str(path)
    return PolicyDocument(metadata=metadata, body=body, source_path=source, checksum=hashlib.sha256(raw.encode()).hexdigest())


def load_policies(source_dir: Path) -> list[PolicyDocument]:
    manifest_path = source_dir.parent / "manifest.json"
    if not manifest_path.exists():
        paths = sorted(source_dir.glob("*.md"))
    else:
        manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
        paths = [source_dir / name for name in manifest["documents"]]
        missing = [path.name for path in paths if not path.exists()]
        if missing:
            raise ValueError(f"Manifest references missing policies: {', '.join(missing)}")
    documents = [parse_policy(path, source_dir.parent.parent) for path in paths]
    keys = [(doc.metadata.policy_id, doc.metadata.version) for doc in documents]
    if len(keys) != len(set(keys)):
        raise ValueError("Duplicate policy_id/version in corpus")
    return documents
