import os

from dotenv import load_dotenv
from openai import OpenAI


load_dotenv()

OPENAI_API_KEY = os.getenv("OPENAI_API_KEY")
OPENAI_MODEL = os.getenv("OPENAI_MODEL", "gpt-5.4-mini")
LLM_API_KEY = os.getenv("LLM_API_KEY") or OPENAI_API_KEY
LLM_BASE_URL = os.getenv("LLM_BASE_URL", "").strip()
LLM_MODEL = os.getenv("LLM_MODEL") or OPENAI_MODEL

if not LLM_API_KEY:
    raise ValueError("Missing LLM_API_KEY. Please set it in your .env file.")


def main() -> None:
    client_kwargs = {"api_key": LLM_API_KEY}
    if LLM_BASE_URL:
        client_kwargs["base_url"] = LLM_BASE_URL

    client = OpenAI(**client_kwargs)

    response = client.responses.create(
        model=LLM_MODEL,
        input="请用一句中文介绍你自己，并说明你适合做飞书机器人助手。",
    )

    print(f"Using model: {LLM_MODEL}")
    print("Model reply:")
    print(response.output_text)


if __name__ == "__main__":
    main()
