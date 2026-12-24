const state = {
  token: localStorage.getItem("boss_saas_token") || "",
  gatewayAuthed: false,
  user: null,
  resumeId: null,
  profileId: null,
  bossAccountId: null,
  taskId: null,
  jobId: null,
  threadId: null,
  profileSuggestion: null,
  profileReady: false,
  bossLoggedIn: false,
  taskRunning: false,
  localAgentReady: false,
};

const LOCAL_AGENT_CONFIG_KEY = "boss_saas_local_agent_config";
const BROWSER_AGENT_SOURCE = "boss-saas-web";
const BROWSER_AGENT_HELP = "请先安装并启用 browser_agent 浏览器扩展，然后刷新本页再启动任务。";
const LOCAL_WORKER_URL = "http://127.0.0.1:8790";
const LOCAL_WORKER_HELP = "请先在本机打开 BOSS Local Worker Agent，并保持窗口运行；检测到 127.0.0.1:8790 ready 后再启动任务。";

const $ = (id) => document.getElementById(id);

function on(id, event, handler) {
  const el = $(id);
  if (el) el.addEventListener(event, handler);
}

function syncShellVisibility() {
  const loginScreen = $("loginScreen");
  let appShell = $("appShell");
  if (loginScreen) loginScreen.hidden = state.gatewayAuthed;
  if (state.gatewayAuthed && !appShell) {
    const template = $("appShellTemplate");
    if (template?.content) {
      document.body.insertBefore(template.content.cloneNode(true), $("toast"));
      appShell = $("appShell");
      bind();
    }
  }
  if (!state.gatewayAuthed && appShell) {
    appShell.remove();
  }
  const workspaceIdentityPanel = $("workspaceIdentityPanel");
  if (workspaceIdentityPanel) workspaceIdentityPanel.hidden = true;
}

function splitCsv(value) {
  return String(value || "")
    .split(",")
    .map((item) => item.trim())
    .filter(Boolean);
}

function badgeClass(status) {
  if (["running", "logged_in", "local_confirmed", "active", "sent", "confirmed", "ok"].includes(status)) return "success";
  if (["paused", "pending_qr", "pending_user_login", "pending_confirm", "pending_user_confirm", "pending_local_execution", "draft"].includes(status)) return "warning";
  if (["no_match"].includes(status)) return "warning";
  if (["cancelled", "expired", "failed", "error"].includes(status)) return "error";
  return "info";
}

function setBadge(el, text, status = "info") {
  if (!el) return;
  el.className = `badge ${badgeClass(status)}`;
  el.textContent = text;
}

function setTaskActionState(kind, message = "") {
  const badge = $("activeTaskBadge");
  if (!badge) return;
  const panel = $("taskStatusPanel");
  const title = $("taskStatusTitle");
  const text = $("taskStatusText");
  if (panel) panel.className = `task-status-panel ${kind}`;
  if (kind === "loading") {
    setBadge(badge, message || "任务执行中...", "warning");
    if (title) title.textContent = "任务执行中";
    if (text) text.textContent = message || "系统正在真实筛岗并发起投递，请稍候。";
    return;
  }
  if (kind === "success") {
    setBadge(badge, message || "任务完成", "success");
    if (title) title.textContent = "任务完成";
    if (text) text.textContent = message || "本轮真实投递已经完成。";
    return;
  }
  if (kind === "error") {
    setBadge(badge, message || "任务失败", "error");
    if (title) title.textContent = "任务异常";
    if (text) text.textContent = message || "任务执行失败，请查看错误信息。";
    return;
  }
  if (kind === "pending") {
    setBadge(badge, message || "待本地 Agent 执行", "warning");
    if (title) title.textContent = "待本机执行";
    if (text) text.textContent = message || "任务已启动到本机执行队列，等待本机 worker 接入 BOSS 登录态。";
    return;
  }
  if (kind === "idle") {
    setBadge(badge, message || "未选择任务", "info");
    if (title) title.textContent = "等待启动";
    if (text) text.textContent = "生成任务并完成扫码后，可以启动真实投递。";
    return;
  }
}

function updateActionAvailability() {
  const hasProfile = !!state.profileReady;
  const hasTask = !!state.taskId;
  const isLoggedInBoss = !!state.bossLoggedIn;
  const isRunning = !!state.taskRunning;

  const taskSetupPanel = $("taskSetupPanel");
  const taskSetupLockHint = $("taskSetupLockHint");
  if (taskSetupPanel) taskSetupPanel.classList.toggle("is-locked", !hasProfile);
  if (taskSetupLockHint) taskSetupLockHint.hidden = hasProfile;

  const bossLoginPanel = $("bossLoginPanel");
  const bossLoginLockHint = $("bossLoginLockHint");
  if (bossLoginPanel) bossLoginPanel.classList.toggle("is-locked", !hasTask);
  if (bossLoginLockHint) bossLoginLockHint.hidden = hasTask;

  const createTaskBtn = $("createTaskBtn");
  if (createTaskBtn) createTaskBtn.disabled = !hasProfile || isRunning;

  const prepareLoginBtn = $("prepareLoginBtn");
  if (prepareLoginBtn) {
    prepareLoginBtn.classList.toggle("disabled", !hasTask || isRunning);
    prepareLoginBtn.setAttribute("aria-disabled", !hasTask || isRunning ? "true" : "false");
    prepareLoginBtn.tabIndex = !hasTask || isRunning ? -1 : 0;
    if (!hasTask || isRunning) {
      prepareLoginBtn.removeAttribute("href");
    } else if (!prepareLoginBtn.getAttribute("href")) {
      prepareLoginBtn.href = "https://www.zhipin.com/web/user/";
    }
  }

  const startTaskBtn = $("startTaskBtn");
  if (startTaskBtn) startTaskBtn.disabled = !hasTask || !isLoggedInBoss || isRunning;

  const cancelBtn = $("cancelBtn");
  if (cancelBtn) cancelBtn.disabled = !isRunning;
}

function setUiBusy(disabled) {
  const buttonIds = [
    "quickLocalBtn",
    "registerBtn",
    "loginBtn",
    "logoutBtn",
    "refreshBtn",
    "createResumeBtn",
    "uploadResumeBtn",
    "parseResumeBtn",
    "createTaskBtn",
    "prepareLoginBtn",
    "createThreadBtn",
    "appendMessageBtn",
    "replyBtn",
  ];
  for (const id of buttonIds) {
    const el = $(id);
    if (el) el.disabled = disabled;
  }
  if (disabled) {
    const startTaskBtn = $("startTaskBtn");
    if (startTaskBtn) startTaskBtn.disabled = true;
    const cancelBtn = $("cancelBtn");
    if (cancelBtn) cancelBtn.disabled = !state.taskRunning;
    return;
  }
  updateActionAvailability();
}

function toast(message) {
  const el = $("toast");
  el.textContent = message;
  el.hidden = false;
  window.clearTimeout(toast._timer);
  toast._timer = window.setTimeout(() => {
    el.hidden = true;
  }, 3600);
}

function setBossLoginDialog(payload = {}) {
  const dialog = $("bossLoginDialog");
  if (!dialog) return;
  const title = $("bossLoginDialogTitle");
  const status = $("bossLoginDialogStatus");
  const hint = $("bossLoginDialogHint");
  const qrPanel = $("bossLoginQrPanel");
  const qrImage = $("bossLoginQrImage");
  const localActions = $("bossLocalLoginActions");
  const localLink = $("bossLocalLoginLink");

  dialog.className = `modal-backdrop ${badgeClass(payload.status || "")}`;
  if (title) title.textContent = payload.title || "本机 BOSS 登录确认";
  if (status) status.textContent = payload.status || "等待本机确认";
  if (hint) hint.textContent = payload.hint || "请在本机浏览器确认 BOSS 已登录。";
  if (qrPanel && qrImage) {
    if (payload.screenshotUrl) {
      qrImage.src = `${payload.screenshotUrl}${payload.screenshotUrl.includes("?") ? "&" : "?"}t=${Date.now()}`;
      qrPanel.hidden = false;
    } else {
      qrPanel.hidden = true;
    }
  }
  if (localActions) localActions.hidden = !payload.showLocalActions;
  if (localLink && payload.loginUrl) localLink.href = payload.loginUrl;
  dialog.hidden = false;
}

function closeBossLoginDialog() {
  const dialog = $("bossLoginDialog");
  if (dialog) dialog.hidden = true;
}

function openAgentConfigDialog() {
  const dialog = $("agentConfigDialog");
  if (dialog) dialog.hidden = false;
}

function closeAgentConfigDialog() {
  const dialog = $("agentConfigDialog");
  if (dialog) dialog.hidden = true;
}

function resetActiveState() {
  state.user = null;
  state.resumeId = null;
  state.profileId = null;
  state.bossAccountId = null;
  state.taskId = null;
  state.jobId = null;
  state.threadId = null;
  state.profileSuggestion = null;
  state.profileReady = false;
  state.bossLoggedIn = false;
  const resumeText = $("resumeText");
  if (resumeText) resumeText.value = "";
  setTaskActionState("idle", "未选择任务");
  applyProfileSuggestion(null);
  renderJobs([]);
  updateActionAvailability();
}

function resetDownstreamState(message = "未选择任务") {
  state.profileId = null;
  state.bossAccountId = null;
  state.taskId = null;
  state.jobId = null;
  state.threadId = null;
  state.bossLoggedIn = false;
  state.taskRunning = false;
  setTaskActionState("idle", message);
  renderJobs([]);
  updateActionAvailability();
}

async function api(path, options = {}) {
  const headers = { ...(options.headers || {}) };
  if (!(options.body instanceof FormData)) headers["Content-Type"] = "application/json";
  if (state.token) headers.Authorization = `Bearer ${state.token}`;
  const response = await fetch(path, { ...options, headers });
  const contentType = response.headers.get("content-type") || "";
  const payload = contentType.includes("application/json") ? await response.json() : await response.text();
  if (!response.ok) {
    const detail = payload && payload.detail ? payload.detail : payload;
    throw new Error(errorMessage(detail) || `HTTP ${response.status}`);
  }
  return payload;
}

function browserAgentMessage(type, payload = {}, options = {}) {
  return new Promise((resolve, reject) => {
    const requestId = `${Date.now()}-${Math.random().toString(16).slice(2)}`;
    const timeoutMs = Number(options.timeoutMs || 5000);
    const timer = window.setTimeout(() => {
      window.removeEventListener("message", onMessage);
      reject(new Error(`浏览器扩展 Agent ${Math.round(timeoutMs / 1000)}秒内未响应`));
    }, timeoutMs);
    function onMessage(event) {
      const data = event.data;
      if (!data || data.source !== "boss-browser-agent" || data.requestId !== requestId) return;
      window.clearTimeout(timer);
      window.removeEventListener("message", onMessage);
      if (data.ok) {
        resolve(data.payload);
      } else {
        reject(new Error(data.payload?.error || "浏览器扩展 Agent 调用失败"));
      }
    }
    window.addEventListener("message", onMessage);
    window.postMessage({ source: BROWSER_AGENT_SOURCE, requestId, type, ...payload }, "*");
  });
}

async function localWorkerRequest(path, options = {}) {
  let response;
  try {
    response = await fetch(`${LOCAL_WORKER_URL}${path}`, {
      ...options,
      headers: {
        "Content-Type": "application/json",
        ...(options.headers || {}),
      },
    });
  } catch (error) {
    throw new Error(`本机 worker 未连接。${LOCAL_WORKER_HELP}`);
  }
  const contentType = response.headers.get("content-type") || "";
  const payload = contentType.includes("application/json") ? await response.json() : await response.text();
  if (!response.ok) {
    const detail = payload && payload.detail ? payload.detail : payload;
    throw new Error(errorMessage(detail) || `本机 worker HTTP ${response.status}`);
  }
  return payload;
}

async function checkLocalWorker() {
  const health = await localWorkerRequest("/health");
  state.localAgentReady = health.status === "ok";
  return health;
}

async function waitForLocalWorker(timeoutMs = 15000) {
  const deadline = Date.now() + timeoutMs;
  let lastError;
  while (Date.now() < deadline) {
    try {
      return await checkLocalWorker();
    } catch (error) {
      lastError = error;
      await new Promise((resolve) => window.setTimeout(resolve, 1000));
    }
  }
  throw lastError || new Error(`本机 worker 未在 ${Math.round(timeoutMs / 1000)} 秒内就绪。${LOCAL_WORKER_HELP}`);
}

async function runTaskWithLocalWorker(workerPayload) {
  await waitForLocalWorker(5000);
  return localWorkerRequest("/run-task", {
    method: "POST",
    body: JSON.stringify(workerPayload),
  });
}

async function fillAppliedJobsFromLocalWorker(result = {}) {
  if (Array.isArray(result.applied_jobs) && result.applied_jobs.length) return result;
  if (!state.taskId) return result;
  try {
    const progressTask = await api(`/api/delivery-tasks/${state.taskId}/progress`);
    const anchor = progressTask?.progress_json?.log_anchor;
    if (!anchor) return result;
    const limit = Math.max(1, Number(result.applied || result.considered || $("targetCount")?.value || 1));
    const response = await localWorkerRequest("/apply-log-successes", {
      method: "POST",
      body: JSON.stringify({ anchor, limit }),
    });
    if (Array.isArray(response.items) && response.items.length) {
      result.applied_jobs = response.items;
    }
  } catch {
    // Keep the original result; the UI can still show the applied count.
  }
  return result;
}

async function completeTaskFromLocalWorker(result = {}) {
  if (!state.taskId) return;
  const status = result.status === "completed" ? "completed" : result.status === "no_match" ? "no_match" : "failed";
  const appliedJobs = normalizeAppliedJobs(result.applied_jobs);
  const syncedAppliedCount = appliedJobs.length;
  const fallbackMessage = syncedAppliedCount
    ? ""
    : "本机执行已完成，但宿主机 jobs_log.csv 没有新增 success 记录，本轮未形成可展示的投递明细。";
  await api(`/api/delivery-tasks/${state.taskId}/agent-complete`, {
    method: "POST",
    body: JSON.stringify({
      status,
      worker_id: "local-worker",
      message: result.message || fallbackMessage,
      progress: {
        stage: `local_worker_${status}`,
        applied: syncedAppliedCount,
        considered: Number(result.considered || result.raw?.run_summary?.considered || 0),
        skipped: Number(result.raw?.run_summary?.skipped || 0),
        last_note: result.message || fallbackMessage,
      },
      applied_jobs: appliedJobs,
    }),
  });
}

function agentConfigPayload() {
  return {
    provider: $("agentProvider")?.value.trim() || "openai_compatible",
    base_url: $("agentBaseUrl")?.value.trim(),
    api_key: $("agentApiKey")?.value.trim(),
    model: $("agentModel")?.value.trim(),
  };
}

function saveLocalAgentConfigToBrowser(payload) {
  window.localStorage.setItem(LOCAL_AGENT_CONFIG_KEY, JSON.stringify(payload));
}

function loadLocalAgentConfigFromBrowser() {
  try {
    const raw = window.localStorage.getItem(LOCAL_AGENT_CONFIG_KEY);
    return raw ? JSON.parse(raw) : {};
  } catch {
    return {};
  }
}

async function loadLocalAgentConfig() {
  const config = loadLocalAgentConfigFromBrowser();
  if ($("agentProvider")) $("agentProvider").value = config.provider || "openai_compatible";
  if ($("agentBaseUrl")) $("agentBaseUrl").value = config.base_url || "https://token-plan.cn-beijing.maas.aliyuncs.com/compatible-mode/v1";
  if ($("agentApiKey")) $("agentApiKey").value = config.api_key || "";
  if ($("agentModel")) $("agentModel").value = config.model || "qwen3.6-plus";
}

async function saveLocalAgentConfig() {
  const payload = agentConfigPayload();
  if (!payload.base_url || !payload.api_key || !payload.model) {
    throw new Error("请先填写本地 Agent 的 API 地址、API Key 和模型名");
  }
  saveLocalAgentConfigToBrowser(payload);
  state.localAgentReady = true;
  toast("本地 Agent 配置已保存到当前浏览器");
}

async function checkLocalAgent() {
  try {
    const health = await checkLocalWorker();
    toast(`本机 worker 已就绪：${health.scope || "127.0.0.1:8790"}`);
    return;
  } catch {
    // Keep the browser-extension/model config checks as fallback diagnostics.
  }
  try {
    const health = await browserAgentMessage("boss-agent:health");
    state.localAgentReady = !!health.config_ready;
    if (state.localAgentReady) toast(`浏览器扩展 Agent 已就绪：${health.model}`);
    else toast("浏览器扩展 Agent 已连接，但还没保存模型配置");
    return;
  } catch {
    const config = loadLocalAgentConfigFromBrowser();
    state.localAgentReady = !!(config.base_url && config.api_key && config.model);
    if (state.localAgentReady) toast(`浏览器本地 Agent 配置已就绪：${config.model}`);
    else toast("当前浏览器还没保存本地 Agent 配置");
  }
}

async function browserAgentProfileParse(rawText) {
  const config = loadLocalAgentConfigFromBrowser();
  if (!config.base_url || !config.api_key || !config.model) {
    throw new Error("请先保存本地 Agent 配置，再生成画像");
  }
  const url = `${String(config.base_url).replace(/\/$/, "")}/chat/completions`;
  const response = await fetch(url, {
    method: "POST",
    headers: {
      "Content-Type": "application/json",
      Authorization: `Bearer ${config.api_key}`,
    },
    body: JSON.stringify({
      model: config.model,
      messages: [
        { role: "system", content: "You are a precise JSON-only extraction assistant." },
        {
          role: "user",
          content: [
            "从简历中提取画像，只输出JSON。",
            "字段: name,target_titles,skills,years_experience,summary。",
            "target_titles最多4个，skills最多10个，summary最多60字。",
            `简历:${String(rawText || "").slice(0, 5000)}`,
          ].join(""),
        },
      ],
      temperature: 0.2,
    }),
  });
  const payload = await response.json();
  if (!response.ok) {
    const detail = payload?.error?.message || payload?.detail || JSON.stringify(payload);
    throw new Error(`本地 Agent 模型调用失败：${detail}`);
  }
  const content = payload?.choices?.[0]?.message?.content;
  if (!content) throw new Error("本地 Agent 模型返回为空");
  const match = String(content).match(/\{[\s\S]*\}/);
  const parsed = JSON.parse(match ? match[0] : content);
  return { profile_suggestion: parsed };
}

async function serverFallbackProfileParse(rawText) {
  const result = await api("/api/resumes/text", {
    method: "POST",
    body: JSON.stringify({ raw_text: rawText, file_type: "text" }),
  });
  return {
    resumeResult: result,
    profile_suggestion: result.profile_suggestion,
  };
}

function errorMessage(error) {
  if (typeof error === "string") return error;
  if (error && typeof error.message === "string") return error.message;
  if (error && typeof error.detail === "string") return error.detail;
  if (error && typeof error === "object") return JSON.stringify(error);
  return String(error || "");
}

function setLoginError(message = "") {
  const box = $("loginError");
  if (!box) return;
  if (!message) {
    box.hidden = true;
    box.textContent = "";
    return;
  }
  box.hidden = false;
  box.textContent = message;
}

function getLocalWorkspaceCredentials() {
  const saved = window.localStorage.getItem("boss_saas_local_credentials");
  if (saved) {
    try {
      const parsed = JSON.parse(saved);
      if (parsed?.email && parsed?.password) return parsed;
    } catch {
      window.localStorage.removeItem("boss_saas_local_credentials");
    }
  }
  const suffix = `${Date.now()}-${Math.random().toString(16).slice(2, 8)}`;
  const credentials = {
    email: `local-${suffix}@example.com`,
    password: "Aa11111111..",
    phone: "13800138000",
  };
  window.localStorage.setItem("boss_saas_local_credentials", JSON.stringify(credentials));
  return credentials;
}

function resetLocalWorkspaceCredentials() {
  window.localStorage.removeItem("boss_saas_local_credentials");
  localStorage.removeItem("boss_saas_token");
  state.token = "";
}

async function safeRun(label, fn) {
  const profileActionLabels = new Set(["保存简历", "上传解析简历", "重解析简历"]);
  try {
    setUiBusy(true);
    const result = await fn();
    toast(`${label}完成`);
    await refreshAll();
    return result;
  } catch (error) {
    if (label === "启动任务") {
      setTaskActionState("error", "任务失败");
    }
    toast(`${label}失败：${errorMessage(error)}`);
    throw error;
  } finally {
    if (state.taskRunning) {
      setUiBusy(true);
    } else {
      setUiBusy(false);
      updateActionAvailability();
      if (profileActionLabels.has(label)) {
        setProfileActionButtonsEnabled();
      }
    }
  }
}

function setProfileActionButtonsEnabled() {
  for (const id of ["createResumeBtn", "uploadResumeBtn", "parseResumeBtn"]) {
    const el = $(id);
    if (el) el.disabled = false;
  }
}

function latestTask(items = []) {
  return Array.isArray(items) && items.length ? items[0] : null;
}

function normalizeAppliedJobs(items = []) {
  if (!Array.isArray(items)) return [];
  return items.map((job) => ({
    title: job?.title || "-",
    company: job?.company || "-",
    city: job?.city || $("cityInput")?.value?.trim() || "",
    chat_message: job?.chat_message || job?.greeting_text || job?.message || "已点击沟通",
  }));
}

function renderJobs(items) {
  const body = $("jobsBody");
  if (!body) return;
  if (!items.length) {
    body.innerHTML = '<tr><td colspan="4" class="empty">暂无成功投递记录</td></tr>';
    return;
  }
  body.innerHTML = items
    .map(
      (job) => `
      <tr>
        <td>${job.title || "-"}</td>
        <td>${job.company || "-"}</td>
        <td>${job.city || "-"}</td>
        <td><span class="meta">${job.chat_message || "-"}</span></td>
      </tr>
    `,
    )
    .join("");
}

function applyProfileSuggestion(profile) {
  state.profileSuggestion = profile || null;
  state.profileReady = !!profile;
  const box = $("profilePreview");
  if (!box) return;
  box.classList.remove("error");
  if (!profile) {
    box.innerHTML = "<strong>画像待生成</strong><span>上传或保存简历后自动生成。</span>";
    updateActionAvailability();
    return;
  }
  const titles = (profile.target_titles || []).join("、") || "待识别";
  const skills = (profile.skills || []).slice(0, 8).join("、") || "待识别";
  const source = profile.source === "ai" ? "AI 解析" : "画像生成";
  box.innerHTML = `
    <strong>${source}：${profile.summary || "已生成候选人画像"}</strong>
    <span>岗位方向：${titles}</span>
    <span>核心技能：${skills}</span>
  `;
  updateActionAvailability();
}

function showProfileGenerationError(message) {
  state.profileSuggestion = null;
  state.profileReady = false;
  resetDownstreamState("画像生成失败");
  const box = $("profilePreview");
  if (!box) return;
  box.classList.add("error");
  box.innerHTML = `
    <strong>AI 画像生成失败</strong>
    <span>${errorMessage(message)}</span>
  `;
  updateActionAvailability();
  setProfileActionButtonsEnabled();
}

async function pollLoginStatus(accountId, maxRounds = 20) {
  for (let round = 0; round < maxRounds; round += 1) {
    const status = await api(`/api/boss-accounts/${accountId}/login-status`);
    if (status.login_status === "logged_in") return status;
    if (status.login_status === "error") return status;
    await new Promise((resolve) => setTimeout(resolve, 2000));
  }
  return await api(`/api/boss-accounts/${accountId}/login-status`);
}

async function pollBossLoginDialog(accountId, loginUrl, maxRounds = 90) {
  for (let round = 0; round < maxRounds; round += 1) {
    const status = await api(`/api/boss-accounts/${accountId}/login-status`);
    const done = status.login_status === "logged_in";
    const failed = status.login_status === "error";
    setBossLoginDialog({
      title: done ? "BOSS 登录完成" : "BOSS 登录状态检查",
      status: status.login_status,
      hint: done
        ? "BOSS 登录状态已确认。"
        : failed
          ? "系统检查登录态失败，请确认本机 BOSS 已登录。"
          : "正在检查本机登录状态。",
    });
    if (done || failed) return status;
    await new Promise((resolve) => setTimeout(resolve, 2000));
  }
  return {
    login_status: "pending_qr",
    login_url_or_qr_state: loginUrl,
  };
}

async function pollTaskCompletion(taskId, maxRounds = 180) {
  for (let round = 0; round < maxRounds; round += 1) {
    const task = await api(`/api/delivery-tasks/${taskId}/progress`);
    if (["completed", "failed", "cancelled", "no_match", "pending_local_execution"].includes(task.status)) return task;
    await new Promise((resolve) => setTimeout(resolve, 1000));
  }
  return await api(`/api/delivery-tasks/${taskId}/progress`);
}

async function refreshTaskJobs() {
  if (!state.taskId) {
    renderJobs([]);
    return;
  }
  try {
    const jobs = await api(`/api/delivery-tasks/${state.taskId}/applied-jobs`);
    renderJobs(jobs.items || []);
  } catch (error) {
    if (String(error.message || "").includes("record not found")) {
      state.taskId = null;
      state.jobId = null;
      setTaskActionState("idle", "未选择任务");
      renderJobs([]);
      return;
    }
    throw error;
  }
}

async function refreshAll() {
  if (!state.gatewayAuthed) {
    syncShellVisibility();
    return;
  }
  try {
    const health = await api("/api/health");
    setBadge($("apiStatus"), health.status.toUpperCase(), health.status);
  } catch {
    setBadge($("apiStatus"), "API ERROR", "error");
  }

  if (state.token) {
    try {
      const me = await api("/api/auth/me");
      state.user = me.user;
      setBadge($("userStatus"), "admin", "info");
    } catch {
      state.token = "";
      localStorage.removeItem("boss_saas_token");
      setBadge($("userStatus"), "admin", "info");
    }
  } else {
    setBadge($("userStatus"), "admin", "info");
  }

  if (!state.token) return;

  const [, accounts, tasks] = await Promise.all([
    api("/api/profiles"),
    api("/api/boss-accounts"),
    api("/api/delivery-tasks"),
  ]);

  if (!state.profileReady) {
    resetDownstreamState("未选择任务");
    const prepareLoginBtn = $("prepareLoginBtn");
    if (prepareLoginBtn) prepareLoginBtn.textContent = "扫码登录 BOSS";
    return;
  }

  const currentBoss = (accounts.items || []).find((item) => item.id === state.bossAccountId);
  if (state.bossAccountId && ["logged_in", "local_confirmed"].includes(currentBoss?.login_status)) {
    try {
      const status = await api(`/api/boss-accounts/${state.bossAccountId}/login-status`);
      state.bossLoggedIn = ["logged_in", "local_confirmed"].includes(status.login_status);
    } catch {
      state.bossLoggedIn = false;
    }
  } else {
    state.bossLoggedIn = false;
  }
  const prepareLoginBtn = $("prepareLoginBtn");
  if (prepareLoginBtn) prepareLoginBtn.textContent = state.bossLoggedIn ? "已本机登录 BOSS" : "扫码登录 BOSS";
  const taskItems = tasks.items || [];
  const currentTaskStillExists = state.taskId && taskItems.some((task) => task.id === state.taskId);
  if (!currentTaskStillExists) {
    const newestTask = latestTask(taskItems);
    state.taskId = newestTask?.id || null;
    state.jobId = null;
    if (!state.taskId) {
      setTaskActionState("idle", "未选择任务");
    }
  }
  if (state.taskId) {
    const activeTask = taskItems.find((task) => task.id === state.taskId);
    if (activeTask?.status === "pending_local_execution") {
      const note = activeTask.progress_json?.last_note || "已进入待本机执行状态";
      setTaskActionState("pending", note);
    } else if (activeTask?.status === "failed") {
      setTaskActionState("error", activeTask.last_error || "任务失败");
    } else {
      setBadge($("activeTaskBadge"), `任务 #${state.taskId}`, "info");
    }
  }
  await refreshTaskJobs();
  updateActionAvailability();
}

async function register() {
  const payload = getLocalWorkspaceCredentials();
  const result = await api("/api/auth/register", { method: "POST", body: JSON.stringify(payload) });
  state.token = result.token;
  localStorage.setItem("boss_saas_token", state.token);
}

async function login() {
  const payload = getLocalWorkspaceCredentials();
  const result = await api("/api/auth/login", { method: "POST", body: JSON.stringify(payload) });
  state.token = result.token;
  localStorage.setItem("boss_saas_token", state.token);
}

async function enterLocalWorkspace() {
  if (state.token) {
    try {
      await api("/api/auth/me");
      return;
    } catch {
      state.token = "";
      localStorage.removeItem("boss_saas_token");
    }
  }
  try {
    await login();
  } catch (error) {
    if (!errorMessage(error).includes("Invalid email or password")) {
      throw error;
    }
    try {
      await register();
    } catch (registerError) {
      if (!errorMessage(registerError).includes("Email already registered")) {
        throw registerError;
      }
      resetLocalWorkspaceCredentials();
      await register();
    }
  }
}

function notifyProfileWarning(result) {
  if (result?.profile_warning) {
    toast("AI 画像不可用，已使用规则画像，可继续创建任务");
  }
}

async function gatewayLogin() {
  setLoginError("");
  const email = $("gatewayEmail").value.trim();
  const password = $("gatewayPassword").value;
  // 本地演示用的前端门禁：账号口令存 localStorage，可自行修改。
  // 这不是真正的鉴权——公网部署必须由后端做认证（见 README「已知限制」）。
  const expectedUser = localStorage.getItem("boss_saas_user") || "admin";
  const expectedPass = localStorage.getItem("boss_saas_pass") || "admin";
  if (email !== expectedUser || password !== expectedPass) {
    setLoginError("账号或密码错误");
    throw new Error("账号或密码错误");
  }
  resetActiveState();
  state.gatewayAuthed = true;
  syncShellVisibility();
  try {
    await enterLocalWorkspace();
  } catch (error) {
    state.gatewayAuthed = false;
    syncShellVisibility();
    setLoginError(`登录失败：${errorMessage(error)}`);
    throw new Error(`工作台初始化失败：${errorMessage(error)}`);
  }
}

async function createResume() {
  try {
    let profileResult;
    let result;
    try {
      profileResult = await browserAgentMessage("boss-agent:profile-parse", { rawText: $("resumeText").value });
      result = await api("/api/resumes/text", {
        method: "POST",
        body: JSON.stringify({ raw_text: $("resumeText").value, file_type: "text" }),
      });
    } catch {
      try {
        profileResult = await browserAgentProfileParse($("resumeText").value);
        result = await api("/api/resumes/text", {
          method: "POST",
          body: JSON.stringify({ raw_text: $("resumeText").value, file_type: "text" }),
        });
      } catch {
        const fallback = await serverFallbackProfileParse($("resumeText").value);
        profileResult = fallback;
        result = fallback.resumeResult;
      }
    }
    state.resumeId = result.id;
    resetDownstreamState("未选择任务");
    applyProfileSuggestion(profileResult.profile_suggestion || result.profile_suggestion);
    notifyProfileWarning(result);
  } catch (error) {
    showProfileGenerationError(error);
    throw error;
  }
}

async function uploadResume() {
  const input = $("resumeFile");
  if (!input.files || !input.files[0]) throw new Error("请选择简历文件");
  const form = new FormData();
  form.append("file", input.files[0]);
  try {
    const result = await api("/api/resumes/upload", { method: "POST", body: form });
    state.resumeId = result.id;
    if (result.raw_text_preview) $("resumeText").value = result.raw_text_preview;
    let profileResult;
    try {
      profileResult = await browserAgentMessage("boss-agent:profile-parse", { rawText: result.raw_text_preview || $("resumeText").value });
    } catch {
      try {
        profileResult = await browserAgentProfileParse(result.raw_text_preview || $("resumeText").value);
      } catch {
        profileResult = { profile_suggestion: result.profile_suggestion };
      }
    }
    resetDownstreamState("未选择任务");
    applyProfileSuggestion(profileResult.profile_suggestion || result.profile_suggestion);
    notifyProfileWarning(result);
  } catch (error) {
    showProfileGenerationError(error);
    throw error;
  }
}

async function parseLatestResume() {
  if (!state.resumeId) throw new Error("请先保存或上传简历");
  try {
    const result = await api(`/api/resumes/${state.resumeId}/parse`, { method: "POST", body: "{}" });
    if (result.raw_text_preview) $("resumeText").value = result.raw_text_preview;
    let profileResult;
    try {
      profileResult = await browserAgentMessage("boss-agent:profile-parse", { rawText: result.raw_text_preview || $("resumeText").value });
    } catch {
      try {
        profileResult = await browserAgentProfileParse(result.raw_text_preview || $("resumeText").value);
      } catch {
        profileResult = { profile_suggestion: result.profile_suggestion };
      }
    }
    resetDownstreamState("未选择任务");
    applyProfileSuggestion(profileResult.profile_suggestion || result.profile_suggestion);
    notifyProfileWarning(result);
  } catch (error) {
    showProfileGenerationError(error);
    throw error;
  }
}

async function createProfile() {
  if (!state.profileReady || !state.profileSuggestion) {
    throw new Error("请先保存或上传简历并生成画像");
  }
  if (!state.resumeId) {
    throw new Error("请先保存或上传简历并生成画像");
  }
  const suggestion = state.profileSuggestion || {};
  const targetTitles = suggestion.target_titles?.length ? suggestion.target_titles : ["测试开发", "自动化测试"];
  const skills = suggestion.skills?.length ? suggestion.skills : ["接口测试", "自动化测试"];
  const payload = {
    resume_id: state.resumeId,
    name: suggestion.name || "候选人",
    target_titles: targetTitles,
    target_cities: splitCsv($("cityInput").value),
    years_experience: suggestion.years_experience || null,
    current_status: "在职看机会",
    arrival_time: "可沟通",
    skills,
  };
  const created = await api("/api/profiles", { method: "POST", body: JSON.stringify(payload) });
  state.profileId = created.id;
  await api(`/api/profiles/${state.profileId}/confirm`, { method: "POST", body: "{}" });
}

async function createAccount() {
  const created = await api("/api/boss-accounts", {
    method: "POST",
    body: JSON.stringify({ display_name: "BOSS扫码账号", login_status: "not_logged_in" }),
  });
  state.bossAccountId = created.id;
}

async function createTask() {
  if (!state.profileReady || !state.profileSuggestion) {
    throw new Error("请先生成画像，再生成投递任务");
  }
  if (!state.profileId) await createProfile();
  if (!state.bossAccountId) await createAccount();
  const result = await api("/api/delivery-tasks", {
    method: "POST",
    body: JSON.stringify({
      boss_account_id: state.bossAccountId,
      profile_id: state.profileId,
      mode: "confirm_apply",
      keywords: state.profileSuggestion?.target_titles?.length ? state.profileSuggestion.target_titles : ["测试开发", "自动化测试"],
      city: $("cityInput").value.trim(),
      target_apply_count: Number($("targetCount").value),
    }),
  });
  state.taskId = result.id;
  state.jobId = null;
  setBadge($("activeTaskBadge"), `任务 #${state.taskId}`, "info");
  updateActionAvailability();
}

async function requireTask() {
  if (!state.taskId) throw new Error("请先创建或选择任务");
}

async function requireProfile() {
  if (!state.profileReady || !state.profileId) throw new Error("请先生成画像，再继续操作");
}

async function requireAccount() {
  if (!state.bossAccountId) throw new Error("请先扫码登录 BOSS");
}

async function prepareLogin() {
  await requireProfile();
  await requireTask();
  if (!state.bossAccountId) await createAccount();
  await waitForLocalWorker(5000);
  $("prepareLoginBtn").classList.add("disabled");
  $("prepareLoginBtn").textContent = "等待本机登录";
  setBossLoginDialog({
    status: "local_confirmed",
    hint: "请在本机自动化浏览器窗口中完成 BOSS 登录。系统不会在公网页面生成或展示二维码。",
  });
  await api(`/api/boss-accounts/${state.bossAccountId}/login-session`, { method: "POST", body: "{}" });
  const localLogin = await localWorkerRequest("/boss-login-open", { method: "POST", body: "{}" });
  const loginUrl = localLogin.login_url || "https://www.zhipin.com/web/user/";
  setBossLoginDialog({
    title: "本机 BOSS 登录确认",
    status: "local_confirmed",
    loginUrl,
    hint: "已打开本机受控浏览器。请在那个自动化浏览器窗口中完成登录，然后点击确认；这里不会生成远程二维码。",
    showLocalActions: true,
  });
  const replyBox = $("replyBox");
  if (replyBox) {
    replyBox.innerHTML = [
      "本机 BOSS 登录确认已准备",
      "请在本机自动化浏览器窗口完成 BOSS 登录。",
      "注意：公网工作台不会生成或展示二维码。",
    ].join("<br>");
  }
  $("prepareLoginBtn").classList.remove("disabled");
  $("prepareLoginBtn").textContent = "已打开 BOSS 登录页";
  updateActionAvailability();
}

async function confirmLocalLogin() {
  await requireAccount();
  const localStatus = await localWorkerRequest("/boss-login-status");
  if (!localStatus.logged_in) {
    throw new Error("受控浏览器里的 BOSS 还没有登录成功，请先在那个自动化浏览器窗口完成扫码。");
  }
  const result = await api(`/api/boss-accounts/${state.bossAccountId}/local-login-confirm`, { method: "POST", body: "{}" });
  state.bossLoggedIn = ["logged_in", "local_confirmed"].includes(result.login_status);
  $("prepareLoginBtn").textContent = "已登录 BOSS";
  setBossLoginDialog({
    title: "本机 BOSS 登录已确认",
    status: "local_confirmed",
    hint: "已记录本机登录确认。启动任务将调用本机自动投递流程。",
  });
  window.setTimeout(closeBossLoginDialog, 1200);
  updateActionAvailability();
}

async function startTask() {
  await requireProfile();
  await requireTask();
  await requireAccount();
  state.taskRunning = true;
  setUiBusy(true);
  updateActionAvailability();
  setTaskActionState("loading", "任务执行中...");
  const loginStatus = await api(`/api/boss-accounts/${state.bossAccountId}/login-status`);
  state.bossLoggedIn = ["logged_in", "local_confirmed"].includes(loginStatus.login_status);
  if (!state.bossLoggedIn) {
    state.taskRunning = false;
    updateActionAvailability();
    setTaskActionState("error", "请先完成扫码登录");
    throw new Error("请先完成 BOSS 扫码登录，再启动任务");
  }
  const started = await api(`/api/delivery-tasks/${state.taskId}/start`, { method: "POST", body: "{}" });
  if (started.status === "waiting_client_worker") {
    let workerResult;
    try {
      workerResult = await runTaskWithLocalWorker(started.worker_payload || {});
      workerResult = await fillAppliedJobsFromLocalWorker(workerResult);
    } catch (error) {
      try {
        await browserAgentMessage("boss-agent:health", {}, { timeoutMs: 5000 });
        workerResult = await browserAgentMessage("boss-agent:run-task", {
          payload: {
            ...(started.worker_payload || {}),
            saas_base_url: window.location.origin,
            auth_token: state.token,
          },
        }, { timeoutMs: 10 * 60 * 1000 });
        workerResult = await fillAppliedJobsFromLocalWorker(workerResult);
      } catch {
        state.taskRunning = false;
        updateActionAvailability();
        setTaskActionState("error", `未检测到本机 worker。${LOCAL_WORKER_HELP}`);
        throw new Error(`本机 worker 不可用：${errorMessage(error)}`);
      }
    }
    if (workerResult && workerResult.raw) {
      await completeTaskFromLocalWorker(workerResult);
    }
    state.taskRunning = false;
    updateActionAvailability();
    const immediateAppliedJobs = normalizeAppliedJobs(workerResult.applied_jobs);
    if (immediateAppliedJobs.length) {
      renderJobs(immediateAppliedJobs);
    }
    await refreshAll();
    await refreshTaskJobs();
    if (workerResult.status === "completed") {
      const displayedApplied = Array.from($("jobsBody")?.querySelectorAll("tr") || []).filter((row) => !row.querySelector(".empty")).length;
      if (displayedApplied > 0) {
        setTaskActionState("success", `本地 Agent 执行完成，已投递 ${displayedApplied}`);
      } else {
        setTaskActionState("error", "本地 Agent 已完成，但宿主机没有新增 success 投递记录");
      }
      return;
    }
    if (workerResult.status === "no_match") {
      setTaskActionState("error", workerResult.message || "本地 Agent 执行完成，暂无符合条件岗位");
      return;
    }
    setTaskActionState("error", workerResult.message || "浏览器扩展 Agent 返回失败");
    return;
  }
  const task = await pollTaskCompletion(state.taskId);
  const progress = task.progress_json || {};
  await refreshTaskJobs();
  const displayedApplied = Array.from($("jobsBody")?.querySelectorAll("tr") || []).filter((row) => !row.querySelector(".empty")).length;
  const applied = Number.isFinite(displayedApplied) ? displayedApplied : Number(progress.applied || 0);
  state.taskRunning = false;
  updateActionAvailability();
  if (task.status === "completed") {
    setTaskActionState("success", applied > 0 ? `已完成，已投递 ${applied}` : "已完成");
    return;
  }
  if (task.status === "no_match") {
    const considered = Number(progress.considered || 0);
    const skipped = Number(progress.skipped || 0);
    const note = progress.last_note || `已检查 ${considered} 个岗位，跳过 ${skipped} 个，暂无符合画像的可投递岗位。`;
    setTaskActionState("error", note);
    return;
  }
  if (task.status === "cancelled") {
    setTaskActionState("error", "任务已取消");
    return;
  }
  if (task.status === "pending_local_execution") {
    const note = progress.last_note || "已进入待本机执行状态";
    setTaskActionState("pending", note);
    return;
  }
  setTaskActionState("error", "任务失败");
}

async function scanTask() {
  await requireTask();
  await api(`/api/delivery-tasks/${state.taskId}/scan`, {
    method: "POST",
    body: JSON.stringify({ dry_run: true }),
  });
}

async function realScanTask() {
  await requireTask();
  await api(`/api/delivery-tasks/${state.taskId}/scan`, {
    method: "POST",
    body: JSON.stringify({ dry_run: false }),
  });
}

async function matchLatestJob() {
  if (!state.jobId) throw new Error("请先扫描岗位");
  const result = await api(`/api/jobs/${state.jobId}/match`, { method: "POST", body: "{}" });
  toast(`评分 ${result.score}，决策 ${result.decision}`);
}

async function applyLatestJob() {
  if (!state.jobId) throw new Error("请先扫描岗位");
  const result = await api(`/api/jobs/${state.jobId}/confirm-apply`, { method: "POST", body: "{}" });
  $("replyBox").textContent = `投递记录：${result.status}\n${result.greeting_text || ""}`;
}

async function createThread() {
  await requireAccount();
  const result = await api("/api/messages/threads", {
    method: "POST",
    body: JSON.stringify({
      boss_account_id: state.bossAccountId,
      job_snapshot_id: state.jobId,
      company: "SaaS Worker Dry Run",
      hr_name: $("hrName").value.trim(),
      job_title: "测试开发工程师",
    }),
  });
  state.threadId = result.id;
}

async function appendMessage() {
  if (!state.threadId) await createThread();
  await api(`/api/messages/threads/${state.threadId}/messages`, {
    method: "POST",
    body: JSON.stringify({ sender_type: "hr", message_text: $("hrMessage").value }),
  });
}

async function generateReply() {
  if (!state.threadId) await appendMessage();
  const result = await api(`/api/messages/threads/${state.threadId}/reply-suggestions`, { method: "POST", body: "{}" });
  $("replyBox").textContent = [
    `意图：${result.intent}`,
    `风险：${result.risk_level}`,
    `策略：${result.send_policy}`,
    `状态：${result.status}`,
    "",
    result.suggested_text || "(安全过滤后为空)",
  ].join("\n");
}

function bind() {
  on("quickLocalBtn", "click", () => safeRun("进入本地工作台", async () => {
    await enterLocalWorkspace();
    state.gatewayAuthed = true;
    syncShellVisibility();
  }));
  on("registerBtn", "click", () => safeRun("注册", register));
  on("loginBtn", "click", () => safeRun("登录", login));
  on("logoutBtn", "click", () => {
    state.token = "";
    state.gatewayAuthed = false;
    localStorage.removeItem("boss_saas_token");
    resetActiveState();
    setBadge($("userStatus"), "admin", "info");
    syncShellVisibility();
    toast("已退出");
  });
  on("refreshBtn", "click", () => safeRun("刷新", async () => {}));
  on("saveAgentConfigBtn", "click", () => safeRun("保存本地 Agent 配置", saveLocalAgentConfig));
  on("checkAgentBtn", "click", () => safeRun("检测本地 Agent", checkLocalAgent));
  on("agentConfigBtn", "click", openAgentConfigDialog);
  on("agentConfigClose", "click", closeAgentConfigDialog);
  on("reloadTasksBtn", "click", () => safeRun("刷新任务", async () => {}));
  on("createResumeBtn", "click", () => safeRun("保存简历", createResume));
  on("uploadResumeBtn", "click", () => safeRun("上传解析简历", uploadResume));
  on("parseResumeBtn", "click", () => safeRun("重解析简历", parseLatestResume));
  on("createTaskBtn", "click", () => safeRun("创建任务", createTask));
  on("prepareLoginBtn", "click", (event) => {
    if ($("prepareLoginBtn")?.getAttribute("aria-disabled") === "true") {
      event.preventDefault();
      toast(state.profileReady ? "请先生成投递任务" : "请先生成画像");
      return;
    }
    event.preventDefault();
    safeRun("准备扫码会话", prepareLogin);
  });
  on("startTaskBtn", "click", () => safeRun("启动任务", startTask));
  on("scanBtn", "click", () => safeRun("dry-run 扫描", scanTask));
  on("realScanBtn", "click", () => safeRun("真实扫描", realScanTask));
  on("matchBtn", "click", () => safeRun("岗位评分", matchLatestJob));
  on("applyBtn", "click", () => safeRun("生成投递记录", applyLatestJob));
  on("cancelBtn", "click", () => safeRun("取消任务", async () => {
    if (!state.taskRunning) throw new Error("当前没有运行中的任务");
    await requireTask();
    await api(`/api/delivery-tasks/${state.taskId}/cancel`, { method: "POST", body: "{}" });
    state.taskRunning = false;
    setTaskActionState("error", "任务已取消");
    updateActionAvailability();
  }));
  on("gatewayLoginBtn", "click", () => safeRun("登录", gatewayLogin));
  on("registerHintBtn", "click", () => toast("本版本暂不开放注册。"));
  on("bossLoginDialogClose", "click", closeBossLoginDialog);
  on("bossLocalLoginConfirm", "click", () => safeRun("确认本机 BOSS 登录", confirmLocalLogin));
}

syncShellVisibility();
bind();
refreshAll();
loadLocalAgentConfig().catch(() => {});
