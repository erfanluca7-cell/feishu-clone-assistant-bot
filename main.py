import json
import os
import re
import subprocess
import uuid
from calendar import monthrange
from collections import deque
from datetime import date, datetime, time, timedelta
from concurrent.futures import ThreadPoolExecutor
from zoneinfo import ZoneInfo

import lark_oapi as lark
import requests
from apscheduler.schedulers.background import BackgroundScheduler
from dotenv import load_dotenv
from lark_oapi.api.calendar.v4 import (
    ListFreebusyRequest,
    ListFreebusyRequestBody,
)
from lark_oapi.api.bitable.v1 import AppTableRecord, CreateAppTableRecordRequest
from lark_oapi.api.bitable.v1 import ListAppTableRecordRequest, UpdateAppTableRecordRequest
from lark_oapi.api.application.v6 import P2ApplicationBotMenuV6
from lark_oapi.api.contact.v3 import GetUserRequest
from lark_oapi.api.im.v1 import (
    CreateMessageRequest,
    CreateMessageRequestBody,
    P2ImMessageReceiveV1,
    ReplyMessageRequest,
    ReplyMessageRequestBody,
)
from knowledge_base import DocxKnowledgeBase
from openai import APIConnectionError, APIError, AuthenticationError, OpenAI, RateLimitError
from pydantic import BaseModel
from typing import Literal


load_dotenv()

APP_ID = os.getenv("APP_ID")
APP_SECRET = os.getenv("APP_SECRET")
BITABLE_APP_TOKEN = os.getenv("BITABLE_APP_TOKEN")
BITABLE_TABLE_ID = os.getenv("BITABLE_TABLE_ID")
WEATHER_NOTIFY_OPEN_ID = os.getenv("WEATHER_NOTIFY_OPEN_ID")
WEATHER_LOCATION_NAME = os.getenv("WEATHER_LOCATION_NAME", "Sydney")
WEATHER_TIMEZONE_NAME = os.getenv("WEATHER_TIMEZONE", "Australia/Sydney")
WEATHER_LATITUDE = float(os.getenv("WEATHER_LATITUDE", "-33.8688"))
WEATHER_LONGITUDE = float(os.getenv("WEATHER_LONGITUDE", "151.2093"))
WEATHER_DAILY_CHECK_HOUR = int(os.getenv("WEATHER_DAILY_CHECK_HOUR", "9"))
WEATHER_DAILY_CHECK_MINUTE = int(os.getenv("WEATHER_DAILY_CHECK_MINUTE", "0"))
TODO_NOTIFY_OPEN_ID = os.getenv("TODO_NOTIFY_OPEN_ID") or WEATHER_NOTIFY_OPEN_ID
KNOWLEDGE_ADMIN_OPEN_ID = os.getenv("KNOWLEDGE_ADMIN_OPEN_ID")
OPENAI_API_KEY = os.getenv("OPENAI_API_KEY")
OPENAI_MODEL = os.getenv("OPENAI_MODEL", "gpt-5.4-mini")
LLM_API_KEY = os.getenv("LLM_API_KEY") or OPENAI_API_KEY
LLM_BASE_URL = os.getenv("LLM_BASE_URL", "").strip()
LLM_MODEL = os.getenv("LLM_MODEL") or OPENAI_MODEL
EMBEDDING_API_KEY = os.getenv("EMBEDDING_API_KEY") or LLM_API_KEY
EMBEDDING_BASE_URL = os.getenv("EMBEDDING_BASE_URL", "").strip() or LLM_BASE_URL
ASSISTANT_OWNER_NAME = os.getenv("ASSISTANT_OWNER_NAME", "Erfan")
KNOWLEDGE_DOCX_ID = os.getenv("KNOWLEDGE_DOCX_ID")
KNOWLEDGE_DOCX_IDS = os.getenv("KNOWLEDGE_DOCX_IDS")
KNOWLEDGE_CACHE_TTL_SECONDS = int(os.getenv("KNOWLEDGE_CACHE_TTL_SECONDS", "600"))
KNOWLEDGE_REGISTRY_PATH = os.getenv("KNOWLEDGE_REGISTRY_PATH", ".knowledge/registry.json")
KNOWLEDGE_INDEX_PATH = os.getenv("KNOWLEDGE_INDEX_PATH", ".knowledge/index.json")
KNOWLEDGE_EMBEDDING_MODEL = os.getenv("KNOWLEDGE_EMBEDDING_MODEL", "text-embedding-3-small")
EMBEDDING_MODEL = os.getenv("EMBEDDING_MODEL", "").strip() or KNOWLEDGE_EMBEDDING_MODEL
KNOWLEDGE_MIN_COMBINED_SCORE = float(os.getenv("KNOWLEDGE_MIN_COMBINED_SCORE", "1.0"))
KNOWLEDGE_MIN_SEMANTIC_SCORE = float(os.getenv("KNOWLEDGE_MIN_SEMANTIC_SCORE", "0.12"))
KNOWLEDGE_MIN_LEXICAL_SCORE = float(os.getenv("KNOWLEDGE_MIN_LEXICAL_SCORE", "2.0"))
LARK_CLI_BIN = os.getenv("LARK_CLI_BIN", "lark-cli")
LARK_CLI_TIMEOUT_SECONDS = int(os.getenv("LARK_CLI_TIMEOUT_SECONDS", "20"))
LARK_CLI_OUTPUT_LIMIT = int(os.getenv("LARK_CLI_OUTPUT_LIMIT", "3500"))

if not APP_ID or not APP_SECRET:
    raise ValueError("Missing APP_ID or APP_SECRET. Please set them in your .env file.")


def build_openai_compatible_client(api_key: str, base_url: str = "") -> OpenAI | None:
    if not api_key:
        return None

    client_kwargs = {"api_key": api_key}
    if base_url:
        client_kwargs["base_url"] = base_url
    return OpenAI(**client_kwargs)


api_client = (
    lark.Client.builder()
    .app_id(APP_ID)
    .app_secret(APP_SECRET)
    .log_level(lark.LogLevel.INFO)
    .build()
)
llm_client = build_openai_compatible_client(LLM_API_KEY, LLM_BASE_URL)
embedding_client = build_openai_compatible_client(EMBEDDING_API_KEY, EMBEDDING_BASE_URL)
knowledge_docx_ids = [item.strip() for item in (KNOWLEDGE_DOCX_IDS or "").split(",") if item.strip()]
if not knowledge_docx_ids and KNOWLEDGE_DOCX_ID:
    knowledge_docx_ids = [KNOWLEDGE_DOCX_ID]

knowledge_base = (
    DocxKnowledgeBase(
        api_client=api_client,
        answer_client=llm_client,
        embedding_client=embedding_client,
        model=LLM_MODEL,
        document_ids=knowledge_docx_ids,
        cache_ttl_seconds=KNOWLEDGE_CACHE_TTL_SECONDS,
        registry_path=KNOWLEDGE_REGISTRY_PATH,
        index_path=KNOWLEDGE_INDEX_PATH,
        embedding_model=EMBEDDING_MODEL,
        retrieval_min_combined_score=KNOWLEDGE_MIN_COMBINED_SCORE,
        retrieval_min_semantic_score=KNOWLEDGE_MIN_SEMANTIC_SCORE,
        retrieval_min_lexical_score=KNOWLEDGE_MIN_LEXICAL_SCORE,
    )
    if llm_client
    else None
)

TODO_FIELD_TASK = "任务内容"
TODO_FIELD_TIME_HINT = "时间描述"
TODO_FIELD_REQUESTER_NAME = "发起人姓名"
TODO_FIELD_REQUESTER_OPEN_ID = "发起人OpenID"
TODO_FIELD_RAW_MESSAGE = "原始消息"
TODO_FIELD_REMIND_AT = "提醒时间"
TODO_FIELD_STATUS = "状态"

TODO_TIME_PATTERNS = [
    "今天",
    "明天",
    "后天",
    "今晚",
    "晚上",
    "早上",
    "明早",
    "下午",
    "上午",
    "本周",
    "下周",
    "下个月",
]
TODO_TRIGGER_PATTERNS = [
    "帮我",
    "提醒我",
    "记得",
    "待办",
    "todo",
]
PROCESSED_MESSAGE_IDS = set()
PROCESSED_MESSAGE_QUEUE = deque()
MAX_PROCESSED_MESSAGES = 500
SYDNEY_TIMEZONE = ZoneInfo("Australia/Sydney")
WEATHER_TIMEZONE = ZoneInfo(WEATHER_TIMEZONE_NAME)
WEATHER_API_URL = "https://api.open-meteo.com/v1/forecast"
WEATHER_TEST_COMMANDS = {"天气提醒测试", "测试天气提醒", "下雨提醒测试", "weather reminder test", "test weather reminder"}
WEATHER_PUSH_TEST_COMMANDS = {
    "天气主动提醒测试",
    "测试天气主动提醒",
    "强制天气提醒测试",
    "weather push test",
    "test weather push",
}
TODO_REMINDER_TEST_COMMANDS = {"待办提醒测试", "测试待办提醒", "检查待办提醒", "todo reminder test", "test todo reminder"}
TODO_DEBUG_COMMANDS = {"待办调试", "调试待办", "查看待办调试", "todo debug", "debug todo"}
scheduler = BackgroundScheduler(timezone=SYDNEY_TIMEZONE)
PENDING_TODO_BY_CHAT: dict[str, "PendingTodo"] = {}
TODO_CANCEL_COMMANDS = {"取消待办", "取消", "算了", "不用了", "cancel todo", "cancel", "never mind"}
BOT_MENU_CREATE_TODO_KEY = "create_todo"
USER_LANGUAGE_BY_OPEN_ID: dict[str, str] = {}
CHAT_LANGUAGE_BY_ID: dict[str, str] = {}
MENU_TODO_CAPTURE_TTL_SECONDS = 180
MENU_TODO_CAPTURE_BY_OPEN_ID: dict[str, datetime] = {}
KNOWLEDGE_INGEST_EXECUTOR = ThreadPoolExecutor(max_workers=1)


def detect_reply_language(text: str) -> str:
    stripped_text = text.strip()
    if not stripped_text:
        return "zh"

    han_count = len(re.findall(r"[\u4e00-\u9fff]", stripped_text))
    latin_count = len(re.findall(r"[A-Za-z]", stripped_text))

    if han_count == 0 and latin_count > 0:
        return "en"
    if latin_count == 0 and han_count > 0:
        return "zh"
    if latin_count > han_count * 2:
        return "en"
    return "zh"


def remember_user_language(open_id: str, chat_id: str, language: str) -> None:
    if open_id:
        USER_LANGUAGE_BY_OPEN_ID[open_id] = language
    if chat_id:
        CHAT_LANGUAGE_BY_ID[chat_id] = language


def get_preferred_language(open_id: str = "", chat_id: str = "", fallback_language: str = "zh") -> str:
    if open_id and open_id in USER_LANGUAGE_BY_OPEN_ID:
        return USER_LANGUAGE_BY_OPEN_ID[open_id]
    if chat_id and chat_id in CHAT_LANGUAGE_BY_ID:
        return CHAT_LANGUAGE_BY_ID[chat_id]
    return fallback_language


def localize_text(key: str, language: str, **kwargs: str) -> str:
    messages = {
        "menu_create_todo_prompt": {
            "zh": "Please reply with the todo you'd like me to record for {owner_name}. For example: could you grant me access to the dashboard by tomorrow?",
            "en": "Please reply with the todo you'd like me to record for {owner_name}. For example: could you grant me access to the dashboard by tomorrow?",
        },
        "menu_unknown": {
            "zh": "你点击了菜单：{event_key}。如果这是新功能入口，我可以继续帮你接到机器人里。",
            "en": "You clicked the menu: {event_key}. If this should trigger a new feature, I can wire it into the bot next.",
        },
        "knowledge_ingest_usage": {
            "zh": "请发送 /eat 后跟飞书 Docx/Wiki 链接或文档 ID，例如：/eat https://feishu.cn/docx/xxxx",
            "en": "Send /eat followed by a Feishu Docx/Wiki link or document ID, for example: /eat https://feishu.cn/docx/xxxx",
        },
        "knowledge_ingest_not_configured": {
            "zh": "知识库功能还没有配置好，至少需要可用的 LLM / embedding 接口配置。",
            "en": "The knowledge-base feature is not configured yet. A working LLM and embedding configuration is required.",
        },
        "knowledge_ingest_invalid": {
            "zh": "我没有识别出有效的飞书 Docx/Wiki 链接或文档 ID。请把完整链接或正确的文档 ID 发给我。",
            "en": "I couldn't recognize a valid Feishu Docx/Wiki link or document ID. Please send the full link or a valid document ID.",
        },
        "knowledge_ingest_unreadable": {
            "zh": "我读不到这个文档内容。请确认这是可访问的飞书 Docx，并且应用已经有权限读取它。",
            "en": "I couldn't read this document. Please confirm it is an accessible Feishu Docx and that the app has permission to read it.",
        },
        "knowledge_ingest_unsupported": {
            "zh": "这个 Wiki 链接指向的不是可读取的 Docx 文档类型，我目前还不能把它加入知识库。",
            "en": "This Wiki link does not point to a readable Docx document type, so I can't add it to the knowledge base yet.",
        },
        "knowledge_ingest_added": {
            "zh": "已加入知识库：{title}\n文档 ID：{document_id}\n切片数：{chunk_count}\n当前知识库文档数：{document_count}",
            "en": "Added to the knowledge base: {title}\nDocument ID: {document_id}\nChunks: {chunk_count}\nKnowledge-base documents: {document_count}",
        },
        "knowledge_ingest_started": {
            "zh": "开始导入知识库文档了。我会在处理完成后再发你结果。",
            "en": "I've started importing the knowledge document. I'll send you the result after it finishes.",
        },
        "knowledge_ingest_refreshed": {
            "zh": "已刷新知识库文档：{title}\n文档 ID：{document_id}\n切片数：{chunk_count}\n当前知识库文档数：{document_count}",
            "en": "Refreshed the knowledge-base document: {title}\nDocument ID: {document_id}\nChunks: {chunk_count}\nKnowledge-base documents: {document_count}",
        },
        "knowledge_ingest_failed": {
            "zh": "导入知识库失败：{error}",
            "en": "Failed to ingest the knowledge document: {error}",
        },
        "knowledge_delete_usage": {
            "zh": "请发送 /shit 后跟飞书 Docx/Wiki 链接或文档 ID，例如：/shit https://feishu.cn/docx/xxxx",
            "en": "Send /shit followed by a Feishu Docx/Wiki link or document ID, for example: /shit https://feishu.cn/docx/xxxx",
        },
        "knowledge_delete_started": {
            "zh": "开始从知识库清理这个文档了。我会在处理完成后再发你结果。",
            "en": "I've started removing this document from the knowledge base. I'll send you the result after it finishes.",
        },
        "knowledge_delete_removed": {
            "zh": "已从知识库删除：{title}\n文档 ID：{document_id}\n删除切片数：{removed_chunk_count}\n当前知识库文档数：{document_count}",
            "en": "Removed from the knowledge base: {title}\nDocument ID: {document_id}\nRemoved chunks: {removed_chunk_count}\nKnowledge-base documents: {document_count}",
        },
        "knowledge_delete_not_found": {
            "zh": "知识库里没有找到这个文档。",
            "en": "This document was not found in the knowledge base.",
        },
        "knowledge_delete_static": {
            "zh": "这个文档仍然是启动配置里的静态知识库文档，不能只靠 /shit 删除。需要先从 .env 配置里移除。",
            "en": "This document is still configured as a static knowledge-base document at startup, so /shit alone cannot remove it. Remove it from .env first.",
        },
        "knowledge_delete_failed": {
            "zh": "清理知识库文档失败：{error}",
            "en": "Failed to remove the knowledge document: {error}",
        },
        "knowledge_list_usage": {
            "zh": "请直接发送 /kb 查看当前知识库文档列表。",
            "en": "Send /kb to view the current knowledge-base document list.",
        },
        "knowledge_list_not_configured": {
            "zh": "知识库功能还没有配置好。",
            "en": "The knowledge-base feature is not configured yet.",
        },
        "knowledge_list_empty": {
            "zh": "当前知识库里还没有文档。",
            "en": "The knowledge base is currently empty.",
        },
        "knowledge_list_header": {
            "zh": "当前知识库共有 {count} 篇文档：",
            "en": "The knowledge base currently has {count} documents:",
        },
        "knowledge_list_line": {
            "zh": "{index}. {title} | 文档 ID={document_id} | 切片数={chunk_count}",
            "en": "{index}. {title} | Document ID={document_id} | Chunks={chunk_count}",
        },
        "knowledge_access_denied": {
            "zh": "只有知识库管理员可以使用这个命令。",
            "en": "Only the knowledge-base admin can use this command.",
        },
        "agenda_usage": {
            "zh": "请直接发送 /agenda 查看你当前的飞书日程。",
            "en": "Send /agenda to view your current Feishu agenda.",
        },
        "agenda_access_denied": {
            "zh": "只有管理员可以使用这个日程命令。",
            "en": "Only the admin can use this agenda command.",
        },
        "agenda_empty": {
            "zh": "CLI 已执行成功，但当前没有返回任何日程内容。",
            "en": "The CLI command succeeded, but no agenda content was returned.",
        },
        "agenda_result": {
            "zh": "这是你当前的飞书日程：\n{output}",
            "en": "Here is your current Feishu agenda:\n{output}",
        },
        "agenda_failed": {
            "zh": "读取飞书日程失败：{error}",
            "en": "Failed to read the Feishu agenda: {error}",
        },
        "weather_no_rain": {
            "zh": "{location_name}未来 12 小时预报无雨。",
            "en": "No rain is forecast in {location_name} over the next 12 hours.",
        },
        "weather_rain_summary": {
            "zh": "{location_name}未来 12 小时可能下雨。最早可能在 {time} 开始，最大小时降水概率约 {probability}%。",
            "en": "Rain is possible in {location_name} over the next 12 hours. The earliest rain may start around {time}, with a peak hourly precipitation probability of about {probability}%.",
        },
        "weather_alert_prefix": {
            "zh": "天气提醒：{summary}",
            "en": "Weather alert: {summary}",
        },
        "todo_reminder_text": {
            "zh": "待办提醒：{task}\n发起人：{requester}\n提醒时间：{remind_at}\n原始消息：{raw_message}",
            "en": "Todo reminder: {task}\nRequested by: {requester}\nReminder time: {remind_at}\nOriginal message: {raw_message}",
        },
        "todo_debug_empty": {
            "zh": "当前没有读取到任何待办记录。",
            "en": "No todo records are currently available.",
        },
        "todo_debug_header": {
            "zh": "当前共读取到 {count} 条待办，下面展示前 {limit} 条：",
            "en": "{count} todo records were loaded. Showing the first {limit}:",
        },
        "todo_debug_line": {
            "zh": "- {task} | 状态={status} | 提醒时间={remind_at} | 已到期={is_due}",
            "en": "- {task} | status={status} | remind_at={remind_at} | due={is_due}",
        },
        "weather_query_failed": {
            "zh": "天气查询失败：{error}",
            "en": "Weather lookup failed: {error}",
        },
        "weather_test_result": {
            "zh": "天气提醒测试结果：{summary}",
            "en": "Weather reminder test result: {summary}",
        },
        "weather_push_test_sent": {
            "zh": "我刚刚发出了一条天气主动提醒测试消息。你可以检查是否收到了主动推送。",
            "en": "I just sent a weather proactive reminder test message. Please check whether you received the proactive push.",
        },
        "weather_push_test_message": {
            "zh": "天气主动提醒测试：这是一条强制发送的测试消息，用来验证主动推送链路是否正常。",
            "en": "Weather push test: this is a forced test message to verify the proactive push path is working.",
        },
        "weather_push_test_not_configured": {
            "zh": "天气主动提醒测试失败：还没有配置 WEATHER_NOTIFY_OPEN_ID。",
            "en": "Weather push test failed: WEATHER_NOTIFY_OPEN_ID is not configured yet.",
        },
        "weather_push_test_denied": {
            "zh": "只有天气提醒接收人或知识库管理员可以触发这条测试命令。",
            "en": "Only the weather reminder recipient or the knowledge-base admin can trigger this test command.",
        },
        "todo_check_done": {
            "zh": "我已经执行了一次待办提醒检查。你可以查看是否收到了主动提醒消息。",
            "en": "I just ran one todo reminder check. Please see whether you received the proactive reminder message.",
        },
        "todo_clarification_cancelled": {
            "zh": "好的，这条待办的时间补充流程已经取消。",
            "en": "Okay, I cancelled the time clarification flow for this todo.",
        },
        "todo_clarification_fallback": {
            "zh": "我还需要一个更明确的时间，比如“明天下午3点”或“下周五晚上6点”。",
            "en": "I still need a more specific time, for example \"tomorrow at 3 PM\" or \"next Friday at 6 PM\".",
        },
        "todo_follow_up_default": {
            "zh": "你希望我什么时候提醒 {owner_name}？",
            "en": "When would you like me to remind {owner_name}?",
        },
        "todo_time_saved": {
            "zh": "好的，我已经帮你把这个 todo 记录给 {owner_name} 了：{task}，提醒时间是 {remind_at}。",
            "en": "Okay, I've recorded this todo for {owner_name}: {task}. The reminder time is {remind_at}.",
        },
        "todo_write_failed": {
            "zh": "我识别到了时间，但写入多维表格失败了。",
            "en": "I understood the time, but failed to write the record into Bitable.",
        },
        "todo_saved_simple": {
            "zh": "好的，我已经帮你把这个 todo 记录给 {owner_name} 了：{task}。",
            "en": "Okay, I've recorded this todo for {owner_name}: {task}.",
        },
        "todo_saved_with_time": {
            "zh": "好的，我已经帮你把这个 todo 记录给 {owner_name} 了：{task}，提醒时间是 {remind_at}。",
            "en": "Okay, I've recorded this todo for {owner_name}: {task}. The reminder time is {remind_at}.",
        },
        "todo_saved_with_default_time": {
            "zh": "好的，我已经帮你把这个 todo 记录给 {owner_name} 了：{task}。你没有提供提醒时间，所以我先默认记成 {remind_at}。",
            "en": "Okay, I've recorded this todo for {owner_name}: {task}. Since no reminder time was provided, I set a default reminder for {remind_at}.",
        },
        "todo_not_configured": {
            "zh": "我识别到这像是一条待办，但多维表格还没有配置好。",
            "en": "This looks like a todo, but the Bitable configuration is still incomplete.",
        },
        "generic_received": {
            "zh": "你好，{name}。我已经收到你的消息：{text}",
            "en": "Hi {name}. I received your message: {text}",
        },
        "yes": {
            "zh": "是",
            "en": "yes",
        },
        "no": {
            "zh": "否",
            "en": "no",
        },
    }
    kwargs.setdefault("owner_name", ASSISTANT_OWNER_NAME)
    localized = messages.get(key, {})
    template = localized.get(language) or localized.get("zh") or ""
    return template.format(**kwargs)


def normalize_command_text(text: str) -> str:
    return re.sub(r"\s+", " ", text.strip()).lower()


def parse_eat_command_argument(text: str) -> str | None:
    match = re.match(r"(?is)^/eat\b(.*)$", text.strip())
    if not match:
        return None
    return match.group(1).strip()


def parse_shit_command_argument(text: str) -> str | None:
    match = re.match(r"(?is)^/shit\b(.*)$", text.strip())
    if not match:
        return None
    return match.group(1).strip()


def parse_kb_command_argument(text: str) -> str | None:
    match = re.match(r"(?is)^/kb\b(.*)$", text.strip())
    if not match:
        return None
    return match.group(1).strip()


def parse_agenda_command_argument(text: str) -> str | None:
    match = re.match(r"(?is)^/agenda\b(.*)$", text.strip())
    if not match:
        return None
    return match.group(1).strip()


def can_manage_knowledge_base(open_id: str) -> bool:
    return bool(KNOWLEDGE_ADMIN_OPEN_ID and open_id == KNOWLEDGE_ADMIN_OPEN_ID)


def can_trigger_weather_push_test(open_id: str) -> bool:
    allowed_open_ids = {item for item in {WEATHER_NOTIFY_OPEN_ID, KNOWLEDGE_ADMIN_OPEN_ID} if item}
    return bool(open_id and open_id in allowed_open_ids)


def is_text_in_language(text: str, language: str) -> bool:
    stripped_text = text.strip()
    if not stripped_text:
        return True

    han_count = len(re.findall(r"[\u4e00-\u9fff]", stripped_text))
    latin_count = len(re.findall(r"[A-Za-z]", stripped_text))

    if language == "en":
        if latin_count == 0 and han_count > 0:
            return False
        return latin_count >= han_count

    if language == "zh":
        if han_count == 0 and latin_count > 0:
            return False
        return han_count >= max(1, latin_count // 2)

    return True


def rewrite_text_in_language(text: str, target_language: str) -> str:
    if not llm_client or not text.strip() or is_text_in_language(text, target_language):
        return text

    language_name = "English" if target_language == "en" else "Chinese"

    try:
        response = llm_client.responses.create(
            model=LLM_MODEL,
            temperature=0,
            max_output_tokens=200,
            text={"verbosity": "low"},
            input=(
                f"Rewrite the following message in natural {language_name}. "
                "Keep the meaning unchanged. Do not add or remove information.\n"
                f"Message: {text}"
            ),
        )
    except Exception as exc:
        print(f"LLM language rewrite failed: {exc}")
        return text

    rewritten_text = (response.output_text or "").strip()
    if not rewritten_text:
        return text

    print(f"LLM reply language corrected to {target_language}.")
    return rewritten_text


class MessageAnalysis(BaseModel):
    intent: Literal["todo", "chat", "other"]
    reply: str
    todo_task: str = ""
    time_expression: str = ""
    time_status: Literal["schedulable", "needs_clarification", "none"] = "none"
    follow_up_question: str = ""


class TodoTimeClarification(BaseModel):
    is_resolved: bool
    time_expression: str = ""
    reply: str = ""
    follow_up_question: str = ""


class PendingTodo(BaseModel):
    task_content: str
    sender_name: str
    sender_open_id: str
    original_message: str


class UserProfile(BaseModel):
    open_id: str
    user_id: str = ""
    name: str = ""
    nickname: str = ""
    en_name: str = ""
    time_zone: str = ""

    @property
    def display_name(self) -> str:
        return self.name or self.nickname or self.en_name or self.open_id


def mark_message_processed(message_id: str) -> bool:
    if message_id in PROCESSED_MESSAGE_IDS:
        return False

    PROCESSED_MESSAGE_IDS.add(message_id)
    PROCESSED_MESSAGE_QUEUE.append(message_id)

    if len(PROCESSED_MESSAGE_QUEUE) > MAX_PROCESSED_MESSAGES:
        expired_message_id = PROCESSED_MESSAGE_QUEUE.popleft()
        PROCESSED_MESSAGE_IDS.discard(expired_message_id)

    return True


def set_menu_todo_capture(open_id: str) -> None:
    if not open_id:
        return

    MENU_TODO_CAPTURE_BY_OPEN_ID[open_id] = datetime.now(SYDNEY_TIMEZONE) + timedelta(
        seconds=MENU_TODO_CAPTURE_TTL_SECONDS
    )


def clear_menu_todo_capture(open_id: str) -> None:
    if open_id:
        MENU_TODO_CAPTURE_BY_OPEN_ID.pop(open_id, None)


def pop_active_menu_todo_capture(open_id: str) -> bool:
    if not open_id:
        return False

    expires_at = MENU_TODO_CAPTURE_BY_OPEN_ID.pop(open_id, None)
    if not expires_at:
        return False

    return expires_at > datetime.now(SYDNEY_TIMEZONE)


def resolve_remind_at(time_hint: str) -> str:
    now = datetime.now(SYDNEY_TIMEZONE)
    normalized_hint = time_hint.strip()

    explicit_time_match = re.search(
        r"(凌晨|早上|上午|中午|下午|傍晚|晚上)?\s*(\d{1,2})点(?:(\d{1,2})分?)?",
        normalized_hint,
    )
    explicit_hour = None
    explicit_minute = 0
    if explicit_time_match:
        period_text = explicit_time_match.group(1) or ""
        explicit_hour = int(explicit_time_match.group(2))
        explicit_minute = int(explicit_time_match.group(3) or 0)

        if period_text in {"下午", "傍晚", "晚上"} and explicit_hour < 12:
            explicit_hour += 12
        elif period_text == "中午" and explicit_hour < 11:
            explicit_hour += 12
        elif period_text == "凌晨" and explicit_hour == 12:
            explicit_hour = 0

    weekday_match = re.search(r"(((?:下)+|本)?(?:星期|周))([一二三四五六日天])(?:前)?", normalized_hint)
    if weekday_match:
        prefix = weekday_match.group(1) or ""
        weekday_text = weekday_match.group(3)
        weekday_map = {"一": 0, "二": 1, "三": 2, "四": 3, "五": 4, "六": 5, "日": 6, "天": 6}
        target_weekday = weekday_map[weekday_text]
        current_weekday = now.weekday()
        days_ahead = target_weekday - current_weekday

        if prefix.startswith("下"):
            weeks_ahead = prefix.count("下")
            days_ahead += 7 * weeks_ahead
        elif prefix in {"本周", "本星期"}:
            if days_ahead < 0:
                days_ahead += 7
        else:
            if days_ahead < 0:
                days_ahead += 7

        default_hour = 18 if "前" in normalized_hint else 9
        target = (now + timedelta(days=days_ahead)).replace(
            hour=explicit_hour if explicit_hour is not None else default_hour,
            minute=explicit_minute,
            second=0,
            microsecond=0,
        )
        if target <= now and prefix in {"本周", "本星期"}:
            target = target + timedelta(days=7)
        return target.strftime("%Y-%m-%d %H:%M")

    if "月底" in normalized_hint:
        last_day = monthrange(now.year, now.month)[1]
        target = now.replace(
            day=last_day,
            hour=explicit_hour if explicit_hour is not None else (18 if "前" in normalized_hint else 9),
            minute=explicit_minute,
            second=0,
            microsecond=0,
        )
        return target.strftime("%Y-%m-%d %H:%M")

    day_offset = None
    target_hour = None

    if "后天" in normalized_hint:
        day_offset = 2
    elif "明天" in normalized_hint:
        day_offset = 1
    elif "今天" in normalized_hint:
        day_offset = 0

    if explicit_hour is not None:
        target_hour = explicit_hour
    elif "明早" in normalized_hint or "早上" in normalized_hint or "上午" in normalized_hint:
        target_hour = 9
        if day_offset is None:
            day_offset = 1 if "明早" in normalized_hint else 0
    elif "下午" in normalized_hint:
        target_hour = 15
        if day_offset is None:
            day_offset = 0
    elif "今晚" in normalized_hint or "晚上" in normalized_hint:
        target_hour = 18
        if day_offset is None:
            day_offset = 0

    if day_offset is not None or target_hour is not None:
        target = (now + timedelta(days=day_offset or 0)).replace(
            hour=target_hour or 9,
            minute=explicit_minute,
            second=0,
            microsecond=0,
        )
        if target <= now:
            target = target + timedelta(days=1)
        return target.strftime("%Y-%m-%d %H:%M")

    if normalized_hint == "今天":
        target = now.replace(hour=9, minute=0, second=0, microsecond=0)
        if target <= now:
            target = now.replace(hour=18, minute=0, second=0, microsecond=0)
    elif normalized_hint == "明天":
        target = (now + timedelta(days=1)).replace(hour=9, minute=0, second=0, microsecond=0)
    elif normalized_hint == "后天":
        target = (now + timedelta(days=2)).replace(hour=9, minute=0, second=0, microsecond=0)
    elif normalized_hint in {"今晚", "晚上", "下午"}:
        target = now.replace(hour=18, minute=0, second=0, microsecond=0)
        if target <= now:
            target = target + timedelta(days=1)
    elif normalized_hint in {"明早", "早上", "上午"}:
        target = now.replace(hour=9, minute=0, second=0, microsecond=0)
        if target <= now:
            target = target + timedelta(days=1)
    elif normalized_hint == "本周":
        days_until_friday = max(0, 4 - now.weekday())
        target = (now + timedelta(days=days_until_friday)).replace(hour=18, minute=0, second=0, microsecond=0)
    elif normalized_hint == "下周":
        days_until_next_monday = (7 - now.weekday()) or 7
        target = (now + timedelta(days=days_until_next_monday)).replace(hour=9, minute=0, second=0, microsecond=0)
    elif normalized_hint == "下个月":
        if now.month == 12:
            target = now.replace(year=now.year + 1, month=1, day=1, hour=9, minute=0, second=0, microsecond=0)
        else:
            target = now.replace(month=now.month + 1, day=1, hour=9, minute=0, second=0, microsecond=0)
    else:
        target = (now + timedelta(days=1)).replace(hour=9, minute=0, second=0, microsecond=0)

    return target.strftime("%Y-%m-%d %H:%M")


def get_default_todo_remind_at() -> str:
    now = datetime.now(SYDNEY_TIMEZONE)
    target = (now + timedelta(days=1)).replace(hour=9, minute=0, second=0, microsecond=0)
    return target.strftime("%Y-%m-%d %H:%M")


def normalize_time_hint(raw_hint: str, fallback_text: str) -> str:
    source_text = raw_hint.strip() or fallback_text.strip()
    day_part = ""
    period_part = ""

    weekday_match = re.search(r"(((?:下)+|本)?(?:星期|周))[一二三四五六日天](?:前)?", source_text)
    if weekday_match:
        return weekday_match.group(0)

    if "月底" in source_text:
        return "月底前" if "前" in source_text else "月底"

    for pattern in ["后天", "明天", "今天", "下周", "本周", "下个月"]:
        if pattern in source_text:
            day_part = pattern
            break

    for pattern in ["明早", "早上", "上午", "下午", "今晚", "晚上"]:
        if pattern in source_text:
            period_part = pattern
            break

    if day_part and period_part:
        if period_part == "明早":
            return "明早"
        return f"{day_part}{period_part}"

    if day_part:
        return day_part

    if period_part:
        return period_part

    return "明天"


def cleanup_task_text(task_text: str) -> str:
    cleaned_text = task_text.strip()
    cleaned_text = re.sub(r"^(做个|做|安排|处理一下|处理|完成|请在)\s*", "", cleaned_text).strip()
    cleaned_text = re.sub(r"[。！？!?,，]+$", "", cleaned_text).strip()
    return cleaned_text


def analyze_message_with_llm(
    sender_name: str,
    text: str,
    reply_language: str,
    todo_only: bool = False,
) -> MessageAnalysis | None:
    if not llm_client:
        return None

    try:
        language_name = "English" if reply_language == "en" else "中文"
        if todo_only:
            prompt = (
                "你是一个飞书私人助理机器人的待办意图识别器。\n"
                "你的任务是判断用户消息是不是待办(todo)。\n"
                "只有在用户明确表达提醒、记录待办、帮忙做某事、记得做某事时，intent 才设为 todo。\n"
                "如果不是待办，intent 设为 chat 或 other，但不要回答用户问题。\n"
                f"本次 reply 和 follow_up_question 的目标语言必须是：{language_name}。\n"
                "如果 intent 不是 todo，reply 保持空字符串。\n"
                "当 intent=todo 时：\n"
                "1. todo_task 只保留任务本身，不要包含称呼和时间。\n"
                "2. time_expression 提取用户原话里的时间表达，如：明天下午、下周五前、月底前、今天晚上8点。\n"
                "3. 如果时间已经足够明确，可以直接安排提醒，则 time_status=schedulable。\n"
                "4. 如果时间很模糊，例如：有空、之后、回头、最近、到时候，time_status=needs_clarification，并在 follow_up_question 里用和用户相同的语言追问具体时间。\n"
                "5. 如果不是 todo，time_status=none，todo_task 和 time_expression 为空字符串。\n"
                f"用户姓名：{sender_name}\n"
                f"用户消息：{text}"
            )
        else:
            prompt = (
                "你是一个飞书私人助理机器人。\n"
                "你的工作不是死板分类，而是先判断消息是不是待办(todo)，如果不是，就直接自然地回答用户问题。\n"
                "只有在用户明确表达提醒、记录待办、帮忙做某事、记得做某事时，intent 才设为 todo。\n"
                "如果是知识问答、日常问题、闲聊、自我介绍、能力介绍、模型信息、业务讨论等，intent 设为 chat。\n"
                "如果无法明显判断，再设为 other。\n"
                f"本次 reply 和 follow_up_question 的目标语言必须是：{language_name}。\n"
                "reply 必须是直接给用户看的自然回复，语言要跟用户消息保持一致：用户说中文就回中文，用户说英文就回英文。\n"
                "不要说自己只是意图识别器，不要机械复述规则。\n"
                f"如果用户问你当前使用的模型，你要如实回答当前配置模型是 {LLM_MODEL}。\n"
                "如果用户问实时天气、实时新闻、实时股价等你当前没有直接数据的问题，要明确说明你现在没有实时数据，避免胡编。\n"
                "当 intent=todo 时：\n"
                "1. todo_task 只保留任务本身，不要包含称呼和时间。\n"
                "2. time_expression 提取用户原话里的时间表达，如：明天下午、下周五前、月底前、今天晚上8点。\n"
                "3. 如果时间已经足够明确，可以直接安排提醒，则 time_status=schedulable。\n"
                "4. 如果时间很模糊，例如：有空、之后、回头、最近、到时候，time_status=needs_clarification，并在 follow_up_question 里用和用户相同的语言追问具体时间。\n"
                "5. 如果不是 todo，time_status=none，todo_task 和 time_expression 为空字符串。\n"
                f"用户姓名：{sender_name}\n"
                f"用户消息：{text}"
            )
        response = llm_client.responses.parse(
            model=LLM_MODEL,
            text_format=MessageAnalysis,
            temperature=0.2,
            max_output_tokens=300,
            text={"verbosity": "low"},
            input=prompt,
        )
    except (APIConnectionError, RateLimitError, AuthenticationError, APIError) as exc:
        print(f"LLM request failed: {exc}")
        return None
    except Exception as exc:
        print(f"Unexpected LLM failure: {exc}")
        return None

    result = response.output_parsed
    if not result:
        print(f"LLM parse returned empty result. Raw output: {response.output_text}")
        return None

    result.reply = rewrite_text_in_language(result.reply, reply_language)
    result.follow_up_question = rewrite_text_in_language(result.follow_up_question, reply_language)

    print(
        "LLM todo detection result:" if todo_only else "LLM result:",
        lark.JSON.marshal(result.model_dump(), indent=2),
    )
    return result


def analyze_todo_time_clarification(task_content: str, text: str, reply_language: str) -> TodoTimeClarification | None:
    if not llm_client:
        return None

    try:
        language_name = "English" if reply_language == "en" else "中文"
        response = llm_client.responses.parse(
            model=LLM_MODEL,
            text_format=TodoTimeClarification,
            temperature=0.1,
            max_output_tokens=200,
            text={"verbosity": "low"},
            input=(
                "你是一个飞书待办助手，正在补全提醒时间。\n"
                "当前用户已经创建了一条待办，但时间还不够明确。\n"
                "你需要判断用户这次回复是否已经给出了足够明确的提醒时间。\n"
                "如果时间已经足够明确，is_resolved=true，并提取 time_expression。\n"
                "如果仍然不够明确，is_resolved=false，并给出 follow_up_question。\n"
                f"reply 和 follow_up_question 的目标语言必须是：{language_name}。\n"
                "reply 和 follow_up_question 的语言都要跟用户这次消息保持一致。\n"
                f"待办内容：{task_content}\n"
                f"用户这次回复：{text}"
            ),
        )
    except (APIConnectionError, RateLimitError, AuthenticationError, APIError) as exc:
        print(f"LLM time clarification failed: {exc}")
        return None
    except Exception as exc:
        print(f"Unexpected LLM clarification failure: {exc}")
        return None

    result = response.output_parsed
    if not result:
        print(f"LLM clarification parse returned empty result. Raw output: {response.output_text}")
        return None

    result.reply = rewrite_text_in_language(result.reply, reply_language)
    result.follow_up_question = rewrite_text_in_language(result.follow_up_question, reply_language)

    print("LLM clarification result:", lark.JSON.marshal(result.model_dump(), indent=2))
    return result


def send_text_message_to_open_id(open_id: str, text: str) -> bool:
    request = (
        CreateMessageRequest.builder()
        .receive_id_type("open_id")
        .request_body(
            CreateMessageRequestBody.builder()
            .receive_id(open_id)
            .msg_type("text")
            .content(json.dumps({"text": text}))
            .uuid(str(uuid.uuid4()))
            .build()
        )
        .build()
    )
    response = api_client.im.v1.message.create(request)

    if response.code != 0:
        print(f"Failed to send proactive message. code={response.code}, msg={response.msg}")
        return False

    return True


def trim_cli_output(text: str) -> str:
    stripped_text = text.strip()
    if len(stripped_text) <= LARK_CLI_OUTPUT_LIMIT:
        return stripped_text
    return f"{stripped_text[:LARK_CLI_OUTPUT_LIMIT].rstrip()}\n\n...[truncated]"


def run_lark_cli_command(args: list[str]) -> tuple[bool, str]:
    command = [LARK_CLI_BIN, *args]
    try:
        result = subprocess.run(
            command,
            capture_output=True,
            text=True,
            timeout=LARK_CLI_TIMEOUT_SECONDS,
            check=False,
        )
    except FileNotFoundError:
        return False, f"{LARK_CLI_BIN} is not installed on this server."
    except subprocess.TimeoutExpired:
        return False, f"{' '.join(command)} timed out after {LARK_CLI_TIMEOUT_SECONDS} seconds."
    except Exception as exc:
        return False, str(exc)

    stdout = (result.stdout or "").strip()
    stderr = (result.stderr or "").strip()
    combined_output = stdout or stderr

    if result.returncode != 0:
        print(
            "Lark CLI command failed:",
            lark.JSON.marshal(
                {
                    "command": command,
                    "returncode": result.returncode,
                    "stdout": stdout,
                    "stderr": stderr,
                },
                indent=2,
            ),
        )
        return False, combined_output or f"CLI exited with code {result.returncode}."

    print(
        "Lark CLI command succeeded:",
        lark.JSON.marshal(
            {
                "command": command,
                "returncode": result.returncode,
                "stdout_preview": trim_cli_output(stdout),
                "stderr_preview": trim_cli_output(stderr),
            },
            indent=2,
        ),
    )
    return True, trim_cli_output(combined_output)


def run_lark_cli_command_json(args: list[str]) -> tuple[bool, dict | list | str]:
    success, output = run_lark_cli_command(args)
    if not success:
        return False, output

    if not output:
        return True, {}

    try:
        return True, json.loads(output)
    except json.JSONDecodeError:
        return False, f"CLI returned non-JSON output: {output}"


def process_knowledge_ingest(open_id: str, document_reference: str, language: str) -> None:
    if not knowledge_base:
        send_text_message_to_open_id(open_id, localize_text("knowledge_ingest_not_configured", language))
        return

    try:
        ingest_result = knowledge_base.add_document(document_reference)
    except ValueError as exc:
        error_key = None
        if str(exc) == "invalid_docx_reference":
            error_key = "knowledge_ingest_invalid"
        elif str(exc) in {"failed_to_read_docx_content", "empty_docx_content"}:
            error_key = "knowledge_ingest_unreadable"
        elif str(exc) == "unsupported_wiki_node_type":
            error_key = "knowledge_ingest_unsupported"

        if error_key:
            send_text_message_to_open_id(open_id, localize_text(error_key, language))
        else:
            send_text_message_to_open_id(
                open_id,
                localize_text("knowledge_ingest_failed", language, error=str(exc)),
            )
        return
    except Exception as exc:
        send_text_message_to_open_id(
            open_id,
            localize_text("knowledge_ingest_failed", language, error=str(exc)),
        )
        return

    send_text_message_to_open_id(
        open_id,
        localize_text(
            "knowledge_ingest_refreshed" if ingest_result.already_exists else "knowledge_ingest_added",
            language,
            title=ingest_result.document_title,
            document_id=ingest_result.document_id,
            chunk_count=str(ingest_result.chunk_count),
            document_count=str(ingest_result.document_count),
        ),
    )


def process_knowledge_delete(open_id: str, document_reference: str, language: str) -> None:
    if not knowledge_base:
        send_text_message_to_open_id(open_id, localize_text("knowledge_ingest_not_configured", language))
        return

    try:
        delete_result = knowledge_base.remove_document(document_reference)
    except ValueError as exc:
        error_key = None
        if str(exc) == "invalid_docx_reference":
            error_key = "knowledge_ingest_invalid"
        elif str(exc) == "knowledge_document_not_found":
            error_key = "knowledge_delete_not_found"
        elif str(exc) == "knowledge_document_is_static":
            error_key = "knowledge_delete_static"
        if error_key:
            send_text_message_to_open_id(open_id, localize_text(error_key, language))
        else:
            send_text_message_to_open_id(
                open_id,
                localize_text("knowledge_delete_failed", language, error=str(exc)),
            )
        return
    except Exception as exc:
        send_text_message_to_open_id(
            open_id,
            localize_text("knowledge_delete_failed", language, error=str(exc)),
        )
        return

    send_text_message_to_open_id(
        open_id,
        localize_text(
            "knowledge_delete_removed",
            language,
            title=delete_result.document_title,
            document_id=delete_result.document_id,
            removed_chunk_count=str(delete_result.removed_chunk_count),
            document_count=str(delete_result.document_count),
        ),
    )


def build_knowledge_list_text(language: str) -> str:
    if not knowledge_base:
        return localize_text("knowledge_list_not_configured", language)

    documents = knowledge_base.list_documents()
    if not documents:
        return localize_text("knowledge_list_empty", language)

    lines = [
        localize_text("knowledge_list_header", language, count=str(len(documents))),
    ]
    for index, document in enumerate(documents, start=1):
        lines.append(
            localize_text(
                "knowledge_list_line",
                language,
                index=str(index),
                title=document.document_title,
                document_id=document.document_id,
                chunk_count=str(document.chunk_count),
            )
        )

    return "\n".join(lines)


def handle_bot_menu_click(data: P2ApplicationBotMenuV6) -> None:
    event = data.event
    if not event:
        return

    event_key = event.event_key or ""
    operator = event.operator
    operator_open_id = ""
    operator_name = "你"
    if operator:
        operator_name = operator.operator_name or operator_name
        if operator.operator_id and operator.operator_id.open_id:
            operator_open_id = operator.operator_id.open_id

    print("=" * 60)
    print("Received a bot menu click event")
    print(f"event_key: {event_key}")
    print(f"operator_name: {operator_name}")
    print(f"operator_open_id: {operator_open_id}")

    if not operator_open_id:
        print("Bot menu click ignored because operator open_id is missing.")
        return

    language = get_preferred_language(operator_open_id, fallback_language="en")

    if event_key == BOT_MENU_CREATE_TODO_KEY:
        set_menu_todo_capture(operator_open_id)
        send_text_message_to_open_id(
            operator_open_id,
            localize_text("menu_create_todo_prompt", language),
        )
        return

    send_text_message_to_open_id(
        operator_open_id,
        localize_text("menu_unknown", language, event_key=event_key),
    )


def get_weather_rain_forecast_summary(language: str = "zh") -> tuple[bool, str]:
    now = datetime.now(WEATHER_TIMEZONE).replace(minute=0, second=0, microsecond=0)
    end_time = now + timedelta(hours=12)

    response = requests.get(
        WEATHER_API_URL,
        params={
            "latitude": WEATHER_LATITUDE,
            "longitude": WEATHER_LONGITUDE,
            "hourly": "precipitation,precipitation_probability",
            "forecast_days": 2,
            "timezone": WEATHER_TIMEZONE_NAME,
        },
        timeout=20,
    )
    response.raise_for_status()
    data = response.json()

    hourly = data.get("hourly", {})
    times = hourly.get("time", [])
    precipitation_values = hourly.get("precipitation", [])
    probability_values = hourly.get("precipitation_probability", [])

    rainy_hours = []
    for index, time_text in enumerate(times):
        forecast_time = datetime.fromisoformat(time_text).replace(tzinfo=WEATHER_TIMEZONE)
        if forecast_time < now or forecast_time > end_time:
            continue

        precipitation = precipitation_values[index] if index < len(precipitation_values) else 0
        probability = probability_values[index] if index < len(probability_values) else 0

        if precipitation and precipitation > 0:
            rainy_hours.append(
                {
                    "time": forecast_time.strftime("%H:%M"),
                    "precipitation": precipitation,
                    "probability": probability,
                }
            )

    if not rainy_hours:
        return False, localize_text("weather_no_rain", language, location_name=WEATHER_LOCATION_NAME)

    first_rain = rainy_hours[0]
    max_probability = max(hour["probability"] for hour in rainy_hours)
    summary = localize_text(
        "weather_rain_summary",
        language,
        location_name=WEATHER_LOCATION_NAME,
        time=first_rain["time"],
        probability=str(max_probability),
    )
    return True, summary


def run_daily_weather_check() -> None:
    print(f"Running daily weather check for {WEATHER_LOCATION_NAME}...")

    if not WEATHER_NOTIFY_OPEN_ID:
        print("Weather reminder skipped. Missing WEATHER_NOTIFY_OPEN_ID.")
        return

    language = get_preferred_language(WEATHER_NOTIFY_OPEN_ID)

    try:
        will_rain, summary = get_weather_rain_forecast_summary(language)
    except requests.RequestException as exc:
        print(f"Weather reminder failed while requesting forecast: {exc}")
        return
    except Exception as exc:
        print(f"Weather reminder failed unexpectedly: {exc}")
        return

    print(summary)
    if will_rain:
        send_text_message_to_open_id(
            WEATHER_NOTIFY_OPEN_ID,
            localize_text("weather_alert_prefix", language, summary=summary),
        )


def start_weather_scheduler() -> None:
    if scheduler.running:
        return

    scheduler.add_job(
        run_daily_weather_check,
        "cron",
        hour=WEATHER_DAILY_CHECK_HOUR,
        minute=WEATHER_DAILY_CHECK_MINUTE,
        timezone=WEATHER_TIMEZONE,
        id="daily_weather_check",
        replace_existing=True,
    )
    scheduler.start()
    print(
        "Weather scheduler started. "
        f"Daily check time: {WEATHER_DAILY_CHECK_HOUR:02d}:{WEATHER_DAILY_CHECK_MINUTE:02d} {WEATHER_TIMEZONE_NAME}"
    )


def list_all_todo_records() -> list[AppTableRecord]:
    if not BITABLE_APP_TOKEN or not BITABLE_TABLE_ID:
        print("Todo reminder skipped. Missing BITABLE_APP_TOKEN or BITABLE_TABLE_ID.")
        return []

    all_records = []
    page_token = None

    while True:
        request_builder = (
            ListAppTableRecordRequest.builder()
            .app_token(BITABLE_APP_TOKEN)
            .table_id(BITABLE_TABLE_ID)
            .page_size(200)
        )

        if page_token:
            request_builder = request_builder.page_token(page_token)

        response = api_client.bitable.v1.app_table_record.list(request_builder.build())
        if response.code != 0:
            print(f"Failed to list todo records. code={response.code}, msg={response.msg}")
            return all_records

        if not response.data or not response.data.items:
            return all_records

        all_records.extend(response.data.items)

        if not response.data.has_more or not response.data.page_token:
            return all_records

        page_token = response.data.page_token


def normalize_text_field(value: object) -> str:
    if value is None:
        return ""
    if isinstance(value, str):
        return value.strip()
    if isinstance(value, list):
        return " ".join(str(item).strip() for item in value if str(item).strip())
    return str(value).strip()


def localize_todo_status(status: str, language: str) -> str:
    if language != "en":
        return status

    status_map = {
        "待处理": "pending",
        "已提醒": "reminded",
        "空": "empty",
    }
    return status_map.get(status, status)


def is_due_todo_record(record: AppTableRecord, now: datetime) -> bool:
    if not record.fields:
        return False

    status = normalize_text_field(record.fields.get(TODO_FIELD_STATUS))
    remind_at_text = normalize_text_field(record.fields.get(TODO_FIELD_REMIND_AT))

    if status != "待处理" or not remind_at_text:
        return False

    try:
        remind_at = datetime.strptime(remind_at_text, "%Y-%m-%d %H:%M").replace(tzinfo=SYDNEY_TIMEZONE)
    except ValueError:
        print(f"Invalid remind time format: {remind_at_text}")
        return False

    return remind_at <= now


def mark_todo_record_as_reminded(record: AppTableRecord) -> bool:
    if not record.record_id:
        return False

    request = (
        UpdateAppTableRecordRequest.builder()
        .app_token(BITABLE_APP_TOKEN)
        .table_id(BITABLE_TABLE_ID)
        .record_id(record.record_id)
        .request_body(
            AppTableRecord.builder()
            .fields({TODO_FIELD_STATUS: "已提醒"})
            .build()
        )
        .build()
    )
    response = api_client.bitable.v1.app_table_record.update(request)

    if response.code != 0:
        print(f"Failed to update todo status. code={response.code}, msg={response.msg}")
        return False

    return True


def build_todo_reminder_text(record: AppTableRecord, language: str = "zh") -> str:
    fields = record.fields or {}
    task_content = normalize_text_field(fields.get(TODO_FIELD_TASK)) or (
        "Untitled todo" if language == "en" else "未命名待办"
    )
    requester_name = normalize_text_field(fields.get(TODO_FIELD_REQUESTER_NAME)) or (
        "Unknown requester" if language == "en" else "未知发起人"
    )
    raw_message = normalize_text_field(fields.get(TODO_FIELD_RAW_MESSAGE))
    remind_at = normalize_text_field(fields.get(TODO_FIELD_REMIND_AT))

    return localize_text(
        "todo_reminder_text",
        language,
        task=task_content,
        requester=requester_name,
        remind_at=remind_at,
        raw_message=raw_message,
    )


def run_due_todo_check() -> None:
    print("Running due todo check...")

    if not TODO_NOTIFY_OPEN_ID:
        print("Todo reminder skipped. Missing TODO_NOTIFY_OPEN_ID.")
        return

    language = get_preferred_language(TODO_NOTIFY_OPEN_ID)
    now = datetime.now(SYDNEY_TIMEZONE)
    records = list_all_todo_records()

    if not records:
        print("No todo records found.")
        return

    due_records = [record for record in records if is_due_todo_record(record, now)]
    print(f"Due todo records found: {len(due_records)}")

    for record in due_records:
        reminder_text = build_todo_reminder_text(record, language)
        sent = send_text_message_to_open_id(TODO_NOTIFY_OPEN_ID, reminder_text)
        if not sent:
            continue

        updated = mark_todo_record_as_reminded(record)
        if updated:
            print(f"Todo record reminded and updated: {record.record_id}")


def build_todo_debug_text(language: str = "zh", limit: int = 5) -> str:
    now = datetime.now(SYDNEY_TIMEZONE)
    records = list_all_todo_records()

    if not records:
        return localize_text("todo_debug_empty", language)

    lines = [
        localize_text(
            "todo_debug_header",
            language,
            count=str(len(records)),
            limit=str(min(limit, len(records))),
        )
    ]

    for record in records[:limit]:
        fields = record.fields or {}
        task_content = normalize_text_field(fields.get(TODO_FIELD_TASK)) or (
            "Untitled todo" if language == "en" else "未命名待办"
        )
        status = normalize_text_field(fields.get(TODO_FIELD_STATUS)) or ("empty" if language == "en" else "空")
        remind_at = normalize_text_field(fields.get(TODO_FIELD_REMIND_AT)) or (
            "empty" if language == "en" else "空"
        )
        is_due = is_due_todo_record(record, now)
        lines.append(
            localize_text(
                "todo_debug_line",
                language,
                task=task_content,
                status=localize_todo_status(status, language),
                remind_at=remind_at,
                is_due=localize_text("yes", language) if is_due else localize_text("no", language),
            )
        )

    return "\n".join(lines)


def start_todo_scheduler() -> None:
    scheduler.add_job(
        run_due_todo_check,
        "interval",
        hours=1,
        id="due_todo_check",
        replace_existing=True,
    )
    print("Todo scheduler started. Scan interval: every 1 hour")


def get_user_profile_by_open_id(open_id: str) -> UserProfile:
    request = (
        GetUserRequest.builder()
        .user_id_type("open_id")
        .user_id(open_id)
        .build()
    )
    response = api_client.contact.v3.user.get(request)

    if response.code != 0:
        print(f"Failed to get user profile. code={response.code}, msg={response.msg}")
        return UserProfile(open_id=open_id)

    if not response.data or not response.data.user:
        print("Failed to get user profile. Response has no user data.")
        return UserProfile(open_id=open_id)

    user = response.data.user
    print(
        "User profile lookup result:",
        lark.JSON.marshal(
            {
                "open_id": user.open_id,
                "user_id": user.user_id,
                "name": user.name,
                "nickname": user.nickname,
                "en_name": user.en_name,
                "time_zone": user.time_zone,
            },
            indent=2,
        ),
    )

    return UserProfile(
        open_id=user.open_id or open_id,
        user_id=user.user_id or "",
        name=user.name or "",
        nickname=user.nickname or "",
        en_name=user.en_name or "",
        time_zone=user.time_zone or "",
    )


def reply_text_message(message_id: str, text: str) -> None:
    request = (
        ReplyMessageRequest.builder()
        .message_id(message_id)
        .request_body(
            ReplyMessageRequestBody.builder()
            .content(json.dumps({"text": text}))
            .msg_type("text")
            .uuid(str(uuid.uuid4()))
            .build()
        )
        .build()
    )
    response = api_client.im.v1.message.reply(request)

    if response.code != 0:
        print(f"Failed to reply message. code={response.code}, msg={response.msg}")


def build_docx_url(document_id: str) -> str:
    return f"https://feishu.cn/docx/{document_id}"


def shorten_doc_title(title: str, max_length: int = 32) -> str:
    compact_title = re.sub(r"\s+", " ", title).strip()
    if len(compact_title) <= max_length:
        return compact_title
    return f"{compact_title[: max_length - 3].rstrip()}..."


def reply_knowledge_post_message(message_id: str, answer: str, source_groups: list[dict], language: str) -> None:
    locale = "en_us" if language == "en" else "zh_cn"
    title = "Answer From Erfan's Knowledge Base" if language == "en" else "知识库回答"
    content: list[list[dict]] = []

    for line in answer.splitlines():
        if line.strip():
            content.append([{"tag": "text", "text": line}])

    if not content:
        content.append([{"tag": "text", "text": answer.strip()}])

    if source_groups:
        content.append(
            [
                {
                    "tag": "text",
                    "text": "Source: " if language == "en" else "来源：",
                }
            ]
        )

        for group in source_groups:
            chunk_label = (
                f"chunks {', '.join(str(number) for number in group['chunk_numbers'])}"
                if language == "en"
                else f"第 {', '.join(str(number) for number in group['chunk_numbers'])} 段"
            )
            content.append(
                [
                    {
                        "tag": "a",
                        "text": shorten_doc_title(group["document_title"]),
                        "href": build_docx_url(group["document_id"]),
                    },
                    {
                        "tag": "text",
                        "text": f" ({chunk_label})",
                    },
                ]
            )

    request = (
        ReplyMessageRequest.builder()
        .message_id(message_id)
        .request_body(
            ReplyMessageRequestBody.builder()
            .content(
                json.dumps(
                    {
                        locale: {
                            "title": title,
                            "content": content,
                        }
                    },
                    ensure_ascii=False,
                )
            )
            .msg_type("post")
            .uuid(str(uuid.uuid4()))
            .build()
        )
        .build()
    )
    response = api_client.im.v1.message.reply(request)

    if response.code != 0:
        print(f"Failed to reply knowledge post message. code={response.code}, msg={response.msg}")


def parse_todo_from_text(text: str) -> dict | None:
    normalized_text = text.strip()
    if not normalized_text:
        return None

    trigger = ""
    for pattern in TODO_TRIGGER_PATTERNS:
        if pattern in normalized_text:
            trigger = pattern
            break

    # Rules should only classify messages as todos when there is an explicit
    # reminder / task trigger. Time words like "今天" alone are too broad and
    # would incorrectly catch ordinary questions such as weather queries.
    if not trigger:
        return None

    time_hint = normalize_time_hint("", normalized_text)
    task_content = normalized_text

    parts = normalized_text.split(trigger, 1)
    if len(parts) == 2 and parts[1].strip():
        task_content = parts[1].strip()

    task_content = cleanup_task_text(task_content)

    if not task_content:
        return None

    return {
        "task_content": task_content,
        "time_hint": time_hint or "未识别",
        "remind_at": resolve_remind_at(time_hint),
    }


def build_todo_from_llm_result(text: str, llm_result: MessageAnalysis) -> dict | None:
    task_content = cleanup_task_text(llm_result.todo_task)
    if not task_content:
        return None

    raw_time_hint = llm_result.time_expression.strip()
    time_hint = raw_time_hint or normalize_time_hint("", text)

    return {
        "task_content": task_content,
        "time_hint": time_hint,
        "remind_at": resolve_remind_at(time_hint),
    }


def build_forced_todo_from_menu(text: str, llm_result: MessageAnalysis | None) -> tuple[dict | None, bool]:
    task_content = ""
    time_hint = ""

    if llm_result:
        task_content = cleanup_task_text(llm_result.todo_task)
        time_hint = llm_result.time_expression.strip()

    if not task_content:
        task_content = cleanup_task_text(text)

    if not task_content:
        return None, False

    if time_hint:
        return (
            {
                "task_content": task_content,
                "time_hint": time_hint,
                "remind_at": resolve_remind_at(time_hint),
            },
            False,
        )

    return (
        {
            "task_content": task_content,
            "time_hint": "未指定",
            "remind_at": get_default_todo_remind_at(),
        },
        True,
    )


def create_todo_record(
    sender_name: str,
    sender_open_id: str,
    raw_message: str,
    todo_info: dict,
) -> bool:
    if not BITABLE_APP_TOKEN or not BITABLE_TABLE_ID:
        print("Bitable is not configured yet. Missing BITABLE_APP_TOKEN or BITABLE_TABLE_ID.")
        return False

    request = (
        CreateAppTableRecordRequest.builder()
        .app_token(BITABLE_APP_TOKEN)
        .table_id(BITABLE_TABLE_ID)
        .request_body(
            AppTableRecord.builder()
            .fields(
                {
                    TODO_FIELD_TASK: todo_info["task_content"],
                    TODO_FIELD_TIME_HINT: todo_info["time_hint"],
                    TODO_FIELD_REQUESTER_NAME: sender_name,
                    TODO_FIELD_REQUESTER_OPEN_ID: sender_open_id,
                    TODO_FIELD_RAW_MESSAGE: raw_message,
                    TODO_FIELD_REMIND_AT: todo_info["remind_at"],
                    TODO_FIELD_STATUS: "待处理",
                }
            )
            .build()
        )
        .build()
    )
    response = api_client.bitable.v1.app_table_record.create(request)

    if response.code != 0:
        print(f"Failed to create todo record. code={response.code}, msg={response.msg}")
        return False

    current_time = datetime.now(SYDNEY_TIMEZONE).strftime("%Y-%m-%d %H:%M:%S %Z")
    print("Todo record created successfully.")
    print(f"Sydney current time when creating todo: {current_time}")
    if response.data and response.data.record:
        print(
            "Created record:",
            lark.JSON.marshal(
                {
                    "record_id": response.data.record.record_id,
                    "fields": response.data.record.fields,
                },
                indent=2,
            ),
        )
    return True


def handle_message(data: P2ImMessageReceiveV1) -> None:
    event = data.event
    sender_open_id = event.sender.sender_id.open_id
    chat_id = event.message.chat_id
    message_id = event.message.message_id
    message_type = event.message.message_type

    text = ""
    if event.message.content:
        try:
            content = json.loads(event.message.content)
            text = content.get("text", "")
        except json.JSONDecodeError:
            text = event.message.content

    if not mark_message_processed(message_id):
        print(f"Duplicate message ignored: {message_id}")
        return

    sender_profile = get_user_profile_by_open_id(sender_open_id)
    sender_name = sender_profile.display_name

    print("=" * 60)
    print("Received a message from Feishu")
    print(f"sender_name: {sender_name}")
    print(f"sender_open_id: {sender_open_id}")
    print(f"chat_id: {chat_id}")
    print(f"message_id: {message_id}")
    print(f"message_type: {message_type}")
    print(f"text: {text}")

    if message_type == "text":
        normalized_text = text.strip()
        command_text = normalize_command_text(normalized_text)
        reply_language = detect_reply_language(normalized_text)
        remember_user_language(sender_open_id, chat_id, reply_language)

        eat_argument = parse_eat_command_argument(normalized_text)
        if eat_argument is not None:
            if not can_manage_knowledge_base(sender_open_id):
                reply_text_message(message_id, localize_text("knowledge_access_denied", reply_language))
                return

            if not knowledge_base:
                reply_text_message(message_id, localize_text("knowledge_ingest_not_configured", reply_language))
                return

            if not eat_argument:
                reply_text_message(message_id, localize_text("knowledge_ingest_usage", reply_language))
                return

            reply_text_message(message_id, localize_text("knowledge_ingest_started", reply_language))
            KNOWLEDGE_INGEST_EXECUTOR.submit(process_knowledge_ingest, sender_open_id, eat_argument, reply_language)
            return

        delete_argument = parse_shit_command_argument(normalized_text)
        if delete_argument is not None:
            if not can_manage_knowledge_base(sender_open_id):
                reply_text_message(message_id, localize_text("knowledge_access_denied", reply_language))
                return

            if not knowledge_base:
                reply_text_message(message_id, localize_text("knowledge_ingest_not_configured", reply_language))
                return

            if not delete_argument:
                reply_text_message(message_id, localize_text("knowledge_delete_usage", reply_language))
                return

            reply_text_message(message_id, localize_text("knowledge_delete_started", reply_language))
            KNOWLEDGE_INGEST_EXECUTOR.submit(process_knowledge_delete, sender_open_id, delete_argument, reply_language)
            return

        kb_argument = parse_kb_command_argument(normalized_text)
        if kb_argument is not None:
            if not can_manage_knowledge_base(sender_open_id):
                reply_text_message(message_id, localize_text("knowledge_access_denied", reply_language))
                return

            if kb_argument:
                reply_text_message(message_id, localize_text("knowledge_list_usage", reply_language))
            else:
                reply_text_message(message_id, build_knowledge_list_text(reply_language))
            return

        agenda_argument = parse_agenda_command_argument(normalized_text)
        if agenda_argument is not None:
            if not can_manage_knowledge_base(sender_open_id):
                reply_text_message(message_id, localize_text("agenda_access_denied", reply_language))
                return

            if agenda_argument:
                reply_text_message(message_id, localize_text("agenda_usage", reply_language))
                return

            agenda_success, agenda_output = run_lark_cli_command(["calendar", "+agenda"])
            if not agenda_success:
                reply_text_message(
                    message_id,
                    localize_text("agenda_failed", reply_language, error=agenda_output),
                )
                return

            if not agenda_output:
                reply_text_message(message_id, localize_text("agenda_empty", reply_language))
                return

            reply_text_message(
                message_id,
                localize_text("agenda_result", reply_language, output=agenda_output),
            )
            return

        if command_text in WEATHER_TEST_COMMANDS:
            try:
                will_rain, summary = get_weather_rain_forecast_summary(reply_language)
            except requests.RequestException as exc:
                reply_text_message(message_id, localize_text("weather_query_failed", reply_language, error=str(exc)))
                return

            reply_text_message(message_id, localize_text("weather_test_result", reply_language, summary=summary))
            return

        if command_text in WEATHER_PUSH_TEST_COMMANDS:
            if not can_trigger_weather_push_test(sender_open_id):
                reply_text_message(message_id, localize_text("weather_push_test_denied", reply_language))
                return

            if not WEATHER_NOTIFY_OPEN_ID:
                reply_text_message(message_id, localize_text("weather_push_test_not_configured", reply_language))
                return

            language = get_preferred_language(WEATHER_NOTIFY_OPEN_ID, fallback_language=reply_language)
            send_text_message_to_open_id(
                WEATHER_NOTIFY_OPEN_ID,
                localize_text("weather_push_test_message", language),
            )
            reply_text_message(message_id, localize_text("weather_push_test_sent", reply_language))
            return

        if command_text in TODO_REMINDER_TEST_COMMANDS:
            run_due_todo_check()
            reply_text_message(message_id, localize_text("todo_check_done", reply_language))
            return

        if command_text in TODO_DEBUG_COMMANDS:
            reply_text_message(message_id, build_todo_debug_text(reply_language))
            return

        if command_text in TODO_CANCEL_COMMANDS and chat_id in PENDING_TODO_BY_CHAT:
            PENDING_TODO_BY_CHAT.pop(chat_id, None)
            clear_menu_todo_capture(sender_open_id)
            reply_text_message(message_id, localize_text("todo_clarification_cancelled", reply_language))
            return

        menu_capture_mode = pop_active_menu_todo_capture(sender_open_id)

        if chat_id in PENDING_TODO_BY_CHAT:
            pending_todo = PENDING_TODO_BY_CHAT[chat_id]
            clarification = analyze_todo_time_clarification(
                pending_todo.task_content,
                normalized_text,
                reply_language,
            )
            if clarification and clarification.is_resolved and clarification.time_expression.strip():
                resolved_time_expression = clarification.time_expression.strip()
                todo_info = {
                    "task_content": pending_todo.task_content,
                    "time_hint": resolved_time_expression,
                    "remind_at": resolve_remind_at(resolved_time_expression),
                }
                success = create_todo_record(
                    pending_todo.sender_name,
                    pending_todo.sender_open_id,
                    f"{pending_todo.original_message} | 时间补充：{normalized_text}",
                    todo_info,
                )
                if success:
                    PENDING_TODO_BY_CHAT.pop(chat_id, None)
                    reply_text_message(
                        message_id,
                        localize_text(
                            "todo_time_saved",
                            reply_language,
                            task=pending_todo.task_content,
                            remind_at=todo_info["remind_at"],
                        ),
                    )
                else:
                    reply_text_message(message_id, localize_text("todo_write_failed", reply_language))
                return

            reply_text_message(
                message_id,
                (clarification.follow_up_question if clarification else "")
                or localize_text("todo_clarification_fallback", reply_language),
            )
            return

        if menu_capture_mode:
            llm_result = analyze_message_with_llm(sender_name, normalized_text, reply_language)
            if llm_result and llm_result.time_status == "needs_clarification":
                task_content = cleanup_task_text(llm_result.todo_task) or cleanup_task_text(normalized_text)
                if task_content:
                    PENDING_TODO_BY_CHAT[chat_id] = PendingTodo(
                        task_content=task_content,
                        sender_name=sender_name,
                        sender_open_id=sender_open_id,
                        original_message=text,
                    )
                    reply_text_message(
                        message_id,
                        llm_result.follow_up_question or localize_text("todo_follow_up_default", reply_language),
                    )
                    return

            forced_todo_info, used_default_time = build_forced_todo_from_menu(normalized_text, llm_result)
            if forced_todo_info:
                success = create_todo_record(sender_name, sender_open_id, text, forced_todo_info)
                if success:
                    reply_text_message(
                        message_id,
                        localize_text(
                            "todo_saved_with_default_time" if used_default_time else "todo_saved_with_time",
                            reply_language,
                            task=forced_todo_info["task_content"],
                            remind_at=forced_todo_info["remind_at"],
                        ),
                    )
                else:
                    reply_text_message(message_id, localize_text("todo_not_configured", reply_language))
                return

        llm_result = analyze_message_with_llm(sender_name, normalized_text, reply_language, todo_only=True)
        if llm_result and llm_result.intent == "todo":
            if llm_result.time_status == "needs_clarification":
                task_content = cleanup_task_text(llm_result.todo_task)
                if task_content:
                    PENDING_TODO_BY_CHAT[chat_id] = PendingTodo(
                        task_content=task_content,
                        sender_name=sender_name,
                        sender_open_id=sender_open_id,
                        original_message=text,
                    )
                    reply_text_message(
                        message_id,
                        llm_result.follow_up_question or localize_text("todo_follow_up_default", reply_language),
                    )
                    return

            if llm_result.time_status == "schedulable":
                todo_info = build_todo_from_llm_result(normalized_text, llm_result)
                if todo_info:
                    success = create_todo_record(sender_name, sender_open_id, text, todo_info)
                    if success:
                        reply_text_message(
                            message_id,
                            localize_text(
                                "todo_saved_simple",
                                reply_language,
                                name=sender_name,
                                task=todo_info["task_content"],
                            ),
                        )
                    else:
                        reply_text_message(
                            message_id,
                            localize_text("todo_not_configured", reply_language),
                        )
                    return

        todo_info = parse_todo_from_text(text)

        if todo_info:
            success = create_todo_record(sender_name, sender_open_id, text, todo_info)
            if success:
                reply_text_message(
                    message_id,
                    localize_text(
                        "todo_saved_with_time",
                        reply_language,
                        name=sender_name,
                        task=todo_info["task_content"],
                        remind_at=todo_info["remind_at"],
                    ),
                )
            else:
                reply_text_message(
                    message_id,
                    localize_text("todo_not_configured", reply_language),
                )
            return

        knowledge_answer = None
        if knowledge_base:
            knowledge_answer = knowledge_base.answer(normalized_text, reply_language)
            if knowledge_answer:
                reply_knowledge_post_message(
                    message_id,
                    knowledge_answer.answer,
                    knowledge_base.build_source_groups(knowledge_answer.sources),
                    reply_language,
                )
                return

        llm_result = analyze_message_with_llm(sender_name, normalized_text, reply_language)
        if llm_result and llm_result.reply:
            reply_text_message(message_id, llm_result.reply)
            return

        reply_text_message(
            message_id,
            localize_text("generic_received", reply_language, name=sender_name, text=text),
        )


event_handler = (
    lark.EventDispatcherHandler.builder("", "", lark.LogLevel.INFO)
    .register_p2_im_message_receive_v1(handle_message)
    .register_p2_application_bot_menu_v6(handle_bot_menu_click)
    .build()
)

client = lark.ws.Client(
    APP_ID,
    APP_SECRET,
    event_handler=event_handler,
    log_level=lark.LogLevel.INFO,
)


if __name__ == "__main__":
    print("Feishu bot is starting...")
    print("Waiting for incoming messages...")
    start_weather_scheduler()
    start_todo_scheduler()
    client.start()
