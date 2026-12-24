# BOSS 智能推荐投递助手 MVP PRD 与技术架构

## 1. 项目目标

将现有本地 `boss-auto-apply` 自动投递工具升级为在线 SaaS 后台。用户登录平台后，上传简历生成画像，扫码登录 BOSS，选择运行模式并创建长期投递任务。系统基于浏览器自动化完成岗位搜索、岗位解析、匹配评分、开场白生成、投递执行、HR 消息读取与回复建议。

MVP 目标不是一次性做完整商业平台，而是先跑通最小闭环：

```text
用户注册登录
-> 上传简历生成画像
-> 扫码登录 BOSS
-> 创建投递任务
-> 搜索岗位并评分
-> 按模式投递
-> 生成/发送开场白
-> 读取 HR 消息
-> 生成回复建议或托管回复
-> 记录结果和异常
```

## 2. MVP 范围

### 2.1 本期做

1. 用户账号系统
2. 简历上传与画像生成
3. BOSS 扫码登录
4. 运行模式选择
5. 岗位搜索与匹配评分
6. 自动投递任务
7. AI 个性化开场白生成
8. HR 消息回复建议

后台最小能力：

1. 用户管理
2. BOSS 会话管理
3. 任务队列
4. 浏览器自动化执行器
5. AI 调用服务
6. 操作日志
7. 异常截图与错误记录

### 2.2 本期不做

1. 猎聘、拉勾、智联等多平台
2. App 自动化
3. BOSS 内部接口主链路
4. 套餐计费
5. 复杂运营看板
6. Excel / CSV 导出
7. 简历自动优化
8. 高级 A/B 话术实验
9. 多任务并发运行

## 3. 已确认需求结论

### 3.1 平台范围

MVP 只支持 BOSS 单平台。

### 3.2 数据保存

平台允许加密保存：

1. BOSS 登录态
2. 简历文件与解析结果
3. 用户画像
4. 聊天记录
5. 投递记录
6. Agent 状态与记忆

用户应具备删除数据能力：

1. 清除 BOSS 登录态
2. 删除简历
3. 删除画像
4. 删除聊天记录
5. 删除投递记录

### 3.3 任务并发

MVP 阶段一个用户只运行一个长期任务。该任务可以同时包含自动搜索、自动筛选、自动投递、监听 HR 消息、自动或建议回复的循环逻辑。

### 3.4 高风险处理

遇到高风险动作时：

1. 系统提示用户
2. 生成待确认事项
3. 当前高风险动作跳过
4. 主任务继续处理后续岗位或消息
5. 不因为单个高风险点卡死整个长期任务

## 4. 用户角色

### 4.1 求职用户

使用 SaaS 平台上传简历、配置画像、登录 BOSS、创建投递任务、查看投递和回复结果。

### 4.2 平台管理员

查看用户、任务、浏览器会话、异常截图、风险事件和 AI 调用日志，用于排障与运营。

## 5. 运行模式

系统支持四种模式，模式本质是一组自动化权限预设。

| 模式 | 投递行为 | 回复行为 |
| --- | --- | --- |
| 推荐模式 | 只推荐，不投递 | 可生成建议，不自动发送 |
| 确认投递模式 | 用户确认后批量投递 | 生成建议，用户确认后发送 |
| 自动投递模式 | 系统自动投递 | 生成建议，用户确认后发送 |
| 托管模式 | 系统自动投递 | 低风险自动回复，中高风险生成待确认 |

从低自动化切换到高自动化时，需要二次确认并展示权限清单。从高自动化切换到低自动化或暂停时，立即生效。

## 6. 核心页面

### 6.1 登录 / 注册页

功能：

1. 用户注册
2. 用户登录
3. 忘记密码
4. 基础账号安全

### 6.2 工作台首页

展示：

1. 当前 BOSS 登录状态
2. 当前运行任务
3. 已扫描岗位数
4. 已投递岗位数
5. 待确认回复数
6. 异常暂停或风险事件数

快捷入口：

1. 上传简历
2. 添加 BOSS 账号
3. 创建投递任务
4. 查看消息中心

### 6.3 简历画像页

功能：

1. 上传 PDF 简历
2. 上传 Word 简历
3. 粘贴文本简历
4. AI 解析简历
5. 生成候选人画像
6. 手动编辑画像
7. 多画像管理
8. 配置求职偏好

画像字段：

1. 目标岗位
2. 目标城市
3. 期望薪资
4. 工作年限
5. 当前状态
6. 到岗时间
7. 核心技能
8. 项目经验
9. 行业偏好
10. 公司偏好
11. 是否过滤外包、驻场、大小周、销售性质岗位
12. 黑名单公司和关键词

### 6.4 BOSS 账号页

功能：

1. 添加 BOSS 账号
2. 创建扫码登录会话
3. 展示二维码或登录页面入口
4. 检测登录状态
5. 重新扫码
6. 清除登录态
7. 账号暂停 / 启用

### 6.5 投递任务页

功能：

1. 创建长期投递任务
2. 选择画像
3. 选择 BOSS 账号
4. 选择运行模式
5. 填写关键词、城市、投递要求
6. 启动、暂停、继续、终止
7. 每超过 5 分钟输出当前结果

任务进度展示：

1. 已扫描岗位数
2. 符合条件岗位数
3. 已投递岗位数
4. 已过滤岗位数
5. 失败次数
6. 当前正在处理的岗位
7. 最近一次异常

### 6.6 岗位推荐页

展示：

1. 岗位名称
2. 公司
3. 城市
4. 薪资
5. JD 摘要
6. 匹配分
7. 推荐等级
8. 过滤原因
9. 开场白预览

确认投递模式下支持批量勾选投递。

### 6.7 消息中心

展示：

1. HR 消息列表
2. 会话阶段
3. AI 回复建议
4. 风险等级
5. 待确认回复
6. 托管模式自动回复记录
7. 高风险跳过记录

高风险消息包括：

1. 微信 / 电话 / 邮箱
2. 面试时间最终确认
3. 薪资最终承诺
4. 入职时间最终承诺
5. 证件、社保、银行卡等隐私
6. 简历或画像没有的信息

### 6.8 后台监控页

最小功能：

1. 用户列表
2. 任务列表
3. BOSS 会话状态
4. 浏览器 Worker 状态
5. 异常截图
6. 错误日志
7. AI 调用日志
8. 风险事件列表

## 7. 岗位筛选规则

### 7.1 默认规则

系统提供默认筛选规则，用户只调整偏好，不需要从零配置。

### 7.2 薪资过滤

如果用户期望薪资低于或等于岗位薪资范围最高值，则岗位可进入候选；否则过滤。

示例：用户期望 20K。

```text
15-25K: 可投
18-22K: 可投
12-18K: 过滤
面议: 进入备选，由匹配度和用户设置决定
```

### 7.3 外包等关键词

外包、驻场、大小周、销售性质岗位不默认过滤。只有用户明确要求过滤时才过滤。

### 7.4 匹配分

```text
80-100: 优先投递
60-79: 可投递
0-59: 不投递
```

匹配度低于 60 分绝对不投。

### 7.5 同公司多个岗位

允许投递同一家公司的多个岗位，不做系统限制。系统可提示同公司投递较多，但不强制拦截。

## 8. 自动投递策略

### 8.1 投递数量

系统不强制每日上限，投递数量跟随用户要求。

任务可配置：

1. 本次目标投递数量
2. 投到无匹配岗位为止
3. 持续运行到用户暂停

### 8.2 投递时间

不做固定工作时间限制。任务执行超过 5 分钟，需要输出一次当前执行结果。

### 8.3 开场白

默认使用 AI 个性化开场白。生成依据：

1. 用户画像
2. 简历亮点
3. 岗位 JD
4. 岗位标题
5. 公司或行业信息

支持用户自定义模板。连续投递时话术需要轻微变化。

开场白可以主动提薪资、到岗时间、当前状态，但必须来自用户已确认画像，不能编造。

## 9. 自动回复策略

### 9.1 风险等级

低风险：

1. 要简历
2. 问是否在职
3. 问到岗时间
4. 问期望薪资
5. 问工作年限
6. 问基础技能

中风险：

1. 约面试时间
2. 要微信或电话
3. 问是否接受外包、驻场、出差、大小周
4. 问能不能降薪
5. 问离职原因
6. 问项目细节

高风险：

1. 薪资最终承诺
2. 入职时间最终承诺
3. 面试最终确认
4. 背调、合同、社保、证件、银行卡等隐私
5. 简历没有的技能或经历

### 9.2 发送规则

1. 推荐模式：可生成建议，不自动发送
2. 确认投递模式：用户确认后发送
3. 自动投递模式：用户确认后发送
4. 托管模式：低风险自动回复，中高风险生成待确认并跳过当前动作

## 10. Agent 架构

Agent 采用：

```text
Planner + Tools + Memory + State + Safety Guard
```

### 10.1 Planner 规划层

职责：

1. 判断岗位是否投递
2. 判断使用哪个画像
3. 判断是否生成开场白
4. 判断回复风险等级
5. 判断是否需要用户确认
6. 决定下一步调用哪个工具

输入：

1. 用户画像
2. 任务目标
3. 岗位信息
4. 历史投递结果
5. 当前运行模式
6. 风险规则

### 10.2 Tools 工具层

工具：

1. BOSS 搜索岗位工具
2. BOSS 打开详情工具
3. BOSS 点击沟通工具
4. BOSS 读取消息工具
5. BOSS 发送消息工具
6. 简历解析工具
7. JD 解析工具
8. 匹配评分工具
9. 开场白生成工具
10. 回复生成工具
11. 截图工具
12. 通知工具
13. 日志工具

### 10.3 Memory 记忆层

记忆内容：

1. 用户长期画像
2. 投递过的公司和岗位
3. HR 对话历史
4. 用户确认过的回复
5. 用户拒绝过的话题
6. 黑名单公司和关键词
7. 开场白和回复效果

### 10.4 State 状态层

状态内容：

1. 当前任务状态
2. 当前浏览器会话状态
3. 当前搜索关键词
4. 当前处理页码
5. 当前岗位
6. 已投递岗位
7. 已过滤岗位
8. 待确认消息
9. 最近异常

任务状态：

```text
pending
running
paused
waiting_user_confirm
blocked
failed
completed
cancelled
```

MVP 中，高风险动作不让长期任务进入阻塞状态。系统生成待确认事项后跳过当前动作，任务继续运行。

### 10.5 Safety Guard 安全兜底层

硬规则：

1. 不绕验证码
2. 不绕登录风控
3. 不编造简历没有的经历
4. 不自动发送联系方式
5. 不自动确认面试
6. 不自动承诺薪资
7. 不自动承诺入职时间
8. 不自动发送证件、社保、银行卡等隐私
9. 页面异常、连续失败、账号风险立即暂停或跳过

## 11. 技术架构

### 11.1 总体架构

```text
Frontend Web
  -> Backend API
    -> Agent Orchestrator
      -> Task Queue
        -> Browser Automation Worker
          -> BOSS Web
      -> AI Service
      -> Memory Service
      -> State Service
      -> Safety Guard
    -> PostgreSQL / Redis / Object Storage / Logs
```

### 11.2 推荐技术栈

```text
Frontend: Next.js + React
Backend: FastAPI
Database: PostgreSQL
Queue: Celery + Redis
Browser Worker: Playwright Python
AI: 可插拔 Provider 层
File Storage: S3 / MinIO / OSS
Deployment: Docker Compose 起步，后续 Kubernetes
Observability: structured logs + screenshots + task event timeline
```

### 11.3 为什么使用 Playwright

现有本地项目使用 `DrissionPage + Chrome profile`，适合单用户本地运行。SaaS 版建议使用 Playwright：

1. 更适合服务端浏览器上下文隔离
2. 更适合多 Worker 调度
3. 支持 `storage_state` 保存登录态
4. 支持截图、trace、页面事件
5. 更方便容器化部署

现有 DrissionPage 代码中的选择器、页面流程、异常判断和策略逻辑可以迁移到 Playwright Worker。

## 12. 现有本地代码映射

当前本地项目路径：`<你的项目目录>/boss-auto-apply`。

| 本地文件 | 当前职责 | SaaS 化目标 |
| --- | --- | --- |
| `auth.py` | 扫码登录、Chrome profile、Cookie 检测 | 迁移为 `boss_session_service` 与 Playwright 登录态管理 |
| `search.py` | 岗位搜索、列表解析、薪资过滤 | 迁移为 `boss_job_search_tool` |
| `apply.py` | 打开详情、抓 JD、匹配、投递、发开场白 | 拆分为 `job_detail_tool`、`apply_tool`、`greeting_tool` |
| `jd_matcher.py` | 规则匹配评分和硬过滤 | 保留为规则评分器，并接入画像配置 |
| `reply_engine.py` | HR 意图分类和回复生成 | 拆分为 `message_classifier` 与 `reply_planner` |
| `reply_guard.py` | 回复发送前安全拦截 | 升级为 `safety_guard` |
| `conversation_state.py` | 本地会话状态机 | 迁移到 `conversation_threads`、`agent_states` 表 |
| `dashboard.py` | 本地只读看板 | 迁移为 SaaS 工作台和后台监控 API |
| `storage.py` | CSV/JSON 同步到 SQLite | 替换为 PostgreSQL 持久化 |
| `ai_reply.py` | AI 调用和 prompt | 改造为统一 `ai_service` |
| `main.py` | CLI 主入口 | SaaS 中不作为主入口，只保留为调试脚本参考 |

## 13. 数据模型设计

### 13.1 users

```text
id
email
phone
password_hash
status
created_at
updated_at
```

### 13.2 resumes

```text
id
user_id
file_url
file_type
raw_text
parse_status
parsed_json
created_at
updated_at
```

### 13.3 profiles

```text
id
user_id
resume_id
name
target_titles
target_cities
expected_salary_min_k
expected_salary_max_k
years_experience
current_status
arrival_time
skills
projects
industry_preferences
company_preferences
filter_outsource
filter_onsite
filter_big_small_week
filter_sales
blacklist_companies
blacklist_keywords
confirmed_at
created_at
updated_at
```

### 13.4 boss_accounts

```text
id
user_id
display_name
login_status
encrypted_storage_state
last_login_at
last_check_at
status
created_at
updated_at
```

### 13.5 browser_sessions

```text
id
user_id
boss_account_id
worker_id
session_status
last_url
last_screenshot_url
started_at
ended_at
created_at
updated_at
```

### 13.6 delivery_tasks

```text
id
user_id
boss_account_id
profile_id
mode
status
keywords
city
target_apply_count
run_until_no_match
progress_json
last_progress_at
last_error
started_at
ended_at
created_at
updated_at
```

### 13.7 job_snapshots

```text
id
task_id
user_id
boss_account_id
source_url
title
company
city
salary_text
salary_min_k
salary_max_k
tags
jd_text
raw_snapshot
first_seen_at
created_at
```

### 13.8 job_match_results

```text
id
job_snapshot_id
task_id
profile_id
score
decision
reason
hard_skip
ai_review_json
created_at
```

### 13.9 delivery_records

```text
id
task_id
job_snapshot_id
user_id
boss_account_id
profile_id
mode
status
greeting_text
error_message
applied_at
created_at
```

### 13.10 conversation_threads

```text
id
user_id
boss_account_id
job_snapshot_id
company
hr_name
job_title
stage
last_intent
last_message_at
created_at
updated_at
```

### 13.11 conversation_messages

```text
id
thread_id
user_id
sender_type
message_text
message_time
raw_message
created_at
```

### 13.12 reply_suggestions

```text
id
thread_id
message_id
task_id
user_id
intent
risk_level
suggested_text
send_policy
status
safety_notes
confirmed_by_user_at
sent_at
created_at
updated_at
```

### 13.13 agent_states

```text
id
task_id
user_id
state_key
state_json
version
created_at
updated_at
```

### 13.14 agent_memories

```text
id
user_id
memory_type
memory_key
memory_text
memory_json
source_type
source_id
created_at
updated_at
```

### 13.15 risk_events

```text
id
user_id
task_id
boss_account_id
event_type
risk_level
message
action_taken
screenshot_url
raw_context
created_at
```

### 13.16 operation_logs

```text
id
user_id
task_id
actor_type
action
target_type
target_id
message
metadata
created_at
```

## 14. API 初稿

### 14.1 Auth

```text
POST /api/auth/register
POST /api/auth/login
POST /api/auth/logout
GET  /api/auth/me
```

### 14.2 Resume and Profile

```text
POST /api/resumes/upload
POST /api/resumes/text
GET  /api/resumes
GET  /api/resumes/{id}
POST /api/resumes/{id}/parse

GET  /api/profiles
POST /api/profiles
GET  /api/profiles/{id}
PUT  /api/profiles/{id}
DELETE /api/profiles/{id}
POST /api/profiles/{id}/confirm
```

### 14.3 BOSS Account

```text
POST /api/boss-accounts
GET  /api/boss-accounts
GET  /api/boss-accounts/{id}
POST /api/boss-accounts/{id}/login-session
GET  /api/boss-accounts/{id}/login-status
POST /api/boss-accounts/{id}/clear-session
POST /api/boss-accounts/{id}/pause
POST /api/boss-accounts/{id}/resume
```

### 14.4 Delivery Task

```text
POST /api/delivery-tasks
GET  /api/delivery-tasks
GET  /api/delivery-tasks/{id}
POST /api/delivery-tasks/{id}/start
POST /api/delivery-tasks/{id}/pause
POST /api/delivery-tasks/{id}/resume
POST /api/delivery-tasks/{id}/cancel
GET  /api/delivery-tasks/{id}/events
GET  /api/delivery-tasks/{id}/progress
```

### 14.5 Jobs

```text
GET  /api/delivery-tasks/{id}/jobs
GET  /api/jobs/{id}
POST /api/jobs/{id}/confirm-apply
POST /api/jobs/batch-confirm-apply
```

### 14.6 Messages and Replies

```text
GET  /api/messages/threads
GET  /api/messages/threads/{id}
GET  /api/reply-suggestions
POST /api/reply-suggestions/{id}/confirm-send
POST /api/reply-suggestions/{id}/reject
POST /api/reply-suggestions/{id}/edit-and-send
```

### 14.7 Admin

```text
GET /api/admin/users
GET /api/admin/tasks
GET /api/admin/browser-sessions
GET /api/admin/risk-events
GET /api/admin/operation-logs
GET /api/admin/ai-calls
```

## 15. Worker 任务设计

### 15.1 resume.parse

输入：

```text
resume_id
user_id
```

输出：

```text
parsed_json
profile_draft
```

### 15.2 boss.login.prepare

输入：

```text
boss_account_id
user_id
```

输出：

```text
login_session_id
login_url_or_qr_state
```

### 15.3 job.scan

输入：

```text
task_id
keyword
city
profile_id
```

输出：

```text
job_snapshots
```

### 15.4 job.match

输入：

```text
job_snapshot_id
profile_id
```

输出：

```text
score
decision
reason
```

### 15.5 job.apply

输入：

```text
task_id
job_snapshot_id
mode
```

输出：

```text
delivery_record
```

### 15.6 chat.poll

输入：

```text
task_id
boss_account_id
```

输出：

```text
conversation_messages
```

### 15.7 reply.generate

输入：

```text
thread_id
message_id
profile_id
mode
```

输出：

```text
reply_suggestion
```

### 15.8 reply.send

输入：

```text
reply_suggestion_id
```

输出：

```text
sent_at
send_result
```

## 16. 异常与风控

### 16.1 直接暂停

1. 验证码
2. 登录失效
3. 账号风险提示
4. 浏览器会话不可恢复
5. 页面结构大面积变化
6. 连续投递失败超过阈值

### 16.2 跳过并继续

1. 单个岗位解析失败
2. 单个岗位匹配分低于 60
3. HR 消息为中高风险
4. HR 问简历没有的技能
5. HR 要联系方式
6. HR 要隐私材料

### 16.3 必须记录

1. 当前 URL
2. 当前页面截图
3. 当前任务步骤
4. 触发规则
5. 采取动作
6. 原始上下文摘要

## 17. 开发拆分

### 17.1 第一阶段：SaaS 基础框架

1. 初始化前端项目
2. 初始化 FastAPI 后端
3. 用户注册登录
4. PostgreSQL 表结构
5. Redis 和 Celery
6. 文件上传
7. 基础工作台

验收：

1. 用户可注册登录
2. 可上传简历文件
3. 可创建画像草稿
4. 后台可看到用户和基础日志

### 17.2 第二阶段：画像与任务配置

1. 简历文本解析
2. AI 画像生成
3. 画像编辑确认
4. BOSS 账号管理
5. 任务创建页面
6. 运行模式配置

验收：

1. 用户可生成并确认画像
2. 用户可创建 BOSS 账号记录
3. 用户可创建投递任务

### 17.3 第三阶段：浏览器 Worker

1. Playwright Worker 容器
2. BOSS 扫码登录
3. 登录态加密保存
4. 岗位搜索
5. 岗位详情解析
6. 截图和日志

验收：

1. 用户可扫码登录 BOSS
2. Worker 可搜索并保存岗位快照
3. 登录失效可提示用户

### 17.4 第四阶段：匹配与投递

1. 迁移 `jd_matcher.py` 规则
2. 接入画像字段
3. 生成 AI 开场白
4. 按模式投递
5. 投递记录落库

验收：

1. 60 分以下不投
2. AI 开场白可生成
3. 自动投递模式可完成投递
4. 确认投递模式可等待用户确认

### 17.5 第五阶段：消息与回复

1. 迁移 `reply_engine.py` 意图分类
2. 迁移 `reply_guard.py` 安全兜底
3. 读取 HR 消息
4. 生成回复建议
5. 托管模式低风险自动回复
6. 中高风险生成待确认

验收：

1. HR 消息可读取
2. 回复建议可生成
3. 联系方式/面试/薪资承诺不会自动发送
4. 高风险跳过并继续任务

### 17.6 第六阶段：后台监控与稳定性

1. 任务事件时间线
2. 风险事件列表
3. 异常截图查看
4. Worker 状态查看
5. 任务恢复
6. 5 分钟进度输出

验收：

1. 管理员可看到任务状态
2. 异常可定位到截图和日志
3. 长期任务可暂停、继续、取消

## 18. 测试入口

后续可让测试 skill 基于以下场景设计测试用例。

### 18.1 功能测试

1. 用户注册登录
2. 简历上传
3. PDF 解析
4. Word 解析
5. 文本简历解析
6. 画像生成与编辑
7. BOSS 扫码登录
8. 登录态清除
9. 创建投递任务
10. 四种运行模式
11. 岗位搜索
12. 薪资过滤
13. 匹配分低于 60 不投
14. AI 开场白生成
15. 自动投递
16. 确认投递
17. HR 消息读取
18. 回复建议生成
19. 托管模式低风险自动回复
20. 高风险跳过并生成待确认

### 18.2 风控测试

1. 验证码页面暂停
2. 登录失效暂停
3. 账号风险提示暂停
4. 页面结构变化记录截图
5. HR 要电话不自动回复
6. HR 要微信不自动回复
7. HR 要证件不自动回复
8. HR 问简历没有的技能不编造
9. HR 约面试不自动最终确认
10. HR 问薪资最终承诺不自动确认

### 18.3 长任务测试

1. 任务超过 5 分钟输出进度
2. 单个高风险会话跳过后继续处理其他消息
3. 单个岗位解析失败后继续处理下一岗位
4. 用户暂停后立即停止自动操作
5. 用户继续后从状态恢复
6. 用户取消后释放浏览器会话

## 19. MVP 成功标准

1. 用户能注册登录。
2. 用户能上传简历并生成画像。
3. 用户能扫码登录 BOSS。
4. 用户能创建一个长期投递任务。
5. 系统能搜索岗位并保存岗位快照。
6. 系统能根据画像和偏好打分。
7. 系统能过滤 60 分以下岗位。
8. 系统能按模式投递。
9. 系统能生成 AI 个性化开场白。
10. 系统能读取 HR 消息并生成回复建议。
11. 托管模式只自动回复低风险消息。
12. 中高风险消息跳过并生成待确认事项。
13. 遇到验证码、登录失效、账号风险时暂停并记录。
14. 管理后台能看到任务状态、日志、截图和风险事件。

