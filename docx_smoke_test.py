import os

import lark_oapi as lark
from dotenv import load_dotenv
from lark_oapi.api.docx.v1 import RawContentDocumentRequest


load_dotenv()

APP_ID = os.getenv("APP_ID")
APP_SECRET = os.getenv("APP_SECRET")
KNOWLEDGE_DOCX_ID = os.getenv("KNOWLEDGE_DOCX_ID")

if not APP_ID or not APP_SECRET:
    raise ValueError("Missing APP_ID or APP_SECRET. Please set them in your .env file.")

if not KNOWLEDGE_DOCX_ID:
    raise ValueError("Missing KNOWLEDGE_DOCX_ID. Please set it in your .env file.")


def main() -> None:
    client = (
        lark.Client.builder()
        .app_id(APP_ID)
        .app_secret(APP_SECRET)
        .log_level(lark.LogLevel.INFO)
        .build()
    )

    request = RawContentDocumentRequest.builder().document_id(KNOWLEDGE_DOCX_ID).build()
    response = client.docx.v1.document.raw_content(request)

    if response.code != 0:
        raise RuntimeError(f"Failed to read docx content. code={response.code}, msg={response.msg}")

    content = ""
    if response.data and response.data.content:
        content = response.data.content.strip()

    if not content:
        print("Document read succeeded, but the content is empty.")
        return

    preview = content[:1000]

    print(f"Document ID: {KNOWLEDGE_DOCX_ID}")
    print(f"Content length: {len(content)}")
    print("Preview:")
    print(preview)


if __name__ == "__main__":
    main()
