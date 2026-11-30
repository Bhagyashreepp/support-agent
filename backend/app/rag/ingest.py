import asyncio
import json
from typing import Any

from sqlalchemy import text

from app.core.config import Settings, get_settings
from app.core.database import Database
from app.providers.interfaces import EmbeddingProvider
from app.providers.mock import MockEmbeddings
from app.providers.openai import OpenAIEmbeddings
from app.rag.chunking import chunk_document
from app.rag.models import PolicyChunk
from app.rag.parser import load_policies


def provider_for(settings: Settings) -> EmbeddingProvider:
    if settings.mock_llm:
        return MockEmbeddings(settings.failure_mode)
    return OpenAIEmbeddings(settings.openai_api_key, settings.openai_embedding_model)


async def build_index(settings: Settings, provider: EmbeddingProvider | None = None) -> dict[str, Any]:
    provider = provider or provider_for(settings)
    documents = load_policies(settings.policy_source_dir)
    old: dict[str, Any] = {}
    if settings.mock_index_path.exists():
        old = json.loads(settings.mock_index_path.read_text(encoding="utf-8"))
    old_checksums = old.get("checksums", {})
    provider_name = "mock" if settings.mock_llm else settings.openai_embedding_model
    old_chunks = [PolicyChunk.model_validate(item) for item in old.get("chunks", [])]
    old_by_document: dict[str, list[PolicyChunk]] = {}
    for chunk in old_chunks:
        old_by_document.setdefault(f"{chunk.policy_id}:{chunk.version}", []).append(chunk)
    chunks: list[PolicyChunk] = []
    embedded = 0
    unchanged = 0
    checksums: dict[str, str] = {}
    for document in documents:
        key = f"{document.metadata.policy_id}:{document.metadata.version}"
        checksums[key] = document.checksum
        old_document_chunks = old_by_document.get(key, [])
        config_unchanged = (
            old.get("embedding_provider") == provider_name
            and bool(old_document_chunks)
            and all(
                item.chunk_size == settings.rag_chunk_size and item.chunk_overlap == settings.rag_chunk_overlap
                for item in old_document_chunks
            )
        )
        if old_checksums.get(key) == document.checksum and config_unchanged:
            chunks.extend(old_document_chunks)
            unchanged += 1
            continue
        fresh = chunk_document(document, settings.rag_chunk_size, settings.rag_chunk_overlap)
        vectors = await provider.embed([item.text for item in fresh])
        for item, vector in zip(fresh, vectors, strict=True):
            item.embedding = vector
        chunks.extend(fresh)
        embedded += 1
    payload = {
        "schema_version": "1.0",
        "chunk_size": settings.rag_chunk_size,
        "chunk_overlap": settings.rag_chunk_overlap,
        "embedding_provider": provider_name,
        "checksums": checksums,
        "chunks": [item.model_dump(mode="json") for item in chunks],
    }
    settings.mock_index_path.write_text(json.dumps(payload, indent=2) + "\n", encoding="utf-8")
    return {
        "documents": len(documents),
        "chunks": len(chunks),
        "embedded_documents": embedded,
        "unchanged_documents": unchanged,
        "chunk_size": settings.rag_chunk_size,
        "chunk_overlap": settings.rag_chunk_overlap,
    }


async def upsert_pgvector(settings: Settings, chunks: list[PolicyChunk], checksums: dict[str, str]) -> None:
    database = Database(settings)
    try:
        async with database.sessions.begin() as session:
            manifest_keys = list(checksums)
            stale_policy_ids = list(
                (
                    await session.scalars(
                        text("""
                    SELECT id FROM support_policies
                    WHERE NOT ((external_key || ':' || version) = ANY(:manifest_keys))
                """),
                        {"manifest_keys": manifest_keys},
                    )
                ).all()
            )
            if stale_policy_ids:
                await session.execute(
                    text("DELETE FROM policy_chunks WHERE policy_id = ANY(:policy_ids)"),
                    {"policy_ids": stale_policy_ids},
                )
                await session.execute(
                    text("UPDATE support_policies SET active = false WHERE id = ANY(:policy_ids)"),
                    {"policy_ids": stale_policy_ids},
                )
            for chunk in chunks:
                policy_uuid = await session.scalar(
                    text("""
                    INSERT INTO support_policies
                      (external_key,title,source_path,tier_scope,category,effective_at,
                       version,checksum,active,metadata)
                    VALUES
                      (:key,:title,:source,ARRAY[:tier],:category,:effective,:version,
                       :checksum,:active,CAST(:metadata AS jsonb))
                    ON CONFLICT (external_key,version) DO UPDATE SET title=EXCLUDED.title, source_path=EXCLUDED.source_path,
                      tier_scope=EXCLUDED.tier_scope, category=EXCLUDED.category, effective_at=EXCLUDED.effective_at,
                      checksum=EXCLUDED.checksum, active=EXCLUDED.active, metadata=EXCLUDED.metadata RETURNING id
                """),
                    {
                        "key": chunk.policy_id,
                        "title": chunk.title,
                        "source": chunk.source,
                        "tier": chunk.tier,
                        "category": chunk.category,
                        "effective": chunk.effective_date,
                        "version": chunk.version,
                        "checksum": checksums[f"{chunk.policy_id}:{chunk.version}"],
                        "active": chunk.expires_date is None,
                        "metadata": json.dumps({"chunk_size": chunk.chunk_size, "chunk_overlap": chunk.chunk_overlap}),
                    },
                )
                chunk_index = int(chunk.chunk_id.rsplit(":", 1)[1])
                if chunk_index == 0:
                    await session.execute(
                        text("DELETE FROM policy_chunks WHERE policy_id = :policy_id"),
                        {"policy_id": policy_uuid},
                    )
                await session.execute(
                    text("""
                    INSERT INTO policy_chunks (policy_id,chunk_index,text,section_path,token_count,embedding,metadata)
                    VALUES (:policy_id,:chunk_index,:body,:section,:tokens,CAST(:embedding AS vector),CAST(:metadata AS jsonb))
                    ON CONFLICT (policy_id,chunk_index) DO UPDATE SET text=EXCLUDED.text, section_path=EXCLUDED.section_path,
                      token_count=EXCLUDED.token_count, embedding=EXCLUDED.embedding, metadata=EXCLUDED.metadata
                """),
                    {
                        "policy_id": policy_uuid,
                        "chunk_index": chunk_index,
                        "body": chunk.text,
                        "section": chunk.section_path,
                        "tokens": chunk.token_count,
                        "embedding": str(chunk.embedding),
                        "metadata": json.dumps({"external_chunk_id": chunk.chunk_id}),
                    },
                )
    finally:
        await database.close()


async def ingest(settings: Settings | None = None, persist_database: bool = False) -> dict[str, Any]:
    settings = settings or get_settings()
    result = await build_index(settings)
    if persist_database:
        data = json.loads(settings.mock_index_path.read_text(encoding="utf-8"))
        await upsert_pgvector(
            settings,
            [PolicyChunk.model_validate(item) for item in data["chunks"]],
            data["checksums"],
        )
        result["database_upserted"] = True
    return result


def main() -> None:
    print(json.dumps(asyncio.run(ingest()), indent=2))


if __name__ == "__main__":
    main()
