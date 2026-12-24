# 项目结构说明 · boss-auto-apply

> 生成日期：2026-12-24　配合 [CODE_MAP.md](CODE_MAP.md) 一起看：
> 那份讲「代码怎么跑」，这份讲「目录里放什么、哪些东西不能碰」。

---

## 1. 目录职责

```
boss-auto-apply/
├── *.py                 48 个业务模块（平铺，见 CODE_MAP.md）
├── *.sh / *.bat / *.command   各平台启动脚本
├── tests/               测试与冒烟脚本（7 个）
├── archive/legacy/      已失效或重复的脚本（不再维护，可删）
├── scripts/             运维与定时任务脚本
│   ├── run_daily.sh         launchd 09:30 入口
│   ├── daily_apply.sh       launchd 09:00 入口（补投到目标份数）
│   ├── setup_after_move.sh  目录搬迁后修复 launchd
│   ├── setup_new_machine.sh 新机一键初始化
│   ├── install_launchd.sh   安装/卸载定时任务（plist 模板化，路径自适应）
│   ├── export_state.sh      导出不可再生状态（加密归档）
│   ├── import_state.sh      恢复不可再生状态
│   └── launchd/             plist 模板（__PROJECT_DIR__ 占位符）
├── docs/                设计文档、测试用例、面试资料
├── saas_web/            SaaS 工作台前端（纯静态，无构建）
├── browser_agent/       Chrome 扩展（备用执行器）
├── bin/                 第三方二进制（cloudflared）
├── data/                ⚠️ 全部是运行期产物，4.5G，已被 .gitignore 整体排除
├── logs/                运行日志，已被 .gitignore 排除
├── config.yaml          ⚠️ 真实配置（个人画像/黑名单/薪资），已被 .gitignore 排除
├── config.yaml.example  配置模板，可提交
├── .env.local.sh        ⚠️ macOS 本地私密环境变量（API Key 等），已被 .gitignore 排除
├── .env.local.ps1       ⚠️ Windows 本地私密环境变量（同时含个人画像），已被 .gitignore 排除
├── .env.local.example.sh 模板，可提交
└── env.local.example.ps1 模板，可提交（注意没有开头的点）
```

**一句话规则：`data/` `logs/` `config.yaml` `.env.local.*` 里的东西永远不要提交。**

> ⚠️ 模板文件名不对称：`.env.local.example.sh`（**有**点）与
> `env.local.example.ps1`（**没有**点）。复制时别写成 `cp .env.local.example.ps1 …`，
> 那会报文件不存在。

---

## 2. `data/` 里到底有什么（4.5G 都在这）

| 路径 | 内容 | 敏感度 |
|---|---|---|
| `data/chrome_profile_fengshen_managed/` | **2.5G** Chrome 登录态（fengshen profile） | 🔴 相当于账号本身 |
| `data/chrome_profile_sunny_managed/` | **1.8G** Chrome 登录态（sunny profile） | 🔴 |
| `data/chrome_profile_*_retry_93xx/` | 199M + 26M，2026-10-26 的失败重试残留 | 🟡 已无引用，可删 |
| `data/cookies.chrome_profile_*.json` | BOSS Cookie 明文 | 🔴 |
| `data/jobs_log.csv` | 投递流水（时间/公司/职位/薪资/URL/状态） | 🟠 个人求职轨迹 |
| `data/applied.json` | 已投递 URL 去重集 | 🟠 |
| `data/chat_states.json` `chat_state.json` | 会话状态机 | 🟠 含 HR 对话 |
| `data/ai_calls.jsonl` | AI 调用日志，**明文存回复内容** | 🟠 |
| `data/boss_data.db` | SaaS 主库（17 张表，含用户邮箱、简历、对话） | 🔴 |
| `data/ledger.db` + `data/backups/` | 个人记账库与备份 | 🔴 私人财务 |
| `data/dom_dumps/` `data/uploads/` `data/login_screenshots/` | DOM 快照、上传的简历原件、扫码截图 | 🔴 |
| `data/run.log` | 全量运行日志（29M） | 🟡 |
| `data/jd_cache.json` `interviews.json` `apply_status.json` | JD 快照、面试记录、当前阶段 | 🟡 |

> `data/` 里**没有源码**，全部是运行期产物，所以 `.gitignore` 直接整体排除 `data/`。

---

## 3. 四种运行方式

### 3.1 macOS 定时投递（当前生产链路）

```bash
./start_sunny_apply.sh
```

行为：清理 9333 残留端口 → `main.py --run` → 日志落到 `logs/sunny_run_YYYYmmdd_HHMM.log`。
每日总量上限 `BOSS_DAILY_TOTAL_MAX=60`（远离 BOSS 沟通限流线约 150）。

### 3.2 launchd 定时任务

| Label | 时间 | 入口 | 日志 |
|---|---|---|---|
| `com.vera.boss-daily-apply` | 09:00 | `scripts/daily_apply.sh` | `data/scheduler_logs/daily_YYYY-MM-DD.log` |
| `com.vera.boss-auto-apply` | 09:30 | `scripts/run_daily.sh` | `logs/daily_YYYYMMDD.log` |

> ⚠️ **实况**：这两个任务的日志分别停在 2026-11-18 与 2026-11-25，
> 真正每天在跑的是 `start_sunny_apply.sh`（09:01 / 09:47 两段日志）。
> 排查「今天为什么没投递」时，先看 `logs/sunny_run_*.log`，再看这两个。

### 3.3 SaaS 工作台

```bash
# 后端
.venv/bin/uvicorn saas_api:app --host 127.0.0.1 --port 8787
# 本机执行器（另开一个终端）
./start_local_worker.command
```

浏览器打开 <http://127.0.0.1:8787/app>。
页面「启动任务」会优先调本机 worker `127.0.0.1:8790/run-task`，失败则降级到浏览器扩展。

### 3.4 Docker（次要/遗留路径）

```bash
docker compose up -d
```

只封装了 **SaaS API**，不封装浏览器自动化侧；容器内 `config.yaml` 被 `.dockerignore` 排除，
`saas_worker` 会回落到 `config.yaml.example`（测试岗关键词，与生产画像不一致）。
真实生产跑在宿主机 `.venv` + launchd 上。

---

## 4. 本地私密环境变量

| 文件 | 用途 | 平台 |
|---|---|---|
| `.env.local.sh` | shell 脚本与 launchd 任务加载 | macOS |
| `.env.local.ps1` | Python 代码通过 `candidate_profile._load_local_ps_env()` 解析 | 双平台 |

新机器初始化：

```bash
cp .env.local.example.sh .env.local.sh   # 填入 BOSS_AI_API_KEY
```

`.env.local.ps1` 里的画像变量（`BOSS_CANDIDATE_*`）会被 `candidate_profile` 读取：

| 变量 | 用途 |
|---|---|
| `BOSS_CANDIDATE_NAME` / `PHONE` / `EMAIL` / `CITY` | 基本信息 |
| `BOSS_CANDIDATE_EXPERIENCE` / `SKILLS` / `HIGHLIGHTS` / `TARGET_DIRECTION` | 经历与技能 |
| `BOSS_CANDIDATE_AGE` / `BIRTH_YEAR` / `HOMETOWN` | 年龄硬过滤与 HR 问答（2026-12-24 从代码外置） |
| `BOSS_CANDIDATE_COMPANIES` | 任职过的公司（个人履历，2026-12-24 从代码外置） |
| `BOSS_CANDIDATE_CURRENT_COMPANY` / `CURRENT_TITLE` / `EDUCATION` / `SCHOOL` / `MAJOR` / `GRAD_YEAR` | 简历其余字段 |
| `BOSS_AI_API_KEY` / `BASE_URL` / `MODEL` | AI 服务 |
| `FEISHU_HOME_CHANNEL` / `BOSS_FEISHU_CHAN` | 飞书通知频道（2026-12-24 从代码外置） |

**个人信息（姓名/年龄/出生年/籍贯）已全部从代码里外置到上面这些变量**，代码里不再有硬编码。

---

## 5. 已知失效 / 重复的脚本

| 脚本 | 状态 | 说明 |
|---|---|---|
| `archive/legacy/manage_boss_loop.py` | ❌ 失效 | 依赖不存在的 `/root/.hermes/team/boss_control` |
| `archive/legacy/test_ai_provider.bat` | ❌ 失效 | 指向不存在的 `test_ai_provider.py` |
| `archive/legacy/test_qwen_ai.bat` | ❌ 失效 | 与上一个字节级相同 |
| `scripts/progress_reporter.sh` | ❌ 失效 | 用 `cmd.exe`（Windows 专有），且目标日志 `logs/monitor_2h_*.log` 一个都不存在 |
| `start_local_worker.bat` / `BOSS Local Worker Agent.bat` / `start_local_worker.command` | ⚠️ 三份重复 | 只差平台与前台/后台 |
| `start_apply.sh` / `start_apply.py` | ⚠️ 重复 | `start_apply.py` 更好（同一进程内登录） |
| `build_macos_worker_app.command` / `register_worker_protocol_macos.command` | ⚠️ 冲突 | 两个 `.app` 都声明 `boss-worker://` scheme，LaunchServices 只会命中其一 |
| `start.bat` / `stop_apply.bat` / `status.bat` / `watch_apply_log.bat` / `sync_storage.bat` / `run_dashboard.bat` / `run_monitor_gui.bat` | 🔵 Windows 专有 | 本机 macOS 不可用 |
| `docs/java-agent-*.md`（3 篇）、`docs/ai-interview-learning-roadmap.md` | 📄 个人资料 | 与本项目代码无对应关系（讲的是另一套 Java/RAG 体系），属个人面试素材 |

---

## 6. 依赖

`requirements.txt` 共 13 项。2026-12-24 补上了两个原本缺失的：

| 包 | 谁需要 | 缺了会怎样 |
|---|---|---|
| `openpyxl` | `export_excel.py` | 导入即崩 |
| `psutil` | `dashboard.py`、`monitor_gui.py` | 进程列表功能失效 |

**Python 版本**：代码在 **3.9 上可跑**——25 个文件用 `from __future__ import annotations`
兜住 `X | None` 标注，其余 11 个文件不使用该语法。Dockerfile 用 **3.12**，
新机建议装 3.12；3.9 也能用，只是 `doctor` 会给一条 warn。

**依赖是完整的**：`.venv` 里曾多装 `requests`/`lxml`/`xlsxwriter`/`pillow`，
但全仓库 grep 确认这些包**没有任何 import**，属于历史残留，不影响新机安装。
`pypdf` 在代码里没有直接 import（`pdfplumber` 走 `pdfminer`），保留是为了不破坏解析链路。

```bash
.venv/bin/pip install -r requirements.txt
```

---

## 7. 常用运维操作

```bash
# 环境自检（配置/登录态/AI 是否就绪）
.venv/bin/python main.py --doctor
.venv/bin/python doctor.py --json

# 当前状态与今日投递数
.venv/bin/python status.py

# 实时看日志
tail -f data/run.log
tail -f logs/sunny_run_$(date +%Y%m%d)_0901.log

# 导出投递记录到 Excel
.venv/bin/python export_excel.py --all

# 同步 CSV/JSON → SQLite
.venv/bin/python storage.py

# 目录搬迁后修复 launchd
./scripts/setup_after_move.sh
```

---

## 8. 排障速查

| 现象 | 先看 |
|---|---|
| 今天没投递 | `logs/sunny_run_*.log` → 是否 `登录态无效 / Cookie expired` |
| 登录态失效 | `doctor.py --json` 的 chrome profile 段；重新 `main.py --login` 扫码 |
| 8790 端口被占 | `lsof -ti:8790`；本机 worker 起不来，页面会降级到浏览器扩展 |
| 飞书没收到通知 | `FEISHU_HOME_CHANNEL` / `BOSS_FEISHU_CHAN` 是否配置；`~/.hermes/.env` 里凭据是否存在 |
| 投递数量不涨 | `data/jobs_log.csv` 里 `status` 列；`config.yaml` 的 `limits.daily_max` |
| 招呼语发不出去 | `data/dom_dumps/greeting_fail_*.html` 里是 BOSS 页面快照 |
| 聊天页点不动 | BOSS 改版导致选择器失效，参见 CODE_MAP 的「DOM 选择器硬编码」 |
