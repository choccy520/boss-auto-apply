# BOSS SaaS MVP 测试用例与执行报告

## 1. 测试范围

需求来源：`docs/boss_saas_mvp_prd_architecture.md` 第 18 节“测试入口”。

本轮覆盖当前已实现的 SaaS API 与静态前端工作台：

- 用户注册登录
- 简历文本录入与文件上传
- 画像创建、编辑输入、确认
- BOSS 账号记录与扫码会话准备
- 投递任务创建、运行模式、启动、暂停、恢复、取消
- dry-run 岗位扫描与岗位快照
- 岗位匹配分与 60 分以下不投规则
- 确认投递模式投递记录
- HR 消息、回复建议、风险分级
- 中高风险待确认和风险事件
- 后台用户、任务、浏览器会话、风险事件、操作日志
- 前端静态资源托管与 JS 语法

暂未纳入自动化通过标准的真实外部能力：

- 真实 BOSS 扫码登录
- 真实浏览器搜索岗位
- 真实点击投递
- PDF / Word 正文解析
- Redis / Celery 长任务队列
- 5 分钟真实长任务进度心跳

## 2. 测试环境

- 环境：local
- 服务入口：`http://127.0.0.1:8787/app`
- 后端：FastAPI + SQLite
- 数据库：临时 SQLite 测试库，自动化脚本运行后清理
- 自动化脚本：`_test_saas_mvp_cases.py`

## 3. P0 测试用例

| ID | 优先级 | 标题 | 前置条件 | 步骤 | 预期结果 | 验证方式 |
|---|---|---|---|---|---|---|
| BSM-P0-001 | P0 | 用户注册登录 | 服务可启动 | 注册新邮箱，使用同邮箱登录，调用 `/api/auth/me` | 返回 token，当前用户邮箱一致 | 自动化 API |
| BSM-P0-002 | P0 | 文本简历录入 | 已登录 | 调用 `/api/resumes/text` | 返回简历 ID，状态为 `parsed` | 自动化 API |
| BSM-P0-003 | P0 | 简历文件上传 | 已登录 | 上传 txt 文件到 `/api/resumes/upload` | 返回文件地址，状态为 `parsed` | 自动化 API |
| BSM-P0-004 | P0 | 画像创建与确认 | 已有简历 | 创建画像，调用确认接口 | 画像先为草稿，确认后返回 `confirmed` | 自动化 API |
| BSM-P0-005 | P0 | BOSS 账号记录 | 已登录 | 创建 BOSS 账号 | 返回账号 ID 和 `active` 状态 | 自动化 API |
| BSM-P0-006 | P0 | 创建投递任务 | 已有账号和画像 | 创建确认投递模式任务 | 任务为 `draft`，关键词落库 | 自动化 API |
| BSM-P0-007 | P0 | 任务启动暂停恢复取消 | 已有任务 | 依次调用 start/pause/resume/cancel | 状态依次为 running/paused/running/cancelled | 自动化 API |
| BSM-P0-008 | P0 | dry-run 岗位扫描 | 已启动任务 | 调用 `/api/delivery-tasks/{id}/scan` | 返回 1 条岗位快照，进度 scanned +1 | 自动化 API + DB 状态 |
| BSM-P0-009 | P0 | 岗位匹配通过 | 已有 dry-run 岗位 | 调用 `/api/jobs/{id}/match` | 分数不低于 60，决策为 `apply` | 自动化 API |
| BSM-P0-010 | P0 | 60 分以下不投 | 构造低匹配岗位 | 调用评分接口后尝试确认投递 | 决策为 `skip`，确认投递返回 409 | 自动化 API + DB 构造 |
| BSM-P0-011 | P0 | 确认投递模式记录 | 已有匹配通过岗位 | 调用 `/api/jobs/{id}/confirm-apply` | 生成 `pending_user_confirm` 投递记录 | 自动化 API |
| BSM-P0-012 | P0 | HR 要电话不自动回复 | 已有会话和 HR 消息 | 生成回复建议 | 风险为 `medium`，策略为 `require_confirm`，状态 `pending_confirm` | 自动化 API |
| BSM-P0-013 | P0 | 后台基础监控 | 已产生业务数据 | 查询 users/tasks/browser-sessions/risk-events/logs | 返回对应数据，风险事件可见 | 自动化 API |
| BSM-P0-014 | P0 | 前端资源可访问 | 服务已启动 | 请求 `/app`、CSS、JS | HTTP 200，页面引用资源存在 | curl / 静态检查 |

## 4. P1 测试用例

| ID | 优先级 | 标题 | 前置条件 | 步骤 | 预期结果 | 验证方式 |
|---|---|---|---|---|---|---|
| BSM-P1-001 | P1 | 重复邮箱注册 | 已存在邮箱 | 用同邮箱再次注册 | 返回 409 | 自动化 API |
| BSM-P1-002 | P1 | 未登录访问受保护接口 | 无 token | 调用 `/api/profiles` | 返回 401 | 自动化 API |
| BSM-P1-003 | P1 | 无关键词创建任务 | 已有账号和画像 | keywords 为空创建任务 | 返回 400 | 自动化 API |
| BSM-P1-004 | P1 | 真实 Worker 只读扫描安全性 | 已有任务 | 设置 `BOSS_TEST_REAL_SCAN=1` 后 `dry_run=false` 调用 scan | 已登录时可返回岗位快照，未登录时安全失败；两种情况都不能产生投递记录 | 可选外站自动化 |
| BSM-P1-005 | P1 | 跨用户数据隔离 | 两个用户 | 用户 B 操作用户 A 的任务 | 返回 404 | 自动化 API |
| BSM-P1-006 | P1 | 高风险证件消息 | 已有会话 | HR 要身份证号后生成回复建议 | 风险为 `high`，待确认，生成风险事件 | 自动化 API |
| BSM-P1-007 | P1 | PDF 解析准确性 | 已登录 | 上传测试 PDF | 返回 `parsed`，详情 raw_text 包含 PDF 关键词 | 自动化 API |
| BSM-P1-008 | P1 | Word 解析准确性 | 已登录 | 上传测试 DOCX 并重解析 | 返回 `parsed`，详情 raw_text 包含 DOCX 关键词 | 自动化 API |
| BSM-P1-009 | P1 | 扫描件 PDF 识别 | 已登录 | 上传无文本 PDF | 返回 `ocr_required`，不误报 parsed | 自动化 API |
| BSM-P1-010 | P1 | 旧版 DOC 处理 | 已登录 | 上传 `.doc` 文件 | 返回可识别解析状态，不导致接口异常 | 自动化 API |
| BSM-P1-011 | P1 | 长任务心跳 | 已有任务 | 调用 `/api/delivery-tasks/{id}/heartbeat` | 写入 `last_heartbeat_at` 和进度字段，操作日志可追踪 | 自动化 API |
| BSM-P1-012 | P1 | 前端 JS 语法 | 前端文件存在 | `node --check saas_web/app.js` | 语法检查通过 | 命令行 |
| BSM-P1-013 | P1 | 画像默认过滤项 | 创建画像时不传外包/驻场/大小周/销售过滤字段 | 查询画像列表 | 四个过滤项默认均为 `0`，只有用户明确开启才过滤 | 自动化 API |

## 5. P2 测试建议

| ID | 优先级 | 标题 | 说明 |
|---|---|---|---|
| BSM-P2-001 | P2 | 真实扫码登录 | 已有登录会话准备接口，仍依赖真实 BOSS 页面和扫码态做人工/浏览器验证 |
| BSM-P2-002 | P2 | 真实投递 | 真实投递仍禁止自动化执行，需真实账号、岗位页面、风控状态和人工确认 |
| BSM-P2-003 | P2 | Redis/Celery 队列 | 当前已具备 API 心跳，分布式队列需要部署 Redis/Celery 后验证 |
| BSM-P2-004 | P2 | OCR 正式能力 | 当前能识别扫描件 PDF 并返回 `ocr_required`，正式 OCR 需要产品确认是否引入 Tesseract 或云 OCR |

## 6. 执行命令

```bash
cd <你的项目目录>/boss-auto-apply
python3 -m py_compile storage.py saas_api.py _smoke_saas_api.py _test_saas_mvp_cases.py
python3 _smoke_saas_api.py
python3 _test_saas_mvp_cases.py
node --check saas_web/app.js
curl -s -o /tmp/boss_saas_index.html -w '%{http_code} %{size_download}\n' http://127.0.0.1:8787/app
curl -s -o /tmp/boss_saas_app.js -w '%{http_code} %{size_download}\n' http://127.0.0.1:8787/app/assets/app.js
curl -s -o /tmp/boss_saas_styles.css -w '%{http_code} %{size_download}\n' http://127.0.0.1:8787/app/assets/styles.css
```

## 7. 执行结果

执行时间：2026-05-20。

自动化执行通过：

```text
python3 -m py_compile storage.py saas_api.py _smoke_saas_api.py _test_saas_mvp_cases.py
python3 _test_saas_mvp_cases.py
python3 _smoke_saas_api.py
node --check saas_web/app.js
```

关键结果：

```text
BSM-P0-001 PASS login=200, me=200
BSM-P1-001 PASS status=409
BSM-P1-002 PASS status=401
BSM-P0-002 PASS status=200
BSM-P0-003 PASS status=200
BSM-P1-007 PASS status=200, parse=parsed
BSM-P1-008 PASS status=200, parse=parsed
BSM-P1-009 PASS status=200, parse=ocr_required
BSM-P1-010 PASS status=200, parse=parse_failed
BSM-P1-013 PASS outsource=0, onsite=0, big_small_week=0, sales=0
BSM-P0-004 PASS profile=200, confirm=200
BSM-P0-005 PASS status=200
BSM-P0-006 PASS status=200
BSM-P0-007 PASS statuses=['running', 'paused', 'running', 'cancelled']
BSM-P1-011 PASS status=200
BSM-P0-008 PASS scan=200
BSM-P0-009 PASS score=100, decision=apply
BSM-P0-010 PASS decision=skip, apply=409
BSM-P0-011 PASS apply=200
BSM-P0-012 PASS risk=medium, policy=require_confirm
BSM-P1-003 PASS status=400
BSM-P1-004 SKIP set BOSS_TEST_REAL_SCAN=1 to hit external BOSS site
BSM-P1-005 PASS cross-user status=404
BSM-P1-006 PASS risk=high
BSM-P0-013 PASS users=200, tasks=200, sessions=200, risks=2, logs=200
```

前端资源验证：

```text
GET /app                         200 9239
GET /app/assets/app.js           200 14839
GET /app/assets/styles.css       200 6260
node --check saas_web/app.js     PASS
```

结论：当前已实现的 SaaS API、PDF/DOCX 基础解析、扫描件识别状态、旧 `.doc` 容错、任务心跳、dry-run Worker、风险策略和静态前端托管测试通过。真实 BOSS 只读扫描保留为可选外站回归。

## 8. 残余风险

- 产品已确认 MVP 四种模式全部打开真实运行：推荐模式、确认投递模式、自动投递模式、托管模式都需要进入真实 BOSS 验收；当前实现仍需补真实扫码、真实扫描、真实投递和真实回复链路。
- 真实扫码登录、真实只读扫描、真实投递均为 MVP 必测；BOSS 页面结构变化归类为自动化适配问题，验证码/风控/账号限制归类为外部平台限制，系统不能绕过，必须暂停或跳过并记录风险事件。
- 前端已完成资源和语法检查；当前环境缺少 `npm/npx`，无法执行 Playwright 浏览器点击验证。
- PDF / Word 已补充基础文本抽取并纳入自动化；扫描件 PDF 返回 `ocr_required` 符合 MVP 预期，OCR 不纳入 MVP，用户需改传文本型 PDF、DOCX 或粘贴文本。
- 产品已确认 MVP 引入 Redis/Celery；当前 SQLite 继续保留为 MVP 数据库，Worker 崩溃恢复粒度先做到关键词级恢复 + 已扫描/已投递 URL 去重。

## 9. 产品讨论点

1. 真实自动投递：MVP 四种模式全部打开真实运行。推荐模式真实扫描但不投递；确认投递模式用户确认后真实投递；自动投递模式按规则真实投递并发送开场白；托管模式真实投递且仅低风险自动回复。
2. 真实 BOSS 验收：真实扫码登录、真实只读扫描、真实投递均为 MVP 必测；页面结构变化属于自动化适配问题；验证码、风控、账号限制属于外部平台限制，系统不能绕过。
3. OCR：不纳入 MVP。扫描件 PDF 返回 `ocr_required`，提示用户改传文本型 PDF、DOCX 或粘贴文本。
4. 队列形态：MVP 引入 Redis/Celery；数据库继续 SQLite；Worker 崩溃恢复粒度先做到关键词级恢复 + 已扫描/已投递 URL 去重。
5. 前端验收：当前阶段接受 API + 静态资源 + JS 语法验证；MVP 完整验收必须补 Playwright UI 点击回归，覆盖注册登录、简历、画像、BOSS 账号、任务、岗位、回复建议、风险事件等关键路径。
6. 画像默认过滤项：外包、驻场、大小周、销售性质岗位不默认过滤；四个字段默认值必须为 `0`，只有用户明确开启才过滤。
