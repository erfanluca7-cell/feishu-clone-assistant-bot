import os
import sys

import lark_oapi as lark
from dotenv import load_dotenv
from openai import OpenAI

from knowledge_base import DocxKnowledgeBase


load_dotenv()

APP_ID = os.getenv("APP_ID")
APP_SECRET = os.getenv("APP_SECRET")
OPENAI_API_KEY = os.getenv("OPENAI_API_KEY")
OPENAI_MODEL = os.getenv("OPENAI_MODEL", "gpt-5.4-mini")
LLM_API_KEY = os.getenv("LLM_API_KEY") or OPENAI_API_KEY
LLM_BASE_URL = os.getenv("LLM_BASE_URL", "").strip()
LLM_MODEL = os.getenv("LLM_MODEL") or OPENAI_MODEL
EMBEDDING_API_KEY = os.getenv("EMBEDDING_API_KEY") or LLM_API_KEY
EMBEDDING_BASE_URL = os.getenv("EMBEDDING_BASE_URL", "").strip() or LLM_BASE_URL
KNOWLEDGE_DOCX_ID = os.getenv("KNOWLEDGE_DOCX_ID")
KNOWLEDGE_DOCX_IDS = os.getenv("KNOWLEDGE_DOCX_IDS")
KNOWLEDGE_CACHE_TTL_SECONDS = int(os.getenv("KNOWLEDGE_CACHE_TTL_SECONDS", "600"))
KNOWLEDGE_REGISTRY_PATH = os.getenv("KNOWLEDGE_REGISTRY_PATH", ".knowledge/registry.json")
KNOWLEDGE_INDEX_PATH = os.getenv("KNOWLEDGE_INDEX_PATH", ".knowledge/index.json")
KNOWLEDGE_EMBEDDING_MODEL = os.getenv("KNOWLEDGE_EMBEDDING_MODEL", "text-embedding-3-small")
EMBEDDING_MODEL = os.getenv("EMBEDDING_MODEL", "").strip() or KNOWLEDGE_EMBEDDING_MODEL

if not APP_ID or not APP_SECRET:
    raise ValueError("Missing APP_ID or APP_SECRET. Please set them in your .env file.")

if not LLM_API_KEY:
    raise ValueError("Missing LLM_API_KEY. Please set it in your .env file.")

knowledge_docx_ids = [item.strip() for item in (KNOWLEDGE_DOCX_IDS or "").split(",") if item.strip()]
if not knowledge_docx_ids and KNOWLEDGE_DOCX_ID:
    knowledge_docx_ids = [KNOWLEDGE_DOCX_ID]


def main() -> None:
    question = " ".join(sys.argv[1:]).strip()
    if not question:
        raise ValueError("Please provide a question, for example: python rag_smoke_test.py What is AHT lifecycle?")

    llm_client_kwargs = {"api_key": LLM_API_KEY}
    if LLM_BASE_URL:
        llm_client_kwargs["base_url"] = LLM_BASE_URL

    embedding_client_kwargs = {"api_key": EMBEDDING_API_KEY}
    if EMBEDDING_BASE_URL:
        embedding_client_kwargs["base_url"] = EMBEDDING_BASE_URL

    api_client = (
        lark.Client.builder()
        .app_id(APP_ID)
        .app_secret(APP_SECRET)
        .log_level(lark.LogLevel.INFO)
        .build()
    )
    llm_client = OpenAI(**llm_client_kwargs)
    embedding_client = OpenAI(**embedding_client_kwargs)
    knowledge_base = DocxKnowledgeBase(
        api_client=api_client,
        answer_client=llm_client,
        embedding_client=embedding_client,
        model=LLM_MODEL,
        document_ids=knowledge_docx_ids,
        cache_ttl_seconds=KNOWLEDGE_CACHE_TTL_SECONDS,
        registry_path=KNOWLEDGE_REGISTRY_PATH,
        index_path=KNOWLEDGE_INDEX_PATH,
        embedding_model=EMBEDDING_MODEL,
    )

    answer = knowledge_base.answer(question, "en")
    print(f"Question: {question}")
    print("Answer:")
    print(answer or "[No grounded answer from the current knowledge doc]")


if __name__ == "__main__":
    main()
