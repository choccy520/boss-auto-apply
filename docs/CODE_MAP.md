# 代码地图 · boss-auto-apply

> 生成日期：2026-12-24　代码规模：48 个模块 / 16,192 行 Python

这份文档回答三个问题：**这个项目由哪些零件组成、它们怎么拼在一起、哪些零件是雷**。

---

## 0. 一眼看懂

- **48 个 Python 模块平铺在项目根目录**，模块之间用裸名互相 `import`（例如 `import main`），
  所以**文件位置不能随便动** —— 移动任何一个模块都要同步改 40+ 处 import 和所有启动脚本。
- 项目有**三种进程形态**，共用同一批模块：
  1. **CLI 批处理**：`main.py --run`，跑一次投递/聊天流程
  2. **本机 worker**：`local_worker.py`（HTTP 8790），给 SaaS 页面调用
  3. **SaaS 后端**：`saas_api.py`（HTTP 8787），对外提供工作台 API
- 所有模块共同依赖一个**本地 Chrome 登录态**（`data/chrome_profile_*`），这是整条链路的根。

---

## 1. 运行入口

| 入口 | 命令 | 用途 | 当前状态 |
|---|---|---|---|
| **定时投递（实际在跑）** | `start_sunny_apply.sh` → `main.py --run` | 每天 09:01 自动投递，sunny profile | ✅ **唯一还在产出日志的链路** |
| **定时投递 A** | launchd `com.vera.boss-daily-apply`（9:00）→ `scripts/daily_apply.sh` | 目标 60 份，多轮补投 | ⚠️ 日志停在 2026-11-18 |
| **定时投递 B** | launchd `com.vera.boss-auto-apply`（9:30）→ `scripts/run_daily.sh` | doctor 自检 + 投递 50 单 | ⚠️ 日志停在 2026-11-25 |
| **手动登录+投递** | `start_apply.py` / `start_apply.sh` → `main.py --login` + `--run` | 同一进程内登录并投递 | 可用 |
| **本机执行器** | `start_local_worker.command` → `local_worker.py` | 监听 127.0.0.1:8790 | 可用 |
| **SaaS 后端** | `uvicorn saas_api:app --host 127.0.0.1 --port 8787` | 工作台 API + 静态前端 | 可用 |
| **本地看板** | `dashboard.py` | 只读看板 127.0.0.1:8765 | 可用 |
| **桌面监控窗** | `monitor_gui.py` | Tkinter GUI | 可用 |
| **环境自检** | `main.py --doctor` / `doctor.py --json` | 体检 Python/配置/Chrome/AI | 可用 |
| **状态查询** | `status.py` | 当前阶段与今日投递数 | 可用 |

> 端口占用关系：**8790**（worker）、**8765**（看板）、**9333/9334**（Chrome 调试端口）三者需独占。

---

## 2. 模块总表

### A. 编排与投递主链路

| 文件 | 行数 | 职责 | 关键入口 | 依赖 | 备注 |
|---|---|---|---|---|---|
| `main.py` | 941 | CLI 入口与阶段编排 | `main()`、`cmd_run()`、`cmd_monitor()` | apply, auth, chat_processor, doctor, file_ops, followup_engine, interview_mgr, logger, notify_feishu, search | 全局 monkey-patch `print`；`apply_log_{today}.jsonl` 是**无写入方的死路径**，飞书报告明细永远为空 |
| `apply.py` | 1188 | 单岗位投递 + 招呼语发送 | `JobApplier.apply()`、`_send_greeting()` | ai_reply, anti_detect, candidate_profile, chat_actions, jd_matcher | 点真实浏览器；三份「输入→发送」实现中的一份 |
| `search.py` | 335 | 搜索页抓取 + 过滤 | `JobSearcher.search()` | anti_detect | 依赖 BOSS 私有数字字符映射表 |
| `jd_matcher.py` | 374 | JD-简历规则打分与硬过滤 | `score_job()`、`should_apply()` | candidate_profile | 防海投的闸门；年龄从本地画像读取 |

### B. 聊天与回复

| 文件 | 行数 | 职责 | 关键入口 | 依赖 | 备注 |
|---|---|---|---|---|---|
| `chat_processor.py` | 1249 | 聊天编排：读消息→决策→回复→执行动作 | `ChatProcessor.run()`、`_execute_actions()` | anti_detect, chat_actions, chat_monitor, conversation_state, followup_engine, interview_mgr, manual_review, notify_feishu, reply_engine, reply_guard | 唯一的「发消息+发简历+换联系方式」调用方；内部有两份近乎相同的滚动循环 |
| `chat_monitor.py` | 933 | 聊天页 DOM 读取层 | `scan_chats()`、`read_messages()`、`send_message()` | anti_detect, candidate_profile | **DOM 选择器硬编码**，已随 BOSS 三次改版（2025-04 / 2026-04 / 2026-11） |
| `chat_actions.py` | 707 | 聊天页高级动作 | `send_online_resume()`、`upload_resume()`、`exchange_phone()` | anti_detect | 附件 PDF 上传默认关闭，需 `BOSS_ALLOW_UPLOAD_RESUME=1` |
| `conversation_state.py` | 245 | 会话状态机（幂等/阶段） | `update_state()`、`list_stuck()` | file_ops | 与 `chat_monitor.chat_state.json` 仅一字之差，极易误操作 |
| `followup_engine.py` | 164 | 超时轻推与漏接告警 | `sweep()` | conversation_state | 只产出动作，**实际发送在 chat_processor 内联**，职责被拆两半 |
| `manual_review.py` | 185 | 人工接管风险分级 | `assess_manual_review()` | — | **安全阀**：拦身份证/联系方式/AI 自曝 |
| `reply_guard.py` | 95 | 回复发送前内容消毒 | `sanitize_reply()` | candidate_profile | **安全阀**：与 manual_review 有两套联系方式正则 |
| `interview_mgr.py` | 131 | 面试邀约记录 | `extract_interview_info()` | — | 面试时间识别与 manual_review 重复 |

### C. AI 与画像

| 文件 | 行数 | 职责 | 关键入口 | 依赖 | 备注 |
|---|---|---|---|---|---|
| `ai_reply.py` | 825 | LLM 调用层（Qwen / OpenAI兼容 / 本地 Codex CLI） | `ai_generate()`、`build_prompt()`、`ai_classify()` | candidate_profile, local_rag | 两个 HTTP 客户端大段重复；调用日志明文写入 `data/ai_calls.jsonl` |
| `reply_engine.py` | 647 | 规则意图分类 + 模板回复 | `classify_and_reply()` | ai_reply, candidate_profile | 模块级 `RESUME` 快照，环境变量变更不生效 |
| `candidate_profile.py` | 97 | 候选人画像读取 | `load_resume()`、`resume_brief()` | — | **个人信息的唯一入口**，读 `.env.local.ps1` |
| `local_rag.py` | 135 | 轻量本地检索 | `retrieve_context()` | candidate_profile | 默认 `BOSS_RAG_LOAD_DOCS=0`，静态块是旧画像，**基本不生效** |
| `anti_detect.py` | 50 | 随机延迟/滚动 | `random_delay()`、`random_scroll()` | — | `random_mouse_move` 无调用方 |

### D. 数据与日志

| 文件 | 行数 | 职责 | 关键入口 | 依赖 | 备注 |
|---|---|---|---|---|---|
| `logger.py` | 145 | 投递流水落盘 | `ApplyLogger.log()` | export_excel, file_ops | 每次成功投递自动触发 Excel 导出 |
| `file_ops.py` | 70 | 原子写文件 | `safe_write_text()`、`safe_write_json()` | — | Windows 友好 |
| `run_lock.py` | 96 | 单实例运行锁 | `acquire()`、`release()` | — | ⚠️ **未接入 main.py**，macOS 启动路径不加锁 |
| `storage.py` | 473 | SQLite 表结构 + CSV/JSON 同步 | `connect()`、`sync_all()` | — | 主库 `data/boss_data.db` |
| `ledger.py` | 513 | 个人记账 CLI | `main()` | — | 与求职主线**无关**的独立工具，2026-11-16 起功能暂停 |
| `export_excel.py` | 162 | 投递记录导出 Excel | `--all` | openpyxl | 导出到 `Vera 投递公司汇总/` |
| `interviews.json` 等 | — | 见 `data/` 说明 | — | — | 见 PROJECT_MAP 的敏感数据清单 |

### E. SaaS 平台层

| 文件 | 行数 | 职责 | 关键入口 | 依赖 | 备注 |
|---|---|---|---|---|---|
| `saas_api.py` | 2340 | SaaS 主后端，**45 个路由** | `GET /api/health`、`/app` | ai_reply, auth, jd_matcher, logger, main, reply_engine, reply_guard, saas_worker, storage | 单文件扁平装饰器，**无 APIRouter、无 OpenAPI 分组**；`/api/admin/*` **5 个端点无鉴权**；CORS `*` |
| `saas_worker.py` | 58 | 服务端岗位扫描适配 | `scan_jobs()` | auth, saas_api, search | 与 saas_api 循环依赖（运行时懒加载） |
| `saas_web/` | — | 纯静态前端（原生 JS，无构建） | `index.html`、`app.js` | HTTP 调 `/api/*` 与 8790 | 硬编码演示账号 `admin/admin`；11 个元素 ID 在 HTML 中不存在 |

### F. 本机执行器

| 文件 | 行数 | 职责 | 关键入口 | 依赖 | 备注 |
|---|---|---|---|---|---|
| `local_worker.py` | 428 | 本机执行器 HTTP 服务 | `POST /run-task`、`/health` | auth, logger, main | 监听 127.0.0.1:8790；**所有端点无鉴权** |
| `auth.py` | 411 | BOSS 扫码登录 + Chrome profile/Cookie 持久化 | `BossAuth` | — | 会拉起/复用 Chrome，占用 9333-9335 |
| `browser_agent/` | — | Chrome 扩展（备用执行器） | `background.js`、`content.js` | HTTP 回调 SaaS | 降级方案；host_permissions 为 `https://*/*` |

### G. 运维与自检

| 文件 | 行数 | 职责 | 关键入口 | 依赖 | 备注 |
|---|---|---|---|---|---|
| `doctor.py` | 202 | 环境自检 CLI | `doctor.py --json` | auth, notify_feishu, run_lock | 检查 Python/配置/Chrome/AI |
| `status.py` | 63 | 打印当前状态 | `main()` | — | 跨平台 |
| `monitor_gui.py` | 444 | Tkinter 桌面监控 | `main()` | psutil, run_lock | 依赖 psutil |
| `dashboard.py` | 1047 | 本地只读看板 | `main()` | manual_review, psutil, run_lock | 依赖 psutil |
| `notify_feishu.py` | 141 | 飞书 OpenAPI 通知 | `notify()` | candidate_profile | 频道 ID 从本地环境变量读取 |
| `check_gui_status.py` | 171 | 聊天页 DOM 探针 | — | anti_detect, auth | 一次性排查脚本 |
| `scan_all_chats.py` | 78 | 扫描所有会话 | `main()` | auth, candidate_profile | 排障用 |

### H. 测试与归档

| 文件 | 行数 | 说明 |
|---|---|---|
| `tests/_test_saas_mvp_cases.py` | 365 | MVP 用例自动化（14 条 P0/P1 断言） |
| `tests/_smoke_test.py` | 240 | 11 个模块的导入与关键函数冒烟 |
| `tests/_smoke_saas_api.py` | 219 | SaaS API 全链路冒烟（临时库） |
| `tests/_probe_dom.py` | 51 | DOM 探针 |
| `tests/_docker_smoke.py` | 33 | 容器健康检查 |
| `tests/_test_ai.py` | 9 | AI provider 连通性 |
| `tests/_smoke.py` | 3 | 空壳占位 |
| `archive/legacy/` | — | 已失效/重复脚本（见下） |

**运行方式**（模块是平铺导入，必须把项目根放进 `sys.path`）：

```bash
PYTHONPATH=. .venv/bin/python tests/_smoke_test.py
PYTHONPATH=. .venv/bin/python tests/_test_saas_mvp_cases.py
```

### I. 已归档的失效脚本（`archive/legacy/`）

| 文件 | 为什么归档 |
|---|---|
| `manage_boss_loop.py` | 依赖不存在的 `/root/.hermes/team/boss_control`（Linux 路径），ImportError |
| `test_ai_provider.bat` | 指向不存在的 `test_ai_provider.py` |
| `test_qwen_ai.bat` | 与上一个**字节级相同** |
| `cloudflared.tgz` | 同目录已有解压好的 `cloudflared-bin` |

---

## 3. 依赖关系（谁 import 谁）

```
main.py ──→ apply, auth, search, chat_processor, doctor, logger,
            followup_engine, interview_mgr, notify_feishu, file_ops, candidate_profile

chat_processor.py ──→ chat_monitor, chat_actions, conversation_state,
                      reply_engine, reply_guard, manual_review,
                      followup_engine, interview_mgr, notify_feishu, anti_detect

reply_engine.py ──→ ai_reply ──→ candidate_profile, local_rag
ai_reply.py ──→ candidate_profile
apply.py ──→ jd_matcher ──→ candidate_profile
         ──→ chat_actions, ai_reply, anti_detect, candidate_profile

saas_api.py ──→ storage, logger, auth, saas_worker, main,
                 jd_matcher, reply_engine, reply_guard, ai_reply
saas_worker.py ──→ auth, search, saas_api(反向懒加载，循环依赖)
local_worker.py ──→ main, logger, auth
dashboard.py ──→ manual_review, run_lock, psutil
logger.py ──→ export_excel, file_ops
```

---

## 4. 数据流

```
Chrome 登录态 (data/chrome_profile_*/)
      │
      ▼
   auth.BossAuth ──► data/cookies.chrome_profile_*.json
      │
      ▼
 search.JobSearcher ──► 岗位列表
      │  （黑名单/方向/薪资过滤）
      ▼
 jd_matcher.should_apply ──► 分数 < min_score 直接跳过
      │
      ▼
 apply.JobApplier.apply ──► 点「立即沟通」→ 发招呼语
      │                              │
      │                              ▼
      │                   data/jobs_log.csv（投递流水事实来源）
      │                   data/applied.json（去重）
      │                   data/jd_cache.json（JD 快照）
      ▼
 chat_processor.ChatProcessor.run
      ├─ chat_monitor.scan_chats / read_messages
      ├─ reply_engine.classify_and_reply（规则 → AI 兜底）
      ├─ reply_guard.sanitize_reply（消毒）
      ├─ manual_review.assess_manual_review（风险分级）
      ├─ conversation_state.update_state → data/chat_states.json
      └─ chat_actions.*（发简历/换联系方式）
      ▼
 notify_feishu.notify → data/scheduler_logs/*.log
```

---

## 5. 雷区清单（按严重度）

### 🔴 高

| 问题 | 位置 | 影响 |
|---|---|---|
| `/api/admin/*` 五个端点**无鉴权** | `saas_api.py` | 公网暴露时可拉全部用户邮箱、任务、日志 |
| CORS `allow_origins=["*"]` + `allow_credentials=True` | `saas_api.py:40` | 配合无鉴权 admin 接口可跨站拖数据 |
| Docker 以 `--host 0.0.0.0:8787` 启动且 Basic Auth 默认不启用 | `Dockerfile` / `docker-compose.yml` | 公网预览即裸奔 |
| 多租户隔离未实现：所有用户共用同一份 Chrome profile 与 Cookie | `saas_api.get_boss_account_auth()` | 串号 |
| `run_lock` 未接入 `main.py`，macOS 启动路径不加锁 | `run_lock.py` / `main.py` | 多实例互踢 Chrome、丢投递记录 |
| `conversation_state._load()` 失败时静默返回 `{}` | `conversation_state.py:78` | 一次读失败即**清空整个状态机** |
| `main.py:286` 读 `applier.__dict__["_last_greeting_status"]` | `main.py` | 招呼语连续失败告警**永远不会触发** |

### 🟠 中

| 问题 | 位置 | 影响 |
|---|---|---|
| 会话去重 key 空间混用（`boss_chat_id` vs `name@company`） | `chat_processor.py:733` | 去重漏判/误判 |
| `jobs_log.csv` / `chat_state.json` 无锁追加写 | logger / chat_monitor | 并发丢记录 |
| `storage_state` 字段名为 `encrypted_` 但**没有任何加密实现** | `storage.py` | 登录态明文入库 |
| `auth_sessions.token` 明文存 bearer token | `storage.py` | 库文件泄露即全量劫持 |
| 简历上传 `await file.read()` 无大小上限 | `saas_api.py` | 内存放大 |
| `/app/login-screenshots` 无鉴权静态挂载 | `saas_api.py` | 扫码二维码截图可被下载 |
| 本机 worker 全部端点裸奔 + CORS `*` | `local_worker.py` | 任意本地网页可 POST `/run-task` |
| 浏览器扩展 `host_permissions: https://*/*` | `browser_agent/manifest.json` | 权限过宽 |

### 🟡 低 / 维护性

- DOM 选择器散落 4 个模块，跟随 BOSS 改版漂移
- 三份「输入→发送」实现（`apply._send_greeting` / `apply._send_chat_followup` / `chat_monitor.send_message`）
- 两套联系方式正则（`reply_guard.MANUAL_CONTACT_PATTERNS` vs `manual_review._has_contact_exchange`）
- `ai_reply` 两个 HTTP 客户端大段重复
- `reply_engine.RESUME` / `ai_reply.RESUME_BRIEF` 模块级快照，环境变量变更不生效
- `docs/boss_saas_mvp_*.md` 写「60 分以下不投」，代码实际是 55（`config.yaml match.min_score=30` 可再下调）

---

## 6. 已知缺失（PRD 与实现的差距）

`docs/boss_saas_mvp_prd_architecture.md` 定义的 11 个端点**未实现**：

```
POST /api/auth/logout
GET|PUT|DELETE /api/profiles/{id}
GET /api/boss-accounts/{id} · POST .../clear-session · .../pause · .../resume
GET /api/delivery-tasks/{id}
GET /api/jobs/{id} · POST /api/jobs/batch-confirm-apply
GET /api/messages/threads/{id}
POST /api/reply-suggestions/{id}/confirm-send|reject|edit-and-send
GET /api/admin/ai-calls
```

另有：
- PRD 的 `agent_states` / `agent_memories` 两张表**未建**，只有 `progress_json` 一个 JSON 字段凑合
- `managed`（托管）模式在 `create_delivery_task` 的 `allowed_modes` 里被拒绝，**托管模式实际无法创建**
- 服务端**没有主动轮询 HR 消息的通道**，只能手工 POST 消息进 `/api/messages/threads`
- PRD 设计的是「自带浏览器 Worker 的 SaaS 后端」，实际实现是「服务端只存状态 + 客户端执行」的**反向设计**
