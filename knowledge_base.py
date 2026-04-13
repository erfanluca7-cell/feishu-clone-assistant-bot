import json
import re
from datetime import datetime, timedelta
from math import sqrt
from pathlib import Path
from threading import RLock
from typing import Any

from lark_oapi.api.docx.v1 import GetDocumentRequest, RawContentDocumentRequest
from lark_oapi.api.wiki.v2 import GetNodeSpaceRequest
from openai import APIConnectionError, APIError, AuthenticationError, RateLimitError
from pydantic import BaseModel, Field


EN_STOPWORDS = {
    "a",
    "an",
    "and",
    "are",
    "as",
    "at",
    "be",
    "by",
    "can",
    "could",
    "did",
    "do",
    "does",
    "for",
    "from",
    "had",
    "has",
    "have",
    "how",
    "i",
    "in",
    "is",
    "it",
    "me",
    "my",
    "of",
    "on",
    "or",
    "should",
    "that",
    "the",
    "this",
    "to",
    "we",
    "what",
    "when",
    "where",
    "who",
    "why",
    "with",
    "would",
    "you",
    "your",
}


class KnowledgeAnswer(BaseModel):
    use_knowledge: bool
    answer: str = ""


class KnowledgeChunk(BaseModel):
    document_index: int
    document_id: str
    document_title: str
    chunk_index: int
    text: str
    embedding: list[float] = Field(default_factory=list)


class KnowledgeResponse(BaseModel):
    answer: str
    sources: list[KnowledgeChunk]


class KnowledgeRetrievalMatch(BaseModel):
    chunk: KnowledgeChunk
    combined_score: float
    lexical_score: float
    semantic_score: float


class KnowledgeIngestResult(BaseModel):
    document_id: str
    document_title: str
    chunk_count: int
    document_count: int
    already_exists: bool


class KnowledgeDeleteResult(BaseModel):
    document_id: str
    document_title: str
    removed_chunk_count: int
    document_count: int


class KnowledgeDocumentSummary(BaseModel):
    document_id: str
    document_title: str
    chunk_count: int


class KnowledgeIndexState(BaseModel):
    document_ids: list[str] = Field(default_factory=list)
    chunks: list[KnowledgeChunk] = Field(default_factory=list)


class DocxKnowledgeBase:
    def __init__(
        self,
        api_client: Any,
        answer_client: Any,
        embedding_client: Any,
        model: str,
        document_ids: list[str],
        cache_ttl_seconds: int = 600,
        chunk_size: int = 1200,
        top_k: int = 3,
        registry_path: str = ".knowledge/registry.json",
        index_path: str = ".knowledge/index.json",
        embedding_model: str = "text-embedding-3-small",
        embedding_batch_size: int = 50,
        retrieval_min_combined_score: float = 1.0,
        retrieval_min_semantic_score: float = 0.12,
        retrieval_min_lexical_score: float = 2.0,
    ) -> None:
        self.api_client = api_client
        self.answer_client = answer_client
        self.embedding_client = embedding_client
        self.model = model
        self.base_document_ids = [document_id.strip() for document_id in document_ids if document_id.strip()]
        self.cache_ttl_seconds = cache_ttl_seconds
        self.chunk_size = chunk_size
        self.top_k = top_k
        self.registry_path = Path(registry_path)
        self.index_path = Path(index_path)
        self.embedding_model = embedding_model
        self.embedding_batch_size = embedding_batch_size
        self.retrieval_min_combined_score = retrieval_min_combined_score
        self.retrieval_min_semantic_score = retrieval_min_semantic_score
        self.retrieval_min_lexical_score = retrieval_min_lexical_score
        self._lock = RLock()
        self._cache_expires_at: datetime | None = None
        self.document_ids = self._refresh_document_ids()
        self._chunks: list[KnowledgeChunk] = []

    def answer(self, question: str, reply_language: str) -> KnowledgeResponse | None:
        with self._lock:
            if not self.document_ids or not self.answer_client:
                return None

            chunks = self.get_chunks()
            if not chunks:
                return None

            matches = self.retrieve(question)
            if not matches:
                return None

            context = "\n\n---\n\n".join(
                f"[Doc {match.chunk.document_index + 1} Chunk {match.chunk.chunk_index + 1}]\n{match.chunk.text}"
                for match in matches
            )
            language_name = "English" if reply_language == "en" else "Chinese"

            try:
                response = self.answer_client.responses.parse(
                    model=self.model,
                    text_format=KnowledgeAnswer,
                    temperature=0.1,
                    max_output_tokens=400,
                    text={"verbosity": "low"},
                    input=(
                        "You are a grounded question answering assistant for a Feishu knowledge base.\n"
                        "Answer strictly based on the provided knowledge context.\n"
                        f"The output language must be {language_name}.\n"
                        "If the context is relevant and sufficient, set use_knowledge=true and provide a concise answer.\n"
                        "If the context is insufficient or unrelated, set use_knowledge=false and leave answer empty.\n"
                        "Do not fabricate facts beyond the provided context.\n"
                        f"User question: {question}\n\n"
                        f"Knowledge context:\n{context}"
                    ),
                )
            except (APIConnectionError, RateLimitError, AuthenticationError, APIError) as exc:
                print(f"Knowledge-base LLM request failed: {exc}")
                return None
            except Exception as exc:
                print(f"Unexpected knowledge-base failure: {exc}")
                return None

            result = response.output_parsed
            if not result:
                print(f"Knowledge-base parse returned empty result. Raw output: {response.output_text}")
                return None

            print(
                "Knowledge-base result:",
                {
                    "use_knowledge": result.use_knowledge,
                    "answer_preview": (result.answer or "")[:200],
                    "matched_chunks": [
                        {
                            "doc": match.chunk.document_index + 1,
                            "chunk": match.chunk.chunk_index + 1,
                            "document_id": match.chunk.document_id,
                            "combined_score": round(match.combined_score, 4),
                            "lexical_score": round(match.lexical_score, 4),
                            "semantic_score": round(match.semantic_score, 4),
                        }
                        for match in matches
                    ],
                },
            )

            if result.use_knowledge and result.answer.strip():
                return KnowledgeResponse(
                    answer=result.answer.strip(),
                    sources=[match.chunk for match in matches],
                )
            return None

    def add_document(self, document_reference: str) -> KnowledgeIngestResult:
        with self._lock:
            document_id = self.resolve_document_id(document_reference)

            self.document_ids = self._refresh_document_ids(extra_document_ids=[document_id])
            state = self._load_index_state()
            self._chunks = self._normalize_chunks(
                [
                    chunk
                    for chunk in state.chunks
                    if chunk.document_id in set(self.document_ids) and chunk.document_id != document_id
                ]
            )
            already_exists = document_id in self._load_registry_document_ids() or document_id in self.base_document_ids

            if document_id not in self._load_registry_document_ids():
                self._save_registry_document_ids(self._merge_document_ids(self._load_registry_document_ids(), [document_id]))

            document_title, chunk_count = self._index_document(document_id, save_index=True)
            self._cache_expires_at = datetime.utcnow() + timedelta(seconds=self.cache_ttl_seconds)

            return KnowledgeIngestResult(
                document_id=document_id,
                document_title=document_title,
                chunk_count=chunk_count,
                document_count=len(self.document_ids),
                already_exists=already_exists,
            )

    def remove_document(self, document_reference: str) -> KnowledgeDeleteResult:
        with self._lock:
            document_id = self.resolve_document_id(document_reference)
            registry_document_ids = self._load_registry_document_ids()
            state = self._load_index_state()
            chunks_to_remove = [chunk for chunk in state.chunks if chunk.document_id == document_id]

            if document_id in self.base_document_ids:
                raise ValueError("knowledge_document_is_static")

            if document_id not in registry_document_ids and not chunks_to_remove:
                raise ValueError("knowledge_document_not_found")

            updated_registry_document_ids = [item for item in registry_document_ids if item != document_id]
            self._save_registry_document_ids(updated_registry_document_ids)

            self.document_ids = self._merge_document_ids(self.base_document_ids, updated_registry_document_ids)
            remaining_chunks = [chunk for chunk in state.chunks if chunk.document_id != document_id]
            self._chunks = self._normalize_chunks(remaining_chunks)
            self._save_index_state()
            self._cache_expires_at = datetime.utcnow() + timedelta(seconds=self.cache_ttl_seconds)

            document_title = chunks_to_remove[0].document_title if chunks_to_remove else document_id
            print(
                f"Knowledge-base index removed. document_id={document_id}, title={document_title}, "
                f"removed_chunks={len(chunks_to_remove)}"
            )

            return KnowledgeDeleteResult(
                document_id=document_id,
                document_title=document_title,
                removed_chunk_count=len(chunks_to_remove),
                document_count=len(self.document_ids),
            )

    def list_documents(self) -> list[KnowledgeDocumentSummary]:
        with self._lock:
            document_ids = self._refresh_document_ids()
            state = self._load_index_state()
            title_by_document_id: dict[str, str] = {}
            chunk_count_by_document_id: dict[str, int] = {}

            for chunk in state.chunks:
                if chunk.document_id not in document_ids:
                    continue
                title_by_document_id.setdefault(chunk.document_id, chunk.document_title)
                chunk_count_by_document_id[chunk.document_id] = chunk_count_by_document_id.get(chunk.document_id, 0) + 1

            return [
                KnowledgeDocumentSummary(
                    document_id=document_id,
                    document_title=title_by_document_id.get(document_id, document_id),
                    chunk_count=chunk_count_by_document_id.get(document_id, 0),
                )
                for document_id in document_ids
            ]

    def get_chunks(self) -> list[KnowledgeChunk]:
        with self._lock:
            self.document_ids = self._refresh_document_ids()

            if self._is_cache_valid():
                return self._chunks

            state = self._load_index_state()
            self._chunks = self._normalize_chunks(
                [chunk for chunk in state.chunks if chunk.document_id in set(self.document_ids)]
            )

            indexed_ids = {chunk.document_id for chunk in self._chunks}
            missing_document_ids = [document_id for document_id in self.document_ids if document_id not in indexed_ids]

            for document_id in missing_document_ids:
                try:
                    self._index_document(document_id, save_index=False)
                except ValueError as exc:
                    print(f"Knowledge-base skipped document {document_id}: {exc}")

            if missing_document_ids:
                self._save_index_state()

            self._cache_expires_at = datetime.utcnow() + timedelta(seconds=self.cache_ttl_seconds)
            return self._chunks

    def retrieve(self, question: str) -> list[KnowledgeRetrievalMatch]:
        with self._lock:
            chunks = self.get_chunks()
            if not chunks:
                return []

            normalized_question = self._normalize_retrieval_text(question)
            if not normalized_question.strip():
                print("Knowledge-base retrieval skipped because the normalized question is empty.")
                return []

            query_embedding = self._embed_query(normalized_question)
            scored_chunks: list[KnowledgeRetrievalMatch] = []
            for chunk in chunks:
                lexical_score = self._score_chunk(normalized_question, chunk.text)
                semantic_score = self._cosine_similarity(query_embedding, chunk.embedding) if query_embedding else 0.0
                combined_score = lexical_score + (semantic_score * 8)
                if combined_score < self.retrieval_min_combined_score:
                    continue
                if semantic_score < self.retrieval_min_semantic_score and lexical_score < self.retrieval_min_lexical_score:
                    continue
                scored_chunks.append(
                    KnowledgeRetrievalMatch(
                        chunk=chunk,
                        combined_score=combined_score,
                        lexical_score=lexical_score,
                        semantic_score=semantic_score,
                    )
                )

            scored_chunks.sort(key=lambda item: item.combined_score, reverse=True)
            top_matches = scored_chunks[: self.top_k]

            print(
                "Knowledge-base retrieval:",
                {
                    "question": question,
                    "normalized_question": normalized_question,
                    "thresholds": {
                        "combined": self.retrieval_min_combined_score,
                        "semantic": self.retrieval_min_semantic_score,
                        "lexical": self.retrieval_min_lexical_score,
                    },
                    "candidate_count": len(scored_chunks),
                    "top_matches": [
                        {
                            "doc": match.chunk.document_index + 1,
                            "chunk": match.chunk.chunk_index + 1,
                            "document_id": match.chunk.document_id,
                            "combined_score": round(match.combined_score, 4),
                            "lexical_score": round(match.lexical_score, 4),
                            "semantic_score": round(match.semantic_score, 4),
                        }
                        for match in top_matches
                    ],
                },
            )

            return top_matches

    @staticmethod
    def is_supported_document_reference(document_reference: str) -> bool:
        stripped_reference = document_reference.strip()
        if not stripped_reference:
            return False

        if re.search(r"https?://[^\s]+/(docx|wiki)/[A-Za-z0-9]+", stripped_reference, re.IGNORECASE):
            return True

        raw_id = re.sub(r"[?&#].*$", "", stripped_reference)
        return bool(re.fullmatch(r"[A-Za-z0-9]{10,}", raw_id))

    def resolve_document_id(self, document_reference: str) -> str:
        stripped_reference = document_reference.strip()
        if not stripped_reference:
            raise ValueError("invalid_docx_reference")

        docx_match = re.search(r"/docx/([A-Za-z0-9]+)", stripped_reference, re.IGNORECASE)
        if docx_match:
            return docx_match.group(1)

        wiki_match = re.search(r"/wiki/([A-Za-z0-9]+)", stripped_reference, re.IGNORECASE)
        if wiki_match:
            return self._resolve_wiki_token_to_document_id(wiki_match.group(1))

        raw_id = re.sub(r"[?&#].*$", "", stripped_reference)
        if re.fullmatch(r"[A-Za-z0-9]{10,}", raw_id):
            return raw_id

        raise ValueError("invalid_docx_reference")

    def _refresh_document_ids(self, extra_document_ids: list[str] | None = None) -> list[str]:
        merged_document_ids = self._merge_document_ids(
            self.base_document_ids,
            self._load_registry_document_ids(),
            extra_document_ids or [],
        )
        self.document_ids = merged_document_ids
        return self.document_ids

    def _load_registry_document_ids(self) -> list[str]:
        if not self.registry_path.exists():
            return []

        try:
            data = json.loads(self.registry_path.read_text(encoding="utf-8"))
        except (json.JSONDecodeError, OSError) as exc:
            print(f"Failed to load knowledge registry: {exc}")
            return []

        if not isinstance(data, dict):
            return []

        document_ids = data.get("document_ids", [])
        if not isinstance(document_ids, list):
            return []

        return [str(document_id).strip() for document_id in document_ids if str(document_id).strip()]

    def _save_registry_document_ids(self, document_ids: list[str]) -> None:
        self.registry_path.parent.mkdir(parents=True, exist_ok=True)
        self.registry_path.write_text(
            json.dumps({"document_ids": document_ids}, ensure_ascii=False, indent=2),
            encoding="utf-8",
        )

    def _load_index_state(self) -> KnowledgeIndexState:
        if not self.index_path.exists():
            return KnowledgeIndexState(document_ids=self.document_ids, chunks=[])

        try:
            data = json.loads(self.index_path.read_text(encoding="utf-8"))
            return KnowledgeIndexState.model_validate(data)
        except (json.JSONDecodeError, OSError, ValueError) as exc:
            print(f"Failed to load knowledge index: {exc}")
            return KnowledgeIndexState(document_ids=self.document_ids, chunks=[])

    def _save_index_state(self) -> None:
        self.index_path.parent.mkdir(parents=True, exist_ok=True)
        state = KnowledgeIndexState(document_ids=self.document_ids, chunks=self._chunks)
        self.index_path.write_text(
            json.dumps(state.model_dump(), ensure_ascii=False),
            encoding="utf-8",
        )

    def _index_document(self, document_id: str, save_index: bool) -> tuple[str, int]:
        content = self._read_raw_content(document_id)
        if not content:
            raise ValueError("failed_to_read_docx_content")

        document_title = self._read_document_title(document_id) or f"Document {self._get_document_index(document_id) + 1}"
        chunk_texts = self._chunk_text(content)
        if not chunk_texts:
            raise ValueError("empty_docx_content")

        embeddings = self._embed_texts(chunk_texts)
        document_chunks = [
            KnowledgeChunk(
                document_index=self._get_document_index(document_id),
                document_id=document_id,
                document_title=document_title,
                chunk_index=chunk_index,
                text=chunk_text,
                embedding=embeddings[chunk_index] if chunk_index < len(embeddings) else [],
            )
            for chunk_index, chunk_text in enumerate(chunk_texts)
        ]

        self._chunks = [chunk for chunk in self._chunks if chunk.document_id != document_id]
        self._chunks.extend(document_chunks)
        self._chunks = self._normalize_chunks(self._chunks)

        if save_index:
            self._save_index_state()

        print(
            f"Knowledge-base index refreshed. document_id={document_id}, title={document_title}, "
            f"chunks={len(document_chunks)}, embeddings={'yes' if embeddings and embeddings[0] else 'no'}"
        )
        return document_title, len(document_chunks)

    def _get_document_index(self, document_id: str) -> int:
        try:
            return self.document_ids.index(document_id)
        except ValueError:
            return len(self.document_ids)

    def _normalize_chunks(self, chunks: list[KnowledgeChunk]) -> list[KnowledgeChunk]:
        document_order = {document_id: index for index, document_id in enumerate(self.document_ids)}
        normalized_chunks: list[KnowledgeChunk] = []

        for chunk in chunks:
            if chunk.document_id not in document_order:
                continue

            chunk.document_index = document_order[chunk.document_id]
            normalized_chunks.append(chunk)

        normalized_chunks.sort(key=lambda item: (item.document_index, item.chunk_index))
        return normalized_chunks

    def _embed_query(self, question: str) -> list[float]:
        embeddings = self._embed_texts([question])
        if not embeddings:
            return []
        return embeddings[0]

    def _embed_texts(self, texts: list[str]) -> list[list[float]]:
        if not texts or not self.embedding_client:
            return [[] for _text in texts]

        all_embeddings: list[list[float]] = []

        try:
            for start in range(0, len(texts), self.embedding_batch_size):
                batch = texts[start : start + self.embedding_batch_size]
                response = self.embedding_client.embeddings.create(
                    model=self.embedding_model,
                    input=batch,
                )
                ordered_batch = sorted(response.data, key=lambda item: item.index)
                all_embeddings.extend([item.embedding for item in ordered_batch])
        except (APIConnectionError, RateLimitError, AuthenticationError, APIError) as exc:
            print(f"Knowledge-base embedding request failed: {exc}")
            return [[] for _text in texts]
        except Exception as exc:
            print(f"Unexpected knowledge-base embedding failure: {exc}")
            return [[] for _text in texts]

        return all_embeddings

    def _is_cache_valid(self) -> bool:
        if not self._chunks or self._cache_expires_at is None or datetime.utcnow() >= self._cache_expires_at:
            return False

        current_document_ids = self._refresh_document_ids()
        cached_document_ids = sorted({chunk.document_id for chunk in self._chunks})
        return cached_document_ids == sorted(current_document_ids)

    def _read_raw_content(self, document_id: str) -> str:
        request = RawContentDocumentRequest.builder().document_id(document_id).build()
        response = self.api_client.docx.v1.document.raw_content(request)

        if response.code != 0:
            print(
                f"Failed to read knowledge docx content. document_id={document_id}, "
                f"code={response.code}, msg={response.msg}"
            )
            return ""

        if not response.data or not response.data.content:
            print(f"Knowledge docx content is empty. document_id={document_id}")
            return ""

        return response.data.content.strip()

    def _read_document_title(self, document_id: str) -> str:
        request = GetDocumentRequest.builder().document_id(document_id).build()
        response = self.api_client.docx.v1.document.get(request)

        if response.code != 0:
            print(
                f"Failed to read knowledge docx title. document_id={document_id}, "
                f"code={response.code}, msg={response.msg}"
            )
            return ""

        if not response.data or not response.data.document or not response.data.document.title:
            print(f"Knowledge docx title is empty. document_id={document_id}")
            return ""

        return response.data.document.title.strip()

    def _chunk_text(self, text: str) -> list[str]:
        paragraphs = [paragraph.strip() for paragraph in re.split(r"\n\s*\n", text) if paragraph.strip()]
        chunks: list[str] = []
        current_chunk = ""

        for paragraph in paragraphs:
            if len(paragraph) > self.chunk_size:
                if current_chunk:
                    chunks.append(current_chunk)
                    current_chunk = ""
                chunks.extend(self._slice_long_paragraph(paragraph))
                continue

            candidate = f"{current_chunk}\n\n{paragraph}".strip() if current_chunk else paragraph
            if len(candidate) <= self.chunk_size:
                current_chunk = candidate
            else:
                if current_chunk:
                    chunks.append(current_chunk)
                current_chunk = paragraph

        if current_chunk:
            chunks.append(current_chunk)

        return chunks

    def _slice_long_paragraph(self, paragraph: str) -> list[str]:
        slices: list[str] = []
        start = 0
        overlap = 150

        while start < len(paragraph):
            end = min(len(paragraph), start + self.chunk_size)
            slices.append(paragraph[start:end].strip())
            if end >= len(paragraph):
                break
            start = max(end - overlap, start + 1)

        return [item for item in slices if item]

    def _score_chunk(self, question: str, chunk: str) -> float:
        question_tokens = self._tokenize(question)
        if not question_tokens:
            return 0

        chunk_tokens = set(self._tokenize(chunk))
        overlap_score = sum(1 for token in question_tokens if token in chunk_tokens)

        question_lower = question.lower().strip()
        chunk_lower = chunk.lower()
        phrase_bonus = 3 if question_lower and question_lower in chunk_lower else 0

        return float(overlap_score + phrase_bonus)

    def _tokenize(self, text: str) -> list[str]:
        normalized_text = self._normalize_retrieval_text(text)
        raw_tokens = re.findall(r"[A-Za-z0-9_]+|[\u4e00-\u9fff]", normalized_text.lower())
        tokens: list[str] = []

        for token in raw_tokens:
            if re.fullmatch(r"[A-Za-z0-9_]+", token):
                if len(token) < 2 or token in EN_STOPWORDS:
                    continue
            tokens.append(token)

        return tokens

    def _normalize_retrieval_text(self, text: str) -> str:
        normalized_text = text.strip()
        normalized_text = re.sub(r"https?://\S+", " ", normalized_text, flags=re.IGNORECASE)
        normalized_text = re.sub(r"\b[a-z0-9.-]+\.(?:com|cn|net|org)\b", " ", normalized_text, flags=re.IGNORECASE)
        normalized_text = re.sub(r"\s+", " ", normalized_text)
        return normalized_text.strip()

    def _cosine_similarity(self, left: list[float], right: list[float]) -> float:
        if not left or not right or len(left) != len(right):
            return 0.0

        dot_product = sum(left_value * right_value for left_value, right_value in zip(left, right))
        left_norm = sqrt(sum(value * value for value in left))
        right_norm = sqrt(sum(value * value for value in right))
        if left_norm == 0 or right_norm == 0:
            return 0.0

        return dot_product / (left_norm * right_norm)

    def _resolve_wiki_token_to_document_id(self, wiki_token: str) -> str:
        request = GetNodeSpaceRequest.builder().token(wiki_token).obj_type("wiki").build()
        response = self.api_client.wiki.v2.space.get_node(request)

        if response.code != 0:
            print(
                f"Failed to resolve wiki token. wiki_token={wiki_token}, "
                f"code={response.code}, msg={response.msg}"
            )
            raise ValueError("failed_to_resolve_wiki_reference")

        if not response.data or not response.data.node:
            raise ValueError("failed_to_resolve_wiki_reference")

        node = response.data.node
        obj_token = (node.obj_token or "").strip()
        obj_type = (node.obj_type or "").strip().lower()
        if not obj_token:
            raise ValueError("failed_to_resolve_wiki_reference")

        if obj_type not in {"doc", "docx"}:
            raise ValueError("unsupported_wiki_node_type")

        return obj_token

    def _merge_document_ids(self, *document_id_groups: list[str]) -> list[str]:
        merged_document_ids: list[str] = []
        for document_ids in document_id_groups:
            for document_id in document_ids:
                normalized_document_id = document_id.strip()
                if normalized_document_id and normalized_document_id not in merged_document_ids:
                    merged_document_ids.append(normalized_document_id)
        return merged_document_ids

    def build_source_groups(self, chunks: list[KnowledgeChunk]) -> list[dict[str, Any]]:
        groups: dict[str, dict[str, Any]] = {}

        for chunk in chunks:
            key = chunk.document_id
            if key not in groups:
                groups[key] = {
                    "document_id": chunk.document_id,
                    "document_title": chunk.document_title,
                    "chunk_numbers": [],
                }
            groups[key]["chunk_numbers"].append(chunk.chunk_index + 1)

        ordered_groups: list[dict[str, Any]] = []
        for group in groups.values():
            group["chunk_numbers"] = sorted(set(group["chunk_numbers"]))
            ordered_groups.append(group)

        return ordered_groups
