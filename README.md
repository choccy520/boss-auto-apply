# boss-auto-apply

BOSS 直聘**本地自动求职助手**。

面向仓储 / 物流 / 家政 / 普工 / 质检等岗位方向（具体目标岗位由 `config.yaml` 的 `profile.target_titles` 决定），
自动完成这条链路：

> 搜岗位 → 按画像打分过滤 → 打招呼 → 监听 HR 未读消息 → AI 生成回复 → 按策略发在线简历 → 记录状态与日志

另外附带一套 **SaaS 工作台（MVP）**：把本机执行器接到网页上，用浏览器完成注册登录、简历画像、
投递任务与消息回复的管理。

> ⚠️ 本项目会自动在真实招聘网站上点击、发送消息。请自行确认目标平台的服务条款，
> 并把投递量控制在合理范围内（默认每日上限 60 份）。公开本代码不代表可以规模化使用。

---

## 目录结构

```
boss-auto-apply/
├── *.py                 48 个业务模块（平铺，模块间用裸名 import）
├── *.sh / *.bat / *.command   各平台启动脚本
├── tests/               测试与冒烟脚本
├── archive/legacy/      已失效或重复的脚本
├── scripts/             launchd 定时任务入口
├── docs/                设计文档与代码地图
├── saas_web/            SaaS 工作台前端（纯静态，无构建）
├── browser_agent/       Chrome 扩展（备用执行器）
├── data/  logs/         ⚠️ 运行期产物，全部不入库
├── config.yaml          ⚠️ 真实配置（个人画像），不入库
└── .env.local.sh        ⚠️ 本地私密环境变量（API Key），不入库
```

📌 完整说明见 [docs/PROJECT_MAP.md](docs/PROJECT_MAP.md)，模块职责见 [docs/CODE_MAP.md](docs/CODE_MAP.md)。

---

## 快速开始

### macOS

```bash
# 1. 依赖
python3 -m venv .venv && .venv/bin/pip install -r requirements.txt

# 2. 配置
cp config.yaml.example config.yaml          # 改搜索关键词、目标岗位、黑名单、招呼语
cp .env.local.example.sh .env.local.sh      # 填入 BOSS_AI_API_KEY
cp env.local.example.ps1 .env.local.ps1     # 填入个人画像（姓名/手机号/经历/年龄…）

# 3. 自检
.venv/bin/python main.py --doctor

# 4. 登录（弹出 Chrome，手机 APP 扫码）
.venv/bin/python main.py --login

# 5. 投递
./start_sunny_apply.sh
```

### Windows

```bat
pip install -r requirements.txt
copy config.yaml.example config.yaml
copy env.local.example.ps1 .env.local.ps1
python main.py --doctor
start.bat
```

---

## 换一台新电脑

代码在 git 里，但**光 clone 代码是不够的**——`config.yaml`、`.env.local.*`
和 `data/` 下的历史状态都被 `.gitignore` 排除（里面是个人画像与投递轨迹，不该进版本库）。

其中 `data/applied.json` 是**已投递岗位的去重集**，丢了会把已经投过的岗位全部重投一遍，
这正是触发 BOSS 限流封号的原因。所以换机要带的东西分三类：

| 类别 | 内容 | 怎么办 |
|---|---|---|
| **代码** | 全部 `.py` / `scripts/` / `tests/` | `git clone` 就有 |
| **历史状态** | `data/applied.json`、`chat_states.json`、`jobs_log.csv` 等 | 用 `export_state.sh` / `import_state.sh` 打包带走 |
| **登录态** | Chrome profile（4.4G） | **带不走，必须重新扫码**（见下） |

### 三步

```bash
# 1. 拿代码
git clone https://github.com/choccy520/boss-auto-apply.git
cd boss-auto-apply

# 2. 一键初始化（建 venv、装依赖、生成缺失的配置文件、跑自检）
./scripts/setup_new_machine.sh

# 3. 扫码登录（弹出 Chrome，手机 BOSS APP 扫码，等约 45 秒）
.venv/bin/python main.py --login
```

### 带走历史状态（推荐）

旧机上先打包：

```bash
./scripts/export_state.sh              # 交互式输入加密口令
# 产出 boss-state-<日期>.tar.gz.enc + .sha256
```

新机上恢复：

```bash
./scripts/import_state.sh boss-state-20261225-1200.tar.gz.enc
```

恢复的是 `config.yaml`、`.env.local.*` 和 `data/` 下的去重集与轨迹。
**已存在的配置文件默认不覆盖**（新机上填好的优先），加 `--force` 才覆盖。

> 归档用 `openssl enc -aes-256-cbc -pbkdf2` 加密，口令丢了就解不开。
> 归档文件本身**不要放进 git**——用 AirDrop / 移动硬盘 / 阿里云 OSS 传。

### 登录态为什么必须重新扫码

`data/chrome_profile_*_managed/` 是 Chrome 的用户数据目录，里面有 BOSS 的会话 Cookie
与设备指纹，加起来 4.4G，不适合进版本库。而且 BOSS 的登录态绑定了浏览器实例，
把 cookie 文件搬到另一台机器通常无效——`data/cookies.*.json` 只是兜底通道，
且默认关闭（`BOSS_COOKIE_FALLBACK=0`），源码里也注明「旧 cookies 回灌可能把刚扫码的新登录态污染回失效态」。

所以换机后**扫码一次**，Chrome 会重新生成 profile 目录，之后就正常了。

### 定时任务

```bash
./scripts/install_launchd.sh            # 安装并加载（每天 09:00 / 09:30）
./scripts/install_launchd.sh --status   # 只看状态
./scripts/install_launchd.sh --pause    # 暂停：plist 文件保留，只打 Disabled 标记
./scripts/install_launchd.sh --resume   # 恢复：去掉 Disabled 标记并重新加载
./scripts/install_launchd.sh --uninstall
```

`--pause` 与 `--uninstall` 的区别：暂停**保留** `~/Library/LaunchAgents/` 里的
plist 文件和其中的全部配置，只加一个 `Disabled=true` 标记让 launchd 不加载它
（重启后也不会自动跑）。适合「本机先停用、功能配置不丢」的场景；
`--uninstall` 才是真正删文件。

plist 模板在 `scripts/launchd/`，安装时会按当前项目路径自动替换，
换机器不用手改绝对路径。

### 扫码登录看护（`scripts/boss-login-helper.sh`）

`main.py --login` 用 DrissionPage attach 受控 Chrome，冷启动大 profile 时
有竞态，容易 `PageDisconnectedError`。这个脚本全程只用 CDP 的 HTTP 接口，
不 attach 浏览器对象，稳得多：

```bash
BOSS_ALLOW_LOGIN_HELPER=1 ./scripts/boss-login-helper.sh 6   # 轮询 6 小时
```

它会保证 Chrome 活着、登录页标签页存在（被关掉就自动重开），
一旦页面离开登录页就判定登录成功并输出 `LOGIN_OK <url>`。

**默认是拒绝执行的**，必须显式加 `BOSS_ALLOW_LOGIN_HELPER=1` 才跑，
避免误触发后反复弹出登录页。

### 常见坑

| 现象 | 原因与处理 |
|---|---|
| `pip install` 报语法错误 | Python 太老。代码兼容 3.9+，但建议 3.12 |
| doctor 报 chrome profile not found | 正常，还没扫码。跑 `main.py --login` |
| doctor 报 `BOSS login cookie invalid` | 登录态失效，重新扫码 |
| 登录页 Chrome 反复自己弹出来 | 登录态失效后每次触发都会新开登录页等扫码。用 `--status` 查是谁在触发；自愈看护脚本默认已暂停，需显式放行 |
| sunny 的流程 attach 到了 fengshen 的浏览器 | 已修：端口按 profile 固定分配（fengshen=9333 / sunny=9334），并校验端口归属 |
| `PageDisconnectedError` | 受控 Chrome 冷启动慢，attach 抢跑。改用 `scripts/boss-login-helper.sh`（只走 CDP，不 attach） |
| 飞书收不到通知 | `FEISHU_APP_ID` / `FEISHU_APP_SECRET` 未配（不在 `.env.local.*` 里，需单独设环境变量） |
| 定时任务装了但没跑 | `launchctl list | grep boss` 看是否 loaded；用 `--status` 检查 |
| 端口 9333 / 8787 / 8790 被占 | `lsof -ti:9333 \| xargs kill -9` |
| 中文输出乱码 | 见下方「已知限制」里的 bash 3.2 说明 |

---

## 日常入口

| 场景 | macOS | Windows |
|---|---|---|
| 每日自动投递 | `./start_sunny_apply.sh` | `start.bat` |
| 登录 + 投递（同一进程） | `./start_apply.py` | — |
| 本机执行器（给网页调用） | `./start_local_worker.command` | `start_local_worker.bat` |
| 打包成 macOS App | `./build_macos_worker_app.command` | — |
| 本地只读看板 | `.venv/bin/python dashboard.py` | `run_dashboard.bat` |
| 桌面监控窗 | `.venv/bin/python monitor_gui.py` | `run_monitor_gui.bat` |
| 环境自检 | `.venv/bin/python doctor.py --json` | `status.bat` |
| 实时看日志 | `tail -f data/run.log` | `watch_apply_log.bat` |
| 停止运行 | `pkill -f "main.py --run"` | `stop_apply.bat` |
| 导出投递记录 | `.venv/bin/python export_excel.py --all` | `sync_storage.bat` |

看板打开 `http://127.0.0.1:8765`，可以看当前状态、今日投递、HR 待办、最近 AI 调用和面试记录。

---

## 配置

### `config.yaml`（不入库）

| 段落 | 作用 |
|---|---|
| `search.keywords` | 搜索关键词（多关键词轮询） |
| `search.city` / `salary_range` / `experience` | 城市与筛选条件 |
| `search.priority_companies` | 优先公司，命中走定向招呼语 |
| `greetings` | 首次打招呼话术（原文发送，支持 `{company}` `{job_title}`） |
| `followup_greetings` | BOSS 预设招呼语之后的**第二条追发话术** |
| `limits.daily_max` / `interval_min` / `interval_max` / `max_pages` | 投递量与节奏 |
| `blacklist.*` | 跳过这些公司 / 职位 / HR 职称 |
| `profile.*` | 候选人画像（目标岗位、技能、年限），参与打分与搜岗 |
| `match.min_score` | 低于该分数不投 |

### `.env.local.sh` / `.env.local.ps1`（不入库）

个人画像与密钥。Python 代码通过 `candidate_profile._load_local_ps_env()` 解析 `.env.local.ps1`，
shell 脚本直接 `source .env.local.sh`。

| 变量 | 说明 |
|---|---|
| `BOSS_CANDIDATE_NAME` / `PHONE` / `EMAIL` / `CITY` | 基本信息 |
| `BOSS_CANDIDATE_EXPERIENCE` / `SKILLS` / `HIGHLIGHTS` / `TARGET_DIRECTION` | 经历与技能 |
| `BOSS_CANDIDATE_AGE` / `BIRTH_YEAR` / `HOMETOWN` | 年龄硬过滤与 HR 问答 |
| `BOSS_CANDIDATE_COMPANIES` | 任职过的公司（个人履历） |
| `BOSS_CANDIDATE_CURRENT_COMPANY` / `CURRENT_TITLE` / `EDUCATION` / `SCHOOL` / `MAJOR` / `GRAD_YEAR` | 简历其余字段 |
| `BOSS_AI_API_KEY` / `BASE_URL` / `MODEL` | AI 服务 |
| `FEISHU_HOME_CHANNEL` / `BOSS_FEISHU_CHAN` | 飞书通知频道 |
| `BOSS_PROFILE_NAME` / `BOSS_COOKIE_FALLBACK` / `BOSS_DAILY_TOTAL_MAX` | 运行时开关 |
| `BOSS_ALLOW_UPLOAD_RESUME` | 置 1 才允许上传附件 PDF 简历 |

> 代码里**不保存任何个人信息**——姓名、年龄、出生年、籍贯全部从上面这些变量读取。

---

## AI 聊天

默认入口会启用：

```bash
BOSS_AI_REPLY=1
BOSS_AI_PROVIDER=openai_compatible
BOSS_AI_MODEL=glm-4-flash
BOSS_RAG_ENABLE=1
```

真实 key 放在被 git 忽略的 `.env.local.sh` / `.env.local.ps1`：

```bash
export BOSS_AI_PROVIDER=openai_compatible
export BOSS_AI_BASE_URL=https://open.bigmodel.cn/api/paas/v4
export BOSS_AI_MODEL=glm-4-flash
export BOSS_AI_API_KEY=你的key
```

> AI 服务接的是**智谱 GLM**（`open.bigmodel.cn`，OpenAI 兼容协议），不是阿里云百炼。
> 早期变量名里的 "Qwen" 是历史遗留，现在改成 `BOSS_AI_*`；旧名 `BOSS_QWEN_*` 仍然生效，
> 但同时存在时以 `BOSS_AI_*` 为准。排查 key 问题别跑错平台。

AI 调用日志写入 `data/ai_calls.jsonl`，包含 provider、model、purpose、耗时和回复文本，**不记录 API key**。

AI 服务不可用时，聊天回复、岗位二次判断和意图分类会回落到本机 Codex CLI。可选配置：

```bash
export BOSS_CODEX_BIN=codex
export BOSS_CODEX_PROFILE=gpt
export BOSS_CODEX_MODEL=gpt-5.5
```

AI 回复发送前会经过本地校验：

- 过长回复会截断到适合 BOSS 聊天的长度。
- 禁止出现「我是AI / 作为AI」等暴露自动化的文本。
- 薪资、到岗、联系方式、简历类回复会去掉无意义反问。
- 命中风险文本（身份证、证件号、交换联系方式）时会使用本地兜底话术或转人工确认。

---

## 简历策略

- 默认只发送 BOSS 在线简历。
- 附件 PDF 上传默认关闭，只有显式设置 `BOSS_ALLOW_UPLOAD_RESUME=1` 才允许。
- HR 有新消息时，聊天监听会自动回复；如果该会话还没有记录简历已发送，会追加在线简历动作。
- 已记录 `confirmed_in_chat`、`sent_by_sweep`、`sent_by_chat_action` 的会话不会重复发简历。

---

## 自检

```bash
python main.py --doctor
python doctor.py --json
```

自检会检查 Python、DrissionPage、`config.yaml`、Chrome profile、debug port、AI provider 配置、关键状态文件。

---

## SQLite 数据层

当前不替换运行中的 JSON/CSV，只提供增量同步层：

```bash
python storage.py
```

输出数据库在 `data/boss_data.db`，已加入 `.gitignore`。后续可以基于它做更完整的统计、筛选、复盘和追踪。

---

## 常用命令

```bash
python main.py --login
python main.py --run --limit 5
python main.py --chat-watch --interval 180 --rounds 0
python main.py --resume-sweep-dry --limit 50
python main.py --report
```

---

## SaaS MVP 后端

第一阶段后端入口按 `docs/boss_saas_mvp_prd_architecture.md` 的「开发拆分」实现，覆盖注册登录、
简历上传/文本录入、画像草稿、投递任务、消息回复建议与后台查询。
当前实现使用 **FastAPI + SQLite + 原生静态前端**（PRD 原文设想的是 Next.js + PostgreSQL + Celery）。

```bash
pip install -r requirements.txt
python -m uvicorn saas_api:app --host 127.0.0.1 --port 8787 --reload
```

浏览器访问 <http://127.0.0.1:8787/app>。

公网 SaaS 页面的正式用户路径优先使用本机执行器：先让 `BOSS Local Worker Agent`
（macOS：双击 `.app`；Windows：双击 `.bat`）保持运行，页面点击「启动任务」会调用
`http://127.0.0.1:8790/run-task`，由本机 Python 自动化连接 BOSS 登录态并执行任务。

> ⚠️ **部署前必读**：`/api/admin/*` 目前**没有鉴权**，CORS 为 `*`，`encrypted_storage_state`
> 只是字段名、**没有加密实现**，多用户共用同一份 Chrome 登录态。
> 公网暴露前请务必自行补上鉴权、收紧 CORS、隔离登录态。见 [docs/CODE_MAP.md](docs/CODE_MAP.md) 的「雷区清单」。

---

## 安全边界

**不要提交**以下内容（`.gitignore` 已整体排除 `data/`）：

- `.env.local.sh` / `.env.local.ps1` —— API Key、手机号、姓名、年龄
- `config.yaml` —— 个人画像、期望薪资、黑名单
- `data/chrome_profile*` —— BOSS 登录态
- `data/cookies*.json`
- `data/jobs_log.csv`、`data/applied.json`、`data/chat_states.json` —— 投递轨迹
- `data/ai_calls.jsonl` —— 明文回复内容
- `data/boss_data.db*`、`data/ledger.db*` —— 数据库
- `Vera 投递公司汇总/` —— 投递记录 Excel
- `logs/`

提交前先看：

```bash
git status --short
git diff --stat
git ls-files
```

---

## 测试

模块之间是平铺导入，测试需要把项目根放进 `sys.path`：

```bash
PYTHONPATH=. .venv/bin/python tests/_smoke_test.py
PYTHONPATH=. .venv/bin/python tests/_test_saas_mvp_cases.py
```

---

## 已知限制

- 聊天页与投递页的 DOM 选择器**硬编码**，目标网站改版即失效（已跟随 2025-04 / 2026-04 / 2026-11 三次改版）。
- `run_lock.py` 未接入主流程，macOS 启动路径**没有单实例保护**。
- 会话去重的 key 在两种模式下取法不同（`boss_chat_id` 与 `name@company`），可能漏判或误判。
- 本机执行器（8790）与 SaaS 后端（8787）默认**只监听 127.0.0.1**，对外暴露需自行加鉴权。
- `docs/` 里的部分内容属于个人学习资料，与本项目代码无对应关系。

---

## 文档

| 文档 | 内容 |
|---|---|
| [docs/CODE_MAP.md](docs/CODE_MAP.md) | 48 个模块的职责、依赖、数据流、风险清单 |
| [docs/PROJECT_MAP.md](docs/PROJECT_MAP.md) | 目录职责、运行方式、敏感数据清单、排障速查 |
| [docs/boss_saas_mvp_prd_architecture.md](docs/boss_saas_mvp_prd_architecture.md) | SaaS MVP 的 PRD 与架构设想 |
| [docs/boss_saas_mvp_test_cases.md](docs/boss_saas_mvp_test_cases.md) | MVP 测试用例与执行报告 |

## License

MIT，见 [LICENSE](LICENSE)。
