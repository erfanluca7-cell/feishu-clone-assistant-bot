# Feishu Assistant Bot

[English](README.md) | [简体中文](README.zh-CN.md)

A lightweight Feishu personal assistant bot built with Python and the Feishu OpenAPI SDK.

Current stable capabilities:

- Capture todos from chat and store them in Feishu Bitable
- Remind on due todos with a background scheduler
- Ingest Feishu Docx/Wiki content into a local knowledge base with `/eat`
- Remove knowledge documents with `/shit`
- List current knowledge documents with `/kb`
- Answer questions grounded in the imported knowledge base
- Send daily weather reminders for a configurable location
- Run as a long-connection Feishu event bot

This repository is intended to be a practical template that others can fork and adapt for their own Feishu assistant.

## Stack

- Python 3.11+
- Feishu OpenAPI Python SDK (`lark-oapi`)
- OpenAI-compatible LLM / embedding API
- APScheduler
- Local JSON persistence for the knowledge base

## Project Structure

- `main.py`: bot entrypoint, event handling, reminders, todo flow
- `knowledge_base.py`: local chunking, indexing, retrieval, persistence
- `.env.example`: required environment variables
- `requirements.txt`: Python dependencies

## What You Need In Feishu

Create a Feishu custom app and enable:

1. Bot capability
2. Event subscription with long connection
3. The APIs your bot actually uses

Minimum practical setup for this template:

- Message receive/reply
- Bot menu events if you use custom menus
- Bitable read/write if you use todo storage
- Docx/Wiki/Drive read permissions if you use the knowledge base

This project uses Feishu long connection. It does not need a public event callback URL for normal event delivery.

## Model Provider Notes

The default examples in this repository still use the **official OpenAI endpoint**, because that is the easiest configuration to understand.

- Default `LLM_API_KEY`: `sk-xxx`
- Default `LLM_MODEL`: `gpt-5.4-mini`
- Default `EMBEDDING_MODEL`: `text-embedding-3-small`

If you use Volcengine Ark / Doubao, Azure OpenAI, or another OpenAI-compatible service, you can override:

- `LLM_BASE_URL`
- `LLM_MODEL`
- `EMBEDDING_API_KEY`
- `EMBEDDING_BASE_URL`
- `EMBEDDING_MODEL`

One important note:

- The current code uses both the `Responses API` and the `Embeddings API`, so your provider must support both.
- In plain English: the bot needs one API for answering / reasoning, and another API for turning text into vectors for knowledge-base search. If a provider only supports chat but not embeddings, the knowledge base will not work.

## Environment Variables

Copy `.env.example` to `.env` and fill in your own values.

The `.env.example` file now marks each section as `Required` or `Optional`.

- If a section is marked `Required`, you should treat it as mandatory for that feature to work.
- If a section is marked `Optional`, you can leave it empty unless you need that feature.
- The simplest first run is usually: Feishu app credentials, Bitable config, and one working LLM provider.

### Required Core Settings

`APP_ID`
- What it is: your Feishu app ID.
- Why it is needed: the bot uses it to authenticate with Feishu OpenAPI and the long-connection WebSocket.
- How to get it: open your Feishu custom app and copy the App ID from the app credentials/basic info page.
- Example:
```env
APP_ID=cli_xxx
```

`APP_SECRET`
- What it is: your Feishu app secret.
- Why it is needed: required together with `APP_ID` to sign API requests and open the long connection.
- How to get it: same place as `APP_ID`, in the Feishu app credentials page.
- Example:
```env
APP_SECRET=xxx
```

`LLM_API_KEY`
- What it is: API key for your chat / reasoning model provider.
- Why it is needed: used for message analysis, response generation, and grounded knowledge-base answers.
- How to get it: from your provider console. This project uses the OpenAI Python SDK but supports OpenAI-compatible APIs.
- Example:
```env
LLM_API_KEY=sk-xxx
```

`LLM_MODEL`
- What it is: model name used for chat / reasoning.
- Why it is needed: controls which model the bot uses for general language tasks.
- How to get it: from your provider documentation or model list.
- Important: `gpt-5.4-mini` is only an OpenAI example. If you use another provider, replace it with a model name or endpoint ID supported by that provider.
- Example:
```env
LLM_MODEL=gpt-5.4-mini
```

### Optional Model Provider Settings

`LLM_BASE_URL`
- What it is: custom base URL for an OpenAI-compatible API.
- Why it is needed: lets you use Azure OpenAI or another OpenAI-compatible backend instead of the official OpenAI endpoint.
- How to get it: from your provider endpoint configuration.
- Official OpenAI case: leave it empty.
- Ark example: you can set it to `https://ark.cn-beijing.volces.com/api/v3`.
- Example:
```env
LLM_BASE_URL=
```

`EMBEDDING_API_KEY`
- What it is: API key for the embedding provider.
- Why it is needed: lets you use a different embedding backend from the chat model backend.
- How to get it: from your embedding provider console.
- Default behavior: if left empty, the bot falls back to `LLM_API_KEY`.

`EMBEDDING_BASE_URL`
- What it is: custom base URL for the embedding provider.
- Why it is needed: useful when embeddings come from a different OpenAI-compatible service.
- Default behavior: if left empty, the bot falls back to `LLM_BASE_URL`.

`EMBEDDING_MODEL`
- What it is: embedding model name.
- Why it is needed: used when indexing and searching the knowledge base.
- Important: `text-embedding-3-small` is only an OpenAI example. If you use another embedding provider, replace it with a model name supported by that provider.
- Example:
```env
EMBEDDING_MODEL=text-embedding-3-small
```

Backward compatibility:

- `OPENAI_API_KEY` and `OPENAI_MODEL` are still accepted as legacy fallbacks, but new setups should prefer `LLM_*` and `EMBEDDING_*`.

### Todo / Bitable Settings

`BITABLE_APP_TOKEN`
- What it is: Feishu Bitable app token.
- Why it is needed: the bot writes and reads todo records from this Bitable.
- How to get it: open the target Bitable in Feishu and copy the app token from the URL or Bitable metadata.
- Example:
```env
BITABLE_APP_TOKEN=bascn_xxx
```

`BITABLE_TABLE_ID`
- What it is: table ID inside the Bitable.
- Why it is needed: tells the bot which table stores todo items.
- How to get it: open the target table and copy the table ID from the URL or Feishu table metadata.
- Example:
```env
BITABLE_TABLE_ID=tblxxxxxx
```

### User / Permission Routing

`WEATHER_NOTIFY_OPEN_ID`
- What it is: the Feishu open_id of the user who should receive weather reminders.
- Why it is needed: proactive weather reminder messages are sent to this user.
- How to get it:
  - easiest: run the bot, send it a message, and read the `sender_open_id` in the logs
  - or fetch the user profile through Feishu APIs
- Example:
```env
WEATHER_NOTIFY_OPEN_ID=ou_xxx
```

`TODO_NOTIFY_OPEN_ID`
- What it is: the Feishu open_id of the user who should receive due todo reminders.
- Why it is needed: proactive todo reminder messages are sent to this user.
- Default behavior: if omitted, the bot falls back to `WEATHER_NOTIFY_OPEN_ID`.

`KNOWLEDGE_ADMIN_OPEN_ID`
- What it is: the Feishu open_id allowed to run knowledge-base management commands.
- Why it is needed: `/eat`, `/shit`, and `/kb` are restricted to this admin.
- Recommendation: treat this as required if you want knowledge-base management enabled safely.
- If it is omitted: no one can use the knowledge-base management commands.

### Weather Reminder Settings

`WEATHER_LOCATION_NAME`
- What it is: display name for the weather location.
- Why it is needed: used in reminder text shown to users.
- Example:
```env
WEATHER_LOCATION_NAME=Sydney
```

`WEATHER_TIMEZONE`
- What it is: IANA timezone name for the weather location.
- Why it is needed: controls local time interpretation and scheduler display.
- Example:
```env
WEATHER_TIMEZONE=Australia/Sydney
```

`WEATHER_LATITUDE`
`WEATHER_LONGITUDE`
- What they are: coordinates for the weather lookup.
- Why they are needed: Open-Meteo is queried by latitude and longitude.
- How to get them: from any map service or geocoding tool.
- Example:
```env
WEATHER_LATITUDE=-33.8688
WEATHER_LONGITUDE=151.2093
```

`WEATHER_DAILY_CHECK_HOUR`
`WEATHER_DAILY_CHECK_MINUTE`
- What they are: time of day for the daily weather check.
- Why they are needed: controls when the proactive weather reminder job runs.
- Example:
```env
WEATHER_DAILY_CHECK_HOUR=9
WEATHER_DAILY_CHECK_MINUTE=0
```

### Knowledge Base Settings

`KNOWLEDGE_REGISTRY_PATH`
- What it is: local file storing the document registry.
- Why it is needed: tracks which documents were imported into the knowledge base.
- Default:
```env
KNOWLEDGE_REGISTRY_PATH=.knowledge/registry.json
```

`KNOWLEDGE_INDEX_PATH`
- What it is: local file storing chunk text and embeddings.
- Why it is needed: powers retrieval without rebuilding the index every startup.
- Default:
```env
KNOWLEDGE_INDEX_PATH=.knowledge/index.json
```

`KNOWLEDGE_DOCX_ID`
`KNOWLEDGE_DOCX_IDS`
- What they are: optional static startup documents.
- Why they are needed: preload one or more Feishu Docx documents on startup.
- Recommendation: if you prefer runtime management with `/eat`, you can leave these empty.

`KNOWLEDGE_CACHE_TTL_SECONDS`
- What it is: in-memory cache TTL for loaded chunks.
- Why it is needed: reduces repeated index reloads.

`KNOWLEDGE_MIN_COMBINED_SCORE`
`KNOWLEDGE_MIN_SEMANTIC_SCORE`
`KNOWLEDGE_MIN_LEXICAL_SCORE`
- What they are: retrieval thresholds.
- Why they are needed: control whether weak matches should be ignored before answer generation.

### Optional Cosmetic Settings

`ASSISTANT_OWNER_NAME`
- What it is: display name used in user-facing bot copy.
- Why it is needed: useful if the bot is positioned as a personal assistant for one person.
- Example:
```env
ASSISTANT_OWNER_NAME=Your Name
```

## Local Run

```bash
cd /path/to/feishu_assistant_bot
python3 -m venv .venv
. .venv/bin/activate
pip install -U pip
pip install -r requirements.txt
python main.py
```

If startup is correct, you should see logs showing:

- the bot started
- the weather scheduler started
- the todo scheduler started
- the WebSocket connection to Feishu succeeded

## Commands

Current stable commands:

- `/eat <docx-or-wiki-link>`
- `/shit <docx-or-wiki-link>`
- `/kb`
- `/agenda`

Other bot behaviors:

- natural-language todo capture
- weather reminder test
- todo reminder test

## Knowledge Base

The knowledge base is persisted locally and is not committed to Git:

- `.knowledge/registry.json`
- `.knowledge/index.json`

This means:

- `/eat` writes local metadata and embeddings
- `/shit` removes local metadata and embeddings
- if you deploy to another machine, the knowledge base does not move automatically unless you re-import or copy the `.knowledge` directory

## Deployment

The simplest production setup is:

1. Deploy to a Linux server
2. Keep the process running with `systemd`
3. Store `.knowledge/` on persistent disk

Typical flow:

```bash
scp main.py knowledge_base.py requirements.txt .env root@your-server:/root/feishu_assistant_bot/
ssh root@your-server
cd /root/feishu_assistant_bot
python3 -m venv .venv
. .venv/bin/activate
pip install -r requirements.txt
systemctl restart feishu-bot
```

## Security Notes

Before publishing your own fork:

- never commit `.env`
- never commit `.knowledge/`
- do not hardcode your own open IDs, secrets, or server IPs
- review any debug or smoke-test scripts before making the repository public

## Known Limits

- The current knowledge base is local-file based, not a full vector database
- That means chunks and embeddings are stored in local JSON files and retrieved in Python code, instead of using Pinecone, Qdrant, pgvector, Milvus, or another dedicated vector database
- The bot is optimized for a single-owner personal assistant workflow
- Advanced meeting scheduling and OAuth-based personal calendar actions are not included in the current stable version

## License

This project is released under the MIT License. See `LICENSE`.
