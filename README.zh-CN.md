# Feishu Assistant Bot

[English](README.md) | [简体中文](README.zh-CN.md)

一个基于 Python 和飞书 OpenAPI SDK 的轻量级飞书私人助理机器人模板。

当前稳定能力：

- 从聊天中识别并记录待办到飞书多维表格
- 定时扫描到期待办并主动提醒
- 通过 `/eat` 导入飞书 Docx/Wiki 到本地知识库
- 通过 `/shit` 删除知识库文档
- 通过 `/kb` 查看当前知识库文档列表
- 基于导入的知识库进行问答
- 支持自定义地点的每日天气提醒
- 使用飞书长连接模式接收事件

这个仓库的目标是作为一个实用模板，方便别人 fork 后做自己的飞书助理。

## 技术栈

- Python 3.11+
- 飞书 OpenAPI Python SDK (`lark-oapi`)
- OpenAI 兼容协议的 LLM / embedding 接口
- APScheduler
- 本地 JSON 持久化知识库

## 项目结构

- `main.py`：机器人主入口、事件处理、提醒逻辑、待办流程
- `knowledge_base.py`：本地切片、索引、检索、持久化
- `.env.example`：环境变量示例
- `requirements.txt`：Python 依赖

## 飞书侧需要准备什么

你需要先创建一个飞书自建应用，并启用：

1. 机器人能力
2. 事件订阅，接收方式选择长连接
3. 项目实际用到的 OpenAPI 权限

这个模板最小可用的一组能力通常包括：

- 消息接收与回复
- 机器人菜单事件（如果你要用菜单）
- 多维表格读写（如果你要用待办功能）
- Docx/Wiki/Drive 读取（如果你要用知识库）

这个项目使用的是飞书长连接模式，所以正常接收事件时**不需要公网回调地址**。

## 模型提供商说明

README 和 `.env.example` 里的默认示例仍然使用 **OpenAI 官方接口**，因为这组配置最容易理解。

- 默认示例 `LLM_API_KEY`：`sk-xxx`
- 默认示例 `LLM_MODEL`：`gpt-5.4-mini`
- 默认示例 `EMBEDDING_MODEL`：`text-embedding-3-small`

如果你用的是火山方舟 / 豆包、Azure OpenAI 或其他 OpenAI 兼容服务，也可以直接替换：

- `LLM_BASE_URL`
- `LLM_MODEL`
- `EMBEDDING_API_KEY`
- `EMBEDDING_BASE_URL`
- `EMBEDDING_MODEL`

注意一点：

- 这个项目当前代码调用的是 `Responses API` 和 `Embeddings API`，所以你选的服务商需要同时兼容这两类接口。
- 说人话就是：bot 既需要“回答问题/做推理”的接口，也需要“把文本转成向量做知识库检索”的接口。只支持聊天、不支持 embedding 的服务商，知识库功能会跑不起来。

## 环境变量

复制 `.env.example` 为 `.env`，然后填入你自己的配置。

`.env.example` 现在已经按分组标了 `Required` 和 `Optional`：

- 标成 `Required` 的分组，表示这部分配置对对应能力是必需的。
- 标成 `Optional` 的分组，表示你不用那个能力时可以先留空。
- 最小可跑通的一组通常是：飞书应用凭证、多维表格配置、以及一套可用的 LLM 配置。

### 核心必填配置

`APP_ID`
- 含义：飞书应用的 App ID。
- 作用：bot 用它连接飞书 OpenAPI 和长连接 WebSocket。
- 获取方式：在飞书开放平台打开你的应用，在“凭证”或“基础信息”页面复制 App ID。
- 示例：
```env
APP_ID=cli_xxx
```

`APP_SECRET`
- 含义：飞书应用的 App Secret。
- 作用：和 `APP_ID` 一起用于调用飞书 API 和建立长连接。
- 获取方式：和 `APP_ID` 在同一个飞书应用凭证页面获取。
- 示例：
```env
APP_SECRET=xxx
```

`LLM_API_KEY`
- 含义：聊天 / 推理模型提供商的 API Key。
- 作用：用于消息理解、回复生成、知识库问答等能力。
- 获取方式：去你使用的模型服务提供商控制台申请。项目底层用的是 OpenAI Python SDK，但支持 OpenAI 兼容协议接口。
- 示例：
```env
LLM_API_KEY=sk-xxx
```

`LLM_MODEL`
- 含义：聊天 / 推理模型名称。
- 作用：控制 bot 用哪个模型处理对话和推理任务。
- 获取方式：看你的模型服务提供商文档或模型列表。
- 注意：`gpt-5.4-mini` 只是 OpenAI 的示例模型名。如果你用的是别的服务商，需要改成那个服务商支持的模型名或 endpoint ID。
- 示例：
```env
LLM_MODEL=gpt-5.4-mini
```

### 模型接口相关可选配置

`LLM_BASE_URL`
- 含义：自定义的 OpenAI 兼容协议接口地址。
- 作用：如果你不用 OpenAI 官方地址，而是 Azure OpenAI 或其他兼容接口，就需要配置它。
- 获取方式：来自你的模型服务提供商的接口地址配置。
- OpenAI 官方接口场景：留空即可。
- 火山方舟示例：可配为 `https://ark.cn-beijing.volces.com/api/v3`。
- 示例：
```env
LLM_BASE_URL=
```

`EMBEDDING_API_KEY`
- 含义：embedding 服务的 API Key。
- 作用：允许 embedding 和聊天模型使用不同的服务商。
- 获取方式：从 embedding 服务提供商控制台获取。
- 默认行为：留空时自动回退到 `LLM_API_KEY`。

`EMBEDDING_BASE_URL`
- 含义：embedding 服务的 OpenAI 兼容接口地址。
- 作用：允许 embedding 接口和聊天接口走不同地址。
- 默认行为：留空时自动回退到 `LLM_BASE_URL`。

`EMBEDDING_MODEL`
- 含义：embedding 模型名称。
- 作用：知识库切片向量化和检索时使用。
- 注意：`text-embedding-3-small` 只是 OpenAI 的示例模型名。如果你用的是别的 embedding 服务商，需要改成那个服务商支持的模型名。
- 示例：
```env
EMBEDDING_MODEL=text-embedding-3-small
```

兼容旧配置：

- 当前仍兼容 `OPENAI_API_KEY` 和 `OPENAI_MODEL`，作为旧环境变量 fallback，但新配置建议统一使用 `LLM_*` 和 `EMBEDDING_*`。

### Todo / 多维表格配置

`BITABLE_APP_TOKEN`
- 含义：飞书多维表格的 app token。
- 作用：bot 会把待办写入这个多维表格，并从中读取待提醒任务。
- 获取方式：打开目标多维表格，从页面 URL 或表格元数据中复制 app token。
- 示例：
```env
BITABLE_APP_TOKEN=bascn_xxx
```

`BITABLE_TABLE_ID`
- 含义：多维表格中的具体 table ID。
- 作用：指定待办记录存在哪个表里。
- 获取方式：打开目标表，从 URL 或表格信息里复制 table ID。
- 示例：
```env
BITABLE_TABLE_ID=tblxxxxxx
```

### 用户和权限路由配置

`WEATHER_NOTIFY_OPEN_ID`
- 含义：接收天气提醒的飞书用户 open_id。
- 作用：天气主动提醒会发给这个人。
- 获取方式：
  - 最简单：启动 bot 后给它发一条消息，从日志里的 `sender_open_id` 取值
  - 或用飞书用户资料 API 查询
- 示例：
```env
WEATHER_NOTIFY_OPEN_ID=ou_xxx
```

`TODO_NOTIFY_OPEN_ID`
- 含义：接收到期待办提醒的飞书用户 open_id。
- 作用：待办到期后，主动提醒会发给这个人。
- 默认行为：留空时会回退到 `WEATHER_NOTIFY_OPEN_ID`。

`KNOWLEDGE_ADMIN_OPEN_ID`
- 含义：允许执行知识库管理命令的管理员 open_id。
- 作用：限制 `/eat`、`/shit`、`/kb` 等命令只能由管理员触发。
- 建议：如果你要启用知识库管理功能，就应当把它视为必填配置。
- 留空行为：如果不填，这些知识库管理命令将对所有人都不可用。

### 天气提醒配置

`WEATHER_LOCATION_NAME`
- 含义：天气地点显示名。
- 作用：用于提醒文案里的地点名称。
- 示例：
```env
WEATHER_LOCATION_NAME=Sydney
```

`WEATHER_TIMEZONE`
- 含义：天气地点的 IANA 时区名。
- 作用：控制天气时间解释和定时任务显示。
- 示例：
```env
WEATHER_TIMEZONE=Australia/Sydney
```

`WEATHER_LATITUDE`
`WEATHER_LONGITUDE`
- 含义：天气查询经纬度。
- 作用：Open-Meteo 天气 API 按经纬度查询天气。
- 获取方式：从地图服务或地理编码工具获取。
- 示例：
```env
WEATHER_LATITUDE=-33.8688
WEATHER_LONGITUDE=151.2093
```

`WEATHER_DAILY_CHECK_HOUR`
`WEATHER_DAILY_CHECK_MINUTE`
- 含义：每天执行天气检查的时间。
- 作用：控制主动天气提醒任务何时运行。
- 示例：
```env
WEATHER_DAILY_CHECK_HOUR=9
WEATHER_DAILY_CHECK_MINUTE=0
```

### 知识库相关配置

`KNOWLEDGE_REGISTRY_PATH`
- 含义：知识库文档注册表文件路径。
- 作用：记录哪些文档已经导入到知识库。
- 默认值：
```env
KNOWLEDGE_REGISTRY_PATH=.knowledge/registry.json
```

`KNOWLEDGE_INDEX_PATH`
- 含义：知识库切片和 embedding 索引文件路径。
- 作用：让 bot 启动后无需每次重建知识库索引。
- 默认值：
```env
KNOWLEDGE_INDEX_PATH=.knowledge/index.json
```

`KNOWLEDGE_DOCX_ID`
`KNOWLEDGE_DOCX_IDS`
- 含义：可选的静态启动文档 ID。
- 作用：让 bot 启动时预载一批固定文档。
- 建议：如果你更喜欢运行时用 `/eat` 管理知识库，可以留空。

`KNOWLEDGE_CACHE_TTL_SECONDS`
- 含义：知识库切片缓存 TTL。
- 作用：减少重复读取本地索引文件。

`KNOWLEDGE_MIN_COMBINED_SCORE`
`KNOWLEDGE_MIN_SEMANTIC_SCORE`
`KNOWLEDGE_MIN_LEXICAL_SCORE`
- 含义：知识库检索阈值。
- 作用：控制弱相关片段是否应在回答前被过滤掉。

### 其他可选显示配置

`ASSISTANT_OWNER_NAME`
- 含义：bot 对外展示时使用的主人名字。
- 作用：适合把 bot 定位为某个人的私人助理时使用。
- 示例：
```env
ASSISTANT_OWNER_NAME=Your Name
```

## 本地运行

```bash
cd /path/to/feishu_assistant_bot
python3 -m venv .venv
. .venv/bin/activate
pip install -U pip
pip install -r requirements.txt
python main.py
```

如果启动正常，你应该会看到这些日志：

- bot 已启动
- 天气定时任务已启动
- todo 定时任务已启动
- 飞书 WebSocket 长连接成功

## 命令

当前稳定命令：

- `/eat <docx-or-wiki-link>`
- `/shit <docx-or-wiki-link>`
- `/kb`
- `/agenda`

其他稳定行为：

- 自然语言待办记录
- 天气提醒测试
- todo 提醒测试

## 知识库说明

知识库是本地持久化的，并且默认不会提交到 Git：

- `.knowledge/registry.json`
- `.knowledge/index.json`

这意味着：

- `/eat` 会在本地写入文档元数据和 embedding 索引
- `/shit` 会在本地删除对应元数据和 embedding
- 如果你把项目部署到另一台机器，知识库不会自动跟过去，除非你重新导入，或者把 `.knowledge` 一起迁移

## 部署建议

最简单的生产部署方式：

1. 部署到一台 Linux 服务器
2. 用 `systemd` 托管常驻进程
3. 把 `.knowledge/` 放在持久化磁盘上

一个典型流程：

```bash
scp main.py knowledge_base.py requirements.txt .env root@your-server:/root/feishu_assistant_bot/
ssh root@your-server
cd /root/feishu_assistant_bot
python3 -m venv .venv
. .venv/bin/activate
pip install -r requirements.txt
systemctl restart feishu-bot
```

## 安全注意事项

在你把自己的 fork 发布到 GitHub 前，务必确认：

- 不要提交 `.env`
- 不要提交 `.knowledge/`
- 不要在代码或文档里硬编码 open_id、secret、服务器 IP
- 发布前检查 smoke test 和调试脚本

## 当前已知限制

- 当前知识库是本地文件索引，不是正式向量数据库
- 说得更直白一点：现在知识库的 chunk 和 embedding 是存在本地 JSON 文件里，由 Python 自己加载和算相似度；不是接 Pinecone、Qdrant、pgvector、Milvus 这类专门的向量数据库
- 这个 bot 更偏向单人使用的私人助理场景
- 高复杂度的 OAuth 日历授权和自动拉会不包含在当前稳定版本里

## License

本项目使用 MIT License，见 `LICENSE`。
