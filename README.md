# PaperGrep

> **一个跑在你本机的「论文雷达」：盯住 alphaXiv 上你关心的赛道（机器人 / 自动驾驶），
> 自动抓取榜单 → 过滤噪声 → 翻译成中文 → 生成中文速读报告 → 存进本地库随时回看。**

PaperGrep 把「每天刷 alphaXiv Trending、点开一堆英文论文、逐个看摘要和 AI Overview、再手动记下来」
这套重复劳动，压缩成**一条命令**。所有的数据都落在你自己的 SQLite 文件里，所有的翻译调用都在你的
API Key 上跑，不上传、不托管、不联网留存。

当前聚焦两个垂类赛道：**自动驾驶（self-driving）** 与 **机器人（robot）**。

---

## 目录

- [为什么做它：它解决什么问题](#为什么做它它解决什么问题)
- [产品定位与核心价值](#产品定位与核心价值)
- [核心能力一览](#核心能力一览)
- [它适合谁](#它适合谁)
- [它是怎么工作的](#它是怎么工作的)
- [快速开始](#快速开始)
- [使用方法](#使用方法)
- [读懂运行报告](#读懂运行报告)
- [数据库浏览器](#数据库浏览器)
- [数据库 Schema](#数据库-schema)
- [数据库机制详解](#数据库机制详解)
- [LLM 路由与协议](#llm-路由与协议)
- [设计要点与取舍](#设计要点与取舍)
- [项目结构](#项目结构)
- [依赖](#依赖)
- [常见问题](#常见问题)
- [扩展多站点](#扩展多站点)

---

## 为什么做它：它解决什么问题

在机器人 / 自动驾驶这类「论文量大、迭代快、中英文信息不对称」的领域，研究者日常会遇到几个痛点：

| 痛点 | PaperGrep 的做法 |
|---|---|
| **信息过载**：每天上百篇新论文，逐篇看不现实 | 只盯 alphaXiv 的 **Hot / Trending 榜单**（社区点赞即「人肉筛选器」），再用**点赞阈值**二次过滤，只留下真正被社区认可的少数几篇 |
| **语言门槛**：全英文标题 + 摘要 + AI Overview，读起来慢 | 一键把标题、摘要、AI Overview、评论**批量翻译成中文**，AI Overview 更是重写成约 1500 字的**中文结构化速读** |
| **记不住、对不上**：看到过，但记不清哪天看的、和昨天比变了什么 | 每篇论文持久化进 SQLite，带 `first_seen / last_updated`；每次运行生成**增量报告**，明确告诉你哪些是新的、哪些评论更新了、点赞排行怎么变的 |
| **重复消耗**：每次都重新翻译、重新抓取 | 基于 **SHA1 内容哈希 + 翻译位标记**做增量判断，内容没变就零 LLM 调用，第二次跑秒出报告 |
| **想过一遍眼再入库**：担心自动写入脏数据 | 翻译完成后进入**交互审核**（y/N），人工过目清单后再统一 `COMMIT`，不满意直接整体 `ROLLBACK` |
| **以后想回看 / 筛选 / 标记** | 附带本地 **Web UI**（SuperDBViewr）与命令行浏览器（DBViewer），支持排序、搜索、收藏/踩/已读标记、类别过滤 |

---

## 产品定位与核心价值

**一句话定位**：PaperGrep 是一个*自托管的、可增量运行的垂类论文情报管道*，而不是一个「搜索工具」或「阅读器」。
它更像你自己的 `RSS + Notion + 翻译` 三位一体的自动化流水线，只不过数据源是 alphaXiv 的 Git 榜单，
数据是你的本地库。

**三条价值主线：**

1. **省时**——把「刷榜 + 读英文 + 记笔记」从几十分钟压缩到「跑一条命令 + 扫一份中文报告」。
2. **可控**——数据 100% 在本地（SQLite 单文件），翻译走你自己的 DashScope Key；审核后才落库，
   随时回滚；还能一键备份（`BackupDB.py`）。
3. **可累积**——它不是一个「阅后即焚」的脚本：每跑一次，本地库就厚一层，历史论文、评论、
   排位变化、你的收藏/踩/已读标记全部沉淀下来，越用越值钱。

**和其它方案的区别：**

- 相比 **arXiv 订阅 / 邮件提醒**：PaperGrep 按「社区热度」而非「发布时间」筛选，且对外文做了中文消化。
- 相比 **网页版 AI 论文助手**：PaperGrep 的数据归你所有，可离线检索，可接你自己的模型，可批量、可定时。
- 相比 **通用论文爬虫**：PaperGrep 内建增量检测、翻译去重、审核入库与报告生成，是「管道」而不是「抓一把就走」。

---

## 核心能力一览

### 数据采集
- **Playwright 存档采集**（`FetchWebArchive.py`）：针对 alphaXiv 这类**虚拟滚动 SPA**，滚动累积 DOM 卡片、
  按 `paper_id` 去重后回填导出为 Safari `.webarchive`（binary plist），避免「离屏卡片被销毁」只抓到十几篇。
- **多目标筛选页**：默认覆盖 4 个目标 —— 自动驾驶汽车、机器人控制、机器人感知、机器人学（含 AI/ML 自定义类别
  与 CS 子类两套参数口径）。
- **JSON-LD 优先解析**：直接读 `<script type="application/ld+json">` 里的 `ItemList → ListItem → Article` 结构化元数据，
  比 CSS 选择器稳得多；再用 `extract_dom_papers` 兜底，两路结果合并去重（`extract_all_papers`）。
- **详情页增强**（可关）：用无头浏览器（Playwright）并发（默认 2 路）渲染每篇详情页，补全
  - **AI Overview / TL;DR** 智能摘要；
  - **完整摘要**（列表页 "View More" 会被截断，详情页取 meta description / og:description / JSON-LD 中最长者）；
  - **评论列表**（优先 `api.alphaxiv.org` 结构化接口，失败回退 DOM）。
  - 说明：alphaXiv 详情页现置于 **Cloudflare 机器人挑战**之后，普通 `requests` 会收到 403 挑战页，
    必须先经真实浏览器渲染放行，故详情页抓取依赖 `playwright`；`--no-details` 可整体跳过。

### 过滤与增量
- **类别标记**：`--category self-driving|robot`，类别**可累加**（同一论文多轮入库可属多类）。
- **点赞阈值过滤**：`--min-likes`，默认按类别区分（self-driving 5 / robot 10），低于阈值不处理。
- **时间窗过滤**：`--after` / `--before`。
- **SHA1 内容哈希变更检测**：`title_hash / abstract_hash / ai_overview_hash`，仅当哈希变化才算内容更新。
- **`translated_fields` JSON 位标记**：记录每篇论文哪些字段已翻译，杜绝重复调用 LLM。
- **评论去重**：优先 `external_id`、其次 `content_hash`；内容变了清空旧译文等待重译。
- **历史补全**：每次运行会扫描全库，把过往遗漏的未译字段/评论一并补译，保证最终一致。

### 翻译与概述（LLM）
- **批量翻译**：把标题 / 摘要 / 待译评论 / Overview 打包成**一次 HTTP 请求**，按索引返回 N 条译文；
  超 50 条或超 15 万字符自动分块。
- **双协议**：`--protocol json`（默认，顶层 JSON）或 `--protocol xml`（`<item_N>…</item_N>` 分隔，
  对引号/反斜杠/控制字符免疫，是 JSON 解析频繁失败时的稳健兜底）。
- **AI Overview 不逐字翻译，而是结构化重写**：要求模型产出约 **1500 字中文概述**，按
  【研究问题与动机】【相关工作与痛点】【核心方法与技术细节】【关键创新点】【主要实验设置】
  【实验结果与分析】【局限性与未来方向】【结论与应用价值】分节，规避公式/伪代码翻译失真。
- **多级容错解析**：JSON 5 级降级解析（strict → strict=False → 转义消毒 → 再宽松 → 正则单键救援），
  单块失败不影响其它块。

### 审核、入库与报告
- **翻译完成后再审核**：所有写操作先暂存在内存，交互清单展示（含点赞/浏览/评论数 ↑↓ 变化、类别、翻译补全状态），
  `y` 一次性 `COMMIT`，其它键整体 `ROLLBACK`。`--yes` 可跳过以获得全自动模式。
- **中文 Markdown 报告**：每次运行输出一份人类可读报告（新增论文、更新论文、翻译补充、新评论、点赞 Top 20、总结）。
- **机器可读 JSON 快照**：同步输出 JSON，供程序回溯与二次处理。
- **运行历史落库**：每次运行写入 `runs` 表，保留前后点赞 Top 50 快照，可对齐「排位变化」。

### 浏览与标记
- **SuperDBViewr.py**：本地 Web UI（SPA），分页列表、多字段排序、搜索、类别过滤、收藏/踩/已读/已分享标记、
  评论浏览、运行记录（含 Top20 排位变化）、Schema 查看。
- **DBViewer.py**：纯命令行交互式浏览器（TUI），零依赖、适合 SSH / 无图形环境。
- **BackupDB.py**：一键把 `db/papergrep.db` 备份到 `db_backup/papergrep@<时间戳>.db`。

---

## 它适合谁

- **机器人 / 自动驾驶方向的研究者、工程师**：想用最低成本跟住社区最新热点。
- **做技术调研 / 选题的人**：需要一个可检索、可标注、可回溯的本地论文库。
- **想给自己搭「论文情报流水线」的人**：PaperGrep 的采集/翻译/报告模块都可拆分复用。
- **注重数据主权与隐私的人**：所有数据本地化，模型可换成任意 OpenAI 兼容端点。

---

## 它是怎么工作的

```
┌──────────────────────────────────────────────────────────────────────────┐
│ 1. 采集（FetchWebArchive.py · Playwright）                                  │
│    打开 alphaXiv 筛选页 → 逐屏滚动累积卡片 → 回填导出 .webarchive          │
│    目标：自动驾驶汽车 / 机器人控制 / 机器人感知 / 机器人学                  │
└───────────────────────────────┬──────────────────────────────────────────┘
                                ▼
┌──────────────────────────────────────────────────────────────────────────┐
│ 2. 解析（PaperGrep.py）                                                     │
│    webarchive → HTML → JSON-LD 元数据 + DOM 兜底 → 去重                    │
└───────────────────────────────┬──────────────────────────────────────────┘
                                ▼
┌──────────────────────────────────────────────────────────────────────────┐
│ 3. 过滤                                                                    │
│    时间窗（--after/--before） → 点赞阈值（--min-likes，按类别默认）         │
└───────────────────────────────┬──────────────────────────────────────────┘
                                ▼
┌──────────────────────────────────────────────────────────────────────────┐
│ 4. 同步与翻译（暂存，不落库）                                               │
│    并发抓详情页 → SHA1 增量比对 → 收集待译任务 → 批量 LLM 翻译/概述          │
└───────────────────────────────┬──────────────────────────────────────────┘
                                ▼
┌──────────────────────────────────────────────────────────────────────────┐
│ 5. 人工审核（y/N）→ 统一 COMMIT / ROLLBACK                                  │
└───────────────────────────────┬──────────────────────────────────────────┘
                                ▼
┌──────────────────────────────────────────────────────────────────────────┐
│ 6. 产出                                                                    │
│    work/*.md 中文报告 + trash/*.json 快照 + runs 表运行记录                 │
│    Web UI / TUI 随时浏览、检索、标记                                        │
└──────────────────────────────────────────────────────────────────────────┘
```

主流程日志里会看到 `[1/6] … [6/6]` 的分步进度；`--refill` 模式则独立于 webarchive，仅对库内缺失
AI Overview 的论文做补抓与补译。

---

## 快速开始

### 1. 环境准备
```bash
# 推荐 Python 3.10+
conda activate base

# 主脚本依赖
pip install requests beautifulsoup4 urllib3 dashscope openai

# Playwright：既用于网页存档采集（FetchWebArchive.py），
# 也用于主脚本抓取详情页（AI Overview / 完整摘要 / 评论，需过 Cloudflare 挑战）
pip install playwright && python3 -m playwright install chromium
```

### 2. 配置 API Key
```bash
# DashScope（阿里云百炼）——翻译与中文概述所需；未配置则跳过全部 LLM 功能
export DASHSCOPE_API_KEY="sk-..."
```

### 3. 一键跑通（推荐）
```bash
# 清理缓存 → 抓取 4 个筛选页 → 按类别分析入库（分析阶段有交互审核）
python3 auto_fetch_paper_analysis.py

# 全自动、无交互（CI / 定时任务用）
python3 auto_fetch_paper_analysis.py --yes
```

### 4. 看结果
```bash
# 打开本次 Markdown 报告
ls work/                  # papergrep_report_YYYYMMDD_HHMMSS.md
# 浏览器 / Markdown 预览器打开更佳

# 用本地 Web UI 浏览、排序、标记
python3 SuperDBViewr.py   # 自动打开 http://127.0.0.1:8888
```

---

## 使用方法

PaperGrep 提供**两种使用层次**：一键全流程，或分步精细控制。

### 方式 A：一键流水线（`auto_fetch_paper_analysis.py`）

按顺序自动完成：**清空缓存目录 → 抓取 webarchive → 分门别类分析入库**。
类别映射是**硬编码**的，杜绝 self-driving 与 robot 错配：

| `--category` | 目录 | 对应网站筛选器 |
|---|---|---|
| `self-driving` | `cache-self-driving/` | 人工智能与机器学习 > 自动驾驶汽车 |
| `robot` | `cache-robot/` | 机器人控制 / 机器人感知 / 机器人学 |

```bash
python3 auto_fetch_paper_analysis.py                 # 清理 + 抓取 + 两次分析（分析阶段交互审核）
python3 auto_fetch_paper_analysis.py --yes           # 跳过交互审核，全自动
python3 auto_fetch_paper_analysis.py --model deepseek-v4.1-flash-1017
python3 auto_fetch_paper_analysis.py --papers 60     # 传给抓取器的翻取篇数
python3 auto_fetch_paper_analysis.py --skip-fetch    # 跳过抓取，直接用现有 webarchive 分析
```

### 方式 B：分步执行（抓取与解析解耦）

```bash
# ---- 第 1 步：抓取网页存档（可选，若已有 .webarchive 可跳过）----
python3 FetchWebArchive.py                   # 抓全部 4 个目标（每页约 55 篇）
python3 FetchWebArchive.py --papers 60       # 指定翻取篇数
python3 FetchWebArchive.py --only control    # 只抓某个目标（可逗号分隔多个）
python3 FetchWebArchive.py --headful         # 显示浏览器窗口（调试用）

# ---- 第 2 步：解析 · 翻译 · 审核 · 入库 · 报告 ----
python3 PaperGrep.py --dir cache-self-driving --category self-driving
python3 PaperGrep.py --dir cache-robot        --category robot --model deepseek-v4.1-flash-1017

# 其它常见组合
python3 PaperGrep.py --dir cache-robot --category robot --no-details   # 跳过详情页，快很多
python3 PaperGrep.py --dir cache-robot --category robot --yes          # 跳过交互审核
python3 PaperGrep.py --dir cache-robot --category robot --after "2026-08-12"
python3 PaperGrep.py --dir cache-robot --category robot --min-likes 20 # 只看高赞
python3 PaperGrep.py --dir cache-robot --category robot --protocol xml # JSON 解析频错时改用 XML
python3 PaperGrep.py ./cache/alphaXiv.webarchive                        # 显式指定单个文件（需配合 --category）
```

### 方式 C：补全模式（`--refill`）

**不处理 webarchive**，只扫描库内缺失 AI Overview（英文缺失则抓详情页补齐，中文缺失则调 LLM 生成）：

```bash
python3 PaperGrep.py --refill
python3 PaperGrep.py --refill --model qwen-plus
```

> 适用于：先离线入库了大批论文，之后想统一补齐 AI Overview，而不重跑采集流程。

### PaperGrep.py 命令行参数

```
positional:  files...             显式指定一个或多个 .webarchive 文件（可选）

--category   self-driving | robot 本次运行给论文打上的类别（普通模式必填，可跨轮累加）
--refill                          补全模式：只补库内缺失的 AI Overview，不处理 webarchive
--after      "YYYY-MM-DD[ HH:MM]" 只保留发布时间 ≥ 该时刻的论文
--before     "YYYY-MM-DD[ HH:MM]" 只保留发布时间 ≤ 该时刻的论文（仅日期时补齐到当天 23:59:59）
--min-likes  N                    点赞阈值；不填则按类别默认（self-driving=5，robot=10）
--model      qwen3.8-max | qwen-plus | deepseek-v4.1-flash-1017 | ...
                                  翻译模型（默认 qwen3.8-max，可用 $PAPERGREP_MODEL 覆盖）
--protocol   json | xml           LLM 输出协议（默认 json，可用 $PAPERGREP_PROTOCOL 覆盖）
--llm-verbose                     打印 LLM DEBUG 日志（prompt 长度、原始响应、分块解析细节）
--dir        /path/to/dir         扫描目录下所有 *.webarchive
--no-details                      跳过详情页抓取（不拿 AI Overview / 评论 / 完整摘要）
--db         /path/to/papergrep.db 自定义 SQLite 路径（默认 db/papergrep.db）
--yes                             跳过交互审核，自动批准全部写入
```

> `--dir` 与 `--category` 有一致性校验：目录名含 `self-driving` / `robot` 时，必须与 `--category` 匹配；
> 通用 `cache/` 目录跳过校验。

### 环境变量

| 变量 | 作用 | 默认 |
|---|---|---|
| `DASHSCOPE_API_KEY` | DashScope / OpenAI 兼容接口的 API Key（未设置则跳过翻译） | — |
| `PAPERGREP_MODEL` | 默认翻译模型，被 `--model` 覆盖 | `qwen3.8-max` |
| `PAPERGREP_PROTOCOL` | 默认输出协议，被 `--protocol` 覆盖 | `json` |
| `PAPERGREP_LLM_VERBOSE` | 设为 `1/true/yes/on` 打开 LLM DEBUG 日志 | 关闭 |

---

## 读懂运行报告

每次运行产出两份文件：

- **`work/papergrep_report_YYYYMMDD_HHMMSS.md`** —— 全中文 Markdown 报告，章节如下：

  | 章节 | 内容 |
  |---|---|
  | **📌 运行概览** | 模型、时间过滤、新增/更新/评论数、翻译补充统计 |
  | **1. 🆕 新增论文** | 每篇独立小节：中/英标题、点赞/浏览、作者、arxiv 链接、**中英双语完整摘要**、**AI Overview 中文结构化概述（约 1500 字，不截断）** |
  | **2. 🔄 更新论文** | 表格展示各字段 Before → After |
  | **2B. 🌐 翻译补充** | 本次新补充/重译的标题、摘要、概述、评论 |
  | **3. 💬 新评论 & 更新评论** | 按论文分组，原文 + 中文翻译 |
  | **4. 🏆 点赞数排行 Top 20** | 排位变动以 🆕⬆️⬇️➖ 标识（对比上次运行快照） |
  | **📊 本次运行总结** | 一句话落到本次的产出 |

- **`trash/papergrep_report_YYYYMMDD_HHMMSS.json`** —— 机器可读快照，含 `args / new_papers_full /
  updated / translation_updates / new_comments / ranking_top20 / summary`（`work/` 只放给人看的 Markdown，
  JSON 归 `trash/`，避免污染人类浏览目录）。

---

## 数据库浏览器

两个查看器共用同一个 `db/papergrep.db`，都独立于主流程，可随时打开。

### SuperDBViewr.py（Web UI，推荐）

单文件自带 HTML（`http.server`），启动后自动开浏览器。

```bash
python3 SuperDBViewr.py                       # 默认 127.0.0.1:8888，自动开浏览器
python3 SuperDBViewr.py --port 9000 --no-browser
python3 SuperDBViewr.py --db /path/to.db --host 0.0.0.0
```

能力：
- 论文分页列表；排序：点赞 / 最新入库 / 最近更新 / 浏览 / 评论数 / 发布时间升/降；
- 关键词搜索；按类别 / 收藏 / 踩 / 已分享 / 未读 / 排除已踩等条件过滤；
- 用户标记（`is_read / is_favorite / is_disliked / is_shared`，收藏与踩互斥）；打开详情自动置「已读」；
- 类别编辑；AI Overview 中文概述的查看 / 编辑 / 清除（清除后会触发下一次重译）；
- 评论浏览、运行记录浏览（含 Top20 排位变化）、Schema 查看。

### DBViewer.py（命令行 TUI）

```bash
python3 DBViewer.py                     # 默认连 db/papergrep.db
python3 DBViewer.py --db /path/to.db
```

主菜单：浏览论文（分页）、搜索论文、浏览评论、浏览运行记录、显示 Schema。适合 SSH / 无图形环境。

### BackupDB.py（备份）

```bash
python3 BackupDB.py     # → db_backup/papergrep@YYYYMMDD.HHMMSS.db
```

---

## 数据库 Schema

连接配置（`get_db`）：`journal_mode=WAL` + `foreign_keys=ON` + `busy_timeout=30s` + `synchronous=NORMAL`，
`row_factory = sqlite3.Row`。

### papers

| 列 | 类型 | 说明 |
|---|---|---|
| paper_id | TEXT PK | arXiv ID（如 `2608.09867`，含版本号 v1/v2…） |
| url | TEXT NOT NULL | 论文页 URL |
| title_en / title_zh | TEXT | 英文 / 中文标题 |
| abstract_en / abstract_zh | TEXT | 完整摘要（View More 展开后） |
| ai_overview_en | TEXT | 源站 AI Overview 原文 |
| ai_overview_zh | TEXT | AI Overview 的中文处理结果（当前为约 1500 字结构化概述） |
| ai_overview_summary_zh | TEXT | 历史兼容字段 |
| authors_json | JSON | `["Alice", "Bob", ...]` |
| published_date / modified_date | TEXT | ISO 8601 |
| likes / views / comment_count | INTEGER | 点赞 / 浏览 / 评论数 |
| title_hash / abstract_hash / ai_overview_hash | TEXT | SHA1，变更检测 |
| translated_fields | JSON | 已翻译字段位标记，如 `{"title_zh":true,…}` |
| first_seen / last_updated | TEXT | 首次入库 / 最近更新时刻 |
| is_read / is_favorite / is_disliked / is_shared | INTEGER 0/1 | 用户标记（由 Web UI 写入，主脚本只读不写） |
| categories_json | JSON | 论文类别（如 `["self-driving"]`，可累加） |

### comments

| 列 | 说明 |
|---|---|
| id | INTEGER PK AUTOINCREMENT |
| paper_id | FK → `papers(paper_id)`，`ON DELETE CASCADE` |
| external_id | 源站评论 ID（如有） |
| author_name | 作者 |
| content_en / content_zh | 原文 / 译文 |
| published_at | ISO 8601 |
| content_hash | SHA1；变化则清空 `content_zh` 触发重译 |
| is_updated | 新内容覆盖旧评论时置 1 |
| | `UNIQUE(paper_id, external_id)` + `INDEX idx_comments_paper(paper_id)` |

### runs

| 列 | 说明 |
|---|---|
| id | INTEGER PK AUTOINCREMENT |
| run_time | 运行时刻 |
| new_papers_json | 本次新增 paper_id 列表 |
| updated_papers_json | 每篇变更字段详情 |
| new_comments_json | 本次新评论 / 更新评论 |
| ranking_before_json / ranking_after_json | 运行前后 Top 50 点赞排行快照 |
| summary | 一句话摘要（如 `New papers: 11; Updated papers: 0; ...`） |

> **迁移机制**：`init_db` 在 `CREATE TABLE IF NOT EXISTS` 之后对历史库逐列 `ALTER TABLE ... ADD COLUMN`，
> 吞掉「列已存在」错误；SuperDBViewr 有独立 `_migrate_db` 做同样的事。老库直接升级、不丢数据。

---

## 数据库机制详解

这是 PaperGrep 的核心设计。DB 层由 `init_db / get_db / sync_papers / _sync_comments_for` 驱动，
所有状态落在 SQLite，进程重启不丢任何东西。

### 1. 三表关系

```
┌──────────────┐ 1        N ┌──────────────┐
│   papers     │────────────│   comments   │
│ (paper_id PK)│            │ (id PK, FK)  │
└──────┬───────┘            └──────────────┘
       │  sync 前后各拍一次 Top50(likes DESC, first_seen ASC) 快照
       ▼
┌──────────────┐
│    runs      │  每次 main() 结束写一行
└──────────────┘
```

- `papers` 是唯一事实表，`paper_id` 作主键，跨运行幂等；
- `comments` 通过外键挂论文，`ON DELETE CASCADE`；
- `runs` 是不可变历史日志，报告文件是它的「打印版」。

### 2. 同步流程（`sync_papers`）

```
[1/6] 收集 webarchive 源
[2/6] 解析 JSON-LD + DOM，提取元数据、统计新论文
[3/6] 时间过滤（--after / --before）
[3.5/6] 点赞过滤（--min-likes，按类别默认）
[4/6] sync_papers：对比元数据 → 并发抓详情页 → 暂存 INSERT/UPDATE（含评论）
[5/6] 收集翻译任务 → 批量调 LLM → 暂存译文
[6/6] 交互审核 → 统一 COMMIT / ROLLBACK → 生成报告 + 写 runs
```

> **关键设计**：INSERT/UPDATE 语句先在内存中**收集**，翻译阶段只持有读事务，翻译完成、用户确认后
> 才在一个**短写事务**里统一执行。这样长时间翻译不会占着写锁，SuperDBViewr 等外部进程可同时读写。

### 3. 哈希增量检测

每篇论文入库时对三个英文字段各算一次 SHA1（`content_hash` = `sha1(str(s))`，`None` 返回 `None`）：

- **新论文**：直接 `INSERT`，`translated_fields='{}'`，写入三个哈希，`first_seen = last_updated = now`。
- **已存在论文**按字段逐个判断：

| 字段 | 更新条件 | 副作用 |
|---|---|---|
| likes / views / comment_count | 数值变化即刷新 | 仅记入 `changes` |
| title_en | 哈希不同且新值非空 | `translated.pop('title_zh')` → 需重译 |
| abstract_en | 哈希不同**或**旧空新非空 | `translated.pop('abstract_zh')` |
| ai_overview_en | 哈希不同**或**旧空新非空 | 同时 `pop` 两个 overview 标记 |
| categories | 出现新类别 | 并入 `categories_json` |

只有哈希变化的字段才覆盖英文原文并清空对应译文标记；哈希未变的字段保留旧值与旧译文，
因此抓取结果的换行/空白抖动不会触发无谓重译。

### 4. `translated_fields` 位标记

语义是「该字段已有可信中文译文」。判断是否需要翻译：

```
need_translate(field) = (英文非空) AND (translated_fields[field] 不为 true)
```

- 翻译成功 → 置 `true`，连同 `*_zh` 一起 `UPDATE`；
- 英文哈希变化 → `pop` 该标记，下次重新进翻译队列；
- 全字段已标记且哈希未变 → 该论文本次**零 LLM 调用**。

### 5. 评论去重与重译（`_sync_comments_for`）

1. 计算 `content_hash = SHA1(content_en)`；
2. 查重：有 `external_id` 用 `(paper_id, external_id)`（UNIQUE），否则用 `(paper_id, content_hash)`；
3. **新评论** → `INSERT`，标记待译；
4. **内容变化**（哈希不同且新内容更长）→ `UPDATE` 覆盖，**`content_zh=NULL`**（等重译），`is_updated=1`；
5. 有变动 → `UPDATE papers SET last_updated=now`。

评论翻译在 [5/6] 统一补：扫全表 `content_zh` 为空者，确保最终一致。

### 6. 历史补全（backfill）

收集翻译任务时取三部分并集：本次新增 ∪ 本次更新 ∪ 全库缺译论文（限 500 篇，按 `first_seen DESC`）。
因此：上次 LLM 超时丢的字段这次自动补上；历史评论缺译也会被扫到。上限 500 是为防单次任务过大，
超出部分后续分批补完。

### 7. 点赞排行快照

`sync_papers` 前后各执行一次 `SELECT ... ORDER BY likes DESC, first_seen ASC LIMIT 50`，
分别存 `ranking_before_json / ranking_after_json`。报告 Top 20 的排位变动 = `before_pos - after_pos`，
`before_pos IS NULL` 表示新进榜。

### 8. 用户标记与互斥

`is_read / is_favorite / is_disliked / is_shared` 由 SuperDBViewr 写入，主脚本只读不写；
收藏与踩互斥（置一时把对方清零）；打开详情自动 `is_read=1`。

### 9. 事务与并发

- 每进程一个 `sqlite3.connect`，WAL 允许读写并发；
- 元数据与翻译回写分别 `commit`，中途 LLM 失败不丢元数据；
- `runs` 行在报告生成阶段写入，与 `.md` / `.json` 绑定；
- 外部进程（Web UI）可与主脚本同时打开同一库。

---

## LLM 路由与协议

### 路由策略

| 模型名 | 调用方式 | API Key |
|---|---|---|
| 默认 `qwen3.8-max` 及所有 `qwen3.*-*` 系列 | OpenAI 兼容：`base_url=…/compatible-mode/v1`，`messages` 带 system+user | `DASHSCOPE_API_KEY` |
| DashScope 原生白名单（`qwen-plus` / `qwen-max` / `qwen-turbo` / `qwen-long` 等老一代） | DashScope 原生 SDK `Generation.call(model, prompt, max_tokens=32000, temperature=0.7)` | `DASHSCOPE_API_KEY` |
| `deepseek*` 及任意其它模型名 | OpenAI 兼容，同上 | `DASHSCOPE_API_KEY` |

失败按 `max_retries=2` 重试，退避 `10 * attempt` 秒。原生 SDK 会把 system + user 合并为单个 prompt。

### 批量请求格式

单次请求是「批量 + 索引 + per-item mode」。key 前缀决定处理方式：

| key 前缀 | mode | 期望输出 |
|---|---|---|
| `TITLE::paper_id` | translate | 中文完整翻译 |
| `ABSTRACT::paper_id` | translate | 中文完整翻译 |
| `COMMENT::comment_id` | translate | 中文完整翻译 |
| `OVERVIEW*::paper_id` | summary | 约 1500 字中文结构化概述 |

JSON 协议要求顶层对象形如 `{"0": value0, "1": value1, ...}`；XML 协议要求 `<item_0>…</item_0>` 包裹。
条目超 50 或字符超 150k 自动分块，单块失败不影响其它块。

### 容错解析

- **JSON 5 级降级**：strict → strict=False → 转义消毒（保留合法转义，非法序列改写）→ 再宽松 →
  正则按 `"N":` 锚点逐键切片救援（含去引号、子键扫描）。
- **XML**：正则配对 `<item_N>…</item_N>`，对引号/反斜杠完全免疫，仅在标签写错时回退 JSON。

---

## 设计要点与取舍

1. **为什么用 Playwright + webarchive，而不是直接调 alphaXiv API？**
   alphaXiv 首页列表是虚拟滚动 SPA，且分类过滤参数口径复杂（AI/ML 走 `custom-categories` slug，
   CS 走 `subcategories` label）。用 Playwright 模拟真实浏览、累积 DOM 后导出存档，最贴近用户实际看到的榜单，
   且生成 `.webarchive` 便于离线复现与归档。

2. **为什么用 JSON-LD 而不是 CSS 选择器？**
   列表页直接把结构化元数据写进 `<script type="application/ld+json">`，`likes / views / date / authors` 字段齐全，
   解析一次全部到手，远比一堆易碎的 class selector 稳。

3. **"View More" 完整摘要 / AI Overview 怎么办？**
   alphaXiv 详情页现在位于 **Cloudflare 机器人挑战**之后，`requests` 会被 403 拦截，因此改用无头
   Playwright 渲染详情页，再取 meta description / og:description / JSON-LD description 中最长者作为完整摘要，
   并解析服务端直出的 **AI Overview** 区块。多个页面并发过挑战时 renderer 偶发崩溃，代码对每篇独立重建
   context 重试，并对首轮失败项降并发串行兜底。

4. **为什么翻译要 batch + 索引？**
   20 篇 × 3 字段 = 60 次 API 调用又慢又贵；一次请求带索引返回全部译文，成本与延迟降一个数量级。

5. **怎么避免重复翻译？**
   三道防线：英文哈希（没变则中文不失效）+ `translated_fields` 位标记 + 评论 `content_hash`。
   同数据第二次跑 → 零 LLM 调用，秒出报告。

6. **为什么 AI Overview 改成 1500 字结构化概述而非翻译？**
   里面常含公式、伪代码、数值结果，逐字翻译失真。改成按固定八节重写成中文，既保留信息又便于速读。

7. **为什么提供 XML 协议？**
   中文译文里引号、反斜杠、控制字符多时 JSON 解析失败率上升，XML 标签模式对其免疫，作为兜底。

8. **为什么 JSON 报告放 `trash/`？**
   `work/` 只放给人看的 Markdown 报告，`trash/` 放机器可读快照，互不污染。

9. **为什么要先暂存、审核后再统一写库？**
   翻译可能耗时数分钟且可能部分失败；把写操作延后到用户确认后一次性提交，既能人审、又能整体回滚，
   还避免了长时间占用写锁。

---

## 项目结构

```
PaperGrep/
├── PaperGrep.py                  # 主脚本：解析 / 过滤 / 翻译 / 审核 / 入库 / 报告
├── FetchWebArchive.py            # Playwright 抓取 alphaXiv 筛选页 → .webarchive
├── auto_fetch_paper_analysis.py  # 一键流水线：清理 → 抓取 → 分类分析
├── BackupDB.py                   # 备份 db/papergrep.db 到 db_backup/
├── DBViewer.py                   # 命令行交互式 DB 浏览器（TUI）
├── SuperDBViewr.py               # 本地 Web UI DB 浏览器（SPA）
├── cache/                        # 默认扫描目录（可放手动导出的 .webarchive）
├── cache-self-driving/           # 抓取产物：自动驾驶汽车
├── cache-robot/                  # 抓取产物：机器人控制 / 感知 / 机器人学
├── db/                           # SQLite（首次运行自动创建，WAL 模式）
│   └── papergrep.db
├── db_backup/                    # BackupDB.py 的备份输出
├── work/                         # Markdown 报告输出
│   └── papergrep_report_YYYYMMDD_HHMMSS.md
└── trash/                        # JSON 报告 / 中间产物
    └── papergrep_report_YYYYMMDD_HHMMSS.json
```

产物目录（`db/` `work/` `trash/` `cache/`）均在首次运行时自动创建。

---

## 依赖

| 用途 | 依赖 |
|---|---|
| 主流程 | `requests` `beautifulsoup4` `urllib3` `dashscope` `openai` |
| 详情页抓取 / 网页存档 | `playwright`（`python3 -m playwright install chromium`）；`--no-details` 时不依赖 |
| 查看器 / 备份 | 仅标准库 |

---

## 常见问题

**Q：没有 `DASHSCOPE_API_KEY` 能跑吗？**
能。会跳过全部 LLM 功能（不翻译、不生成中文概述），仅抓取英文元数据并入库。

**Q：第二次跑同一批数据会重复花钱吗？**
不会。哈希没变 + 字段已标记 → 不产生任何待译任务，秒出报告。

**Q：只想快速看看有哪些新论文，不想等翻译？**
用 `--no-details` 跳过详情页抓取，速度大幅提升（但拿不到 AI Overview 和评论）。

**Q：翻译结果里的 JSON 一直解析失败？**
改用 `--protocol xml`，并加 `--llm-verbose` 查看原始响应与分块解析过程。

**Q：想看某篇论文的类别/点赞阈值规则？**
`--min-likes` 不显式指定时按类别默认：`self-driving=5`、`robot=10`；类别通过 `--category` 累加，
在 Web UI 中可查看/编辑。

**Q：数据能迁移/备份吗？**
整个 `db/papergrep.db` 单文件即全部数据；用 `BackupDB.py` 一键备份，或直接复制文件。

**Q：端口 8888 被占用？**
SuperDBViewr 会从指定端口起自动尝试后续端口；也可 `--port 9000` 手动指定。

---

## 扩展多站点

入口与数据流已按多站点设计。目前主数据源是 alphaXiv，后续加新站点（如 Hugging Face Papers、
arXiv Sanity、Reddit r/MachineLearning 等）只需：

1. 新增一个 `extract_XXX_papers(...)`，输出统一结构：
   ```python
   {"paper_id": str, "url": str, "title_en": str, "abstract_en": str,
    "authors": [str, ...], "published_date": str, "modified_date": str,
    "likes": int, "views": int, "comment_count": int, "source": "xxx"}
   ```
2. 在 `collect_papers_from_source` / `main()` 的数据源汇集处加一个分支；
3. DB、翻译、报告、增量检测全部复用。
