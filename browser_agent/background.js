const CONFIG_KEY = "boss_browser_agent_config";

async function getConfig() {
  const stored = await chrome.storage.local.get(CONFIG_KEY);
  return stored[CONFIG_KEY] || {};
}

async function setConfig(config) {
  await chrome.storage.local.set({ [CONFIG_KEY]: config });
  return { status: "ok" };
}

async function callOpenAICompatible(prompt, config) {
  const baseUrl = String(config.base_url || "").replace(/\/$/, "");
  const apiKey = String(config.api_key || "");
  const model = String(config.model || "");
  if (!baseUrl || !apiKey || !model) {
    throw new Error("浏览器 Agent 未配置 API 地址、API Key 或模型名");
  }
  const response = await fetch(`${baseUrl}/chat/completions`, {
    method: "POST",
    headers: {
      "Content-Type": "application/json",
      Authorization: `Bearer ${apiKey}`,
    },
    body: JSON.stringify({
      model,
      messages: [
        { role: "system", content: "You are a precise JSON-only extraction assistant." },
        { role: "user", content: prompt },
      ],
      temperature: 0.2,
    }),
  });
  const payload = await response.json();
  if (!response.ok) {
    const detail = payload?.error?.message || JSON.stringify(payload);
    throw new Error(`模型调用失败：${detail}`);
  }
  const content = payload?.choices?.[0]?.message?.content;
  if (!content) throw new Error("模型返回为空");
  return String(content);
}

function fallbackProfile(rawText) {
  const text = String(rawText || "").replace(/\s+/g, " ").trim();
  return {
    name: "候选人",
    target_titles: text.includes("测试负责人") ? ["测试负责人", "测试开发工程师"] : ["测试开发工程师", "质量工程师"],
    skills: ["Python", "Selenium", "Requests", "MySQL"],
    years_experience: 5,
    summary: "5年测试开发经验，熟悉自动化、接口与数据库验证。",
    source: "browser_agent_rule",
  };
}

async function parseProfile(rawText) {
  const config = await getConfig();
  const prompt = [
    "从简历中提取画像，只输出JSON。",
    "字段: name,target_titles,skills,years_experience,summary。",
    "target_titles最多4个，skills最多10个，summary最多60字。",
    `简历:${String(rawText || "").slice(0, 5000)}`,
  ].join("");
  const fallback = fallbackProfile(rawText);
  const content = await callOpenAICompatible(prompt, config);
  const match = content.match(/\{[\s\S]*\}/);
  const parsed = JSON.parse(match ? match[0] : content);
  return {
    profile_suggestion: {
      name: parsed.name || fallback.name,
      target_titles: Array.isArray(parsed.target_titles) ? parsed.target_titles.slice(0, 4) : fallback.target_titles,
      skills: Array.isArray(parsed.skills) ? parsed.skills.slice(0, 10) : fallback.skills,
      years_experience: parsed.years_experience ?? fallback.years_experience,
      summary: parsed.summary || fallback.summary,
      source: "browser_agent",
    },
  };
}

function sleep(ms) {
  return new Promise((resolve) => setTimeout(resolve, ms));
}

async function findBossTab() {
  const tabs = await chrome.tabs.query({ url: ["https://www.zhipin.com/*", "https://*.zhipin.com/*"] });
  const activeTab = tabs.find((tab) => tab.active) || tabs[0];
  return activeTab || null;
}

async function ensureBossTab() {
  const existing = await findBossTab();
  if (existing?.id) return existing;
  return await chrome.tabs.create({ url: "https://www.zhipin.com/web/geek/job", active: true });
}

async function waitForTabComplete(tabId, timeoutMs = 15000) {
  const start = Date.now();
  while (Date.now() - start < timeoutMs) {
    const tab = await chrome.tabs.get(tabId);
    if (tab.status === "complete") return tab;
    await sleep(500);
  }
  return await chrome.tabs.get(tabId);
}

async function sendTaskHeartbeat(payload, progress, note) {
  if (!payload?.saas_base_url || !payload?.auth_token || !payload?.task_id) return null;
  const response = await fetch(`${payload.saas_base_url}/api/delivery-tasks/${payload.task_id}/heartbeat`, {
    method: "POST",
    headers: {
      "Content-Type": "application/json",
      Authorization: `Bearer ${payload.auth_token}`,
    },
    body: JSON.stringify({
      worker_id: "browser-agent",
      note,
      progress,
    }),
  });
  if (!response.ok) return null;
  return response.json();
}

async function completeTask(payload, status, progress, message, appliedJobs = []) {
  if (!payload?.saas_base_url || !payload?.auth_token || !payload?.task_id) {
    return { status, applied: appliedJobs.length, considered: progress?.considered || 0, message, applied_jobs: appliedJobs };
  }
  const response = await fetch(`${payload.saas_base_url}/api/delivery-tasks/${payload.task_id}/agent-complete`, {
    method: "POST",
    headers: {
      "Content-Type": "application/json",
      Authorization: `Bearer ${payload.auth_token}`,
    },
    body: JSON.stringify({
      status,
      worker_id: "browser-agent",
      message,
      progress,
      applied_jobs: appliedJobs,
    }),
  });
  if (!response.ok) {
    let detail = await response.text();
    try {
      detail = JSON.parse(detail)?.detail || detail;
    } catch {}
    throw new Error(`Agent 结果回传失败：${detail}`);
  }
  return response.json();
}

async function ensureBossPageReady(tabId) {
  await chrome.tabs.sendMessage(tabId, { type: "boss-agent:ensure-page-ready" });
}

async function runTask(payload) {
  const tab = await ensureBossTab();
  await waitForTabComplete(tab.id);
  try {
    await ensureBossPageReady(tab.id);
  } catch {
    await chrome.tabs.reload(tab.id);
    await waitForTabComplete(tab.id);
    await ensureBossPageReady(tab.id);
  }
  await sendTaskHeartbeat(payload, { stage: "browser_agent_started", scanned: 0, applied: 0 }, "浏览器扩展 Agent 已接管 BOSS 页面");
  const search = payload?.config_override?.search || {};
  const limits = payload?.config_override?.limits || {};
  const keywords = Array.isArray(search.keywords) && search.keywords.length ? search.keywords : ["测试开发"];
  const city = search.city_code || "101280600";
  const targetCount = Math.max(1, Math.min(Number(payload?.target_count || limits.daily_max || 1), 5));
  const candidateBudget = Math.max(1, Math.min(Number(payload?.candidate_budget || 20), 50));
  const appliedJobs = [];
  let scanned = 0;
  let skipped = 0;
  let stopMessage = "";

  for (const keyword of keywords) {
    const searchUrl = `https://www.zhipin.com/web/geek/job?query=${encodeURIComponent(String(keyword || "测试开发"))}&city=${city}`;
    await chrome.tabs.update(tab.id, { url: searchUrl, active: true });
    await waitForTabComplete(tab.id);
    await sleep(1500);
    const scan = await chrome.tabs.sendMessage(tab.id, { type: "boss-agent:scan-search", payload });
    const jobs = scan.jobs || [];
    await sendTaskHeartbeat(payload, { stage: "browser_agent_scanning", keyword, scanned, applied: appliedJobs.length }, `已扫描关键词：${keyword}`);
    for (const job of jobs) {
      if (scanned >= candidateBudget || appliedJobs.length >= targetCount) break;
      scanned += 1;
      await chrome.tabs.update(tab.id, { url: job.url, active: true });
      await waitForTabComplete(tab.id);
      await sleep(1500);
      const applyResult = await chrome.tabs.sendMessage(tab.id, { type: "boss-agent:apply-current-job", job });
      if (applyResult.status === "applied") {
        appliedJobs.push({
          title: job.title,
          company: job.company,
          salary_text: job.salary_text,
          city: job.city,
          chat_message: "浏览器扩展 Agent 已点击沟通",
        });
      } else if (applyResult.status === "limit") {
        stopMessage = "BOSS 今日沟通上限已达，已停止继续执行。";
        break;
      } else {
        skipped += 1;
      }
      await sendTaskHeartbeat(
        payload,
        { stage: "browser_agent_applying", scanned, applied: appliedJobs.length, skipped },
        `已处理 ${scanned} 个岗位，已点击沟通 ${appliedJobs.length} 个`,
      );
      await sleep(1000);
    }
    if (stopMessage || scanned >= candidateBudget || appliedJobs.length >= targetCount) break;
  }

  const result = appliedJobs.length
    ? {
        status: "completed",
        applied: appliedJobs.length,
        scanned,
        considered: scanned,
        skipped,
        applied_jobs: appliedJobs,
        message: stopMessage || `浏览器扩展 Agent 执行完成，已点击沟通 ${appliedJobs.length} 个岗位。`,
      }
    : {
        status: "no_match",
        applied: 0,
        scanned,
        considered: scanned,
        skipped,
        applied_jobs: [],
        message: stopMessage || (scanned ? `已扫描 ${scanned} 个岗位，暂无可点击沟通的岗位。` : "未扫描到岗位，请确认 BOSS 页面登录状态和搜索条件。"),
      };
  const status = result.status === "completed" ? "completed" : result.status === "no_match" ? "no_match" : "failed";
  await completeTask(
    payload,
    status,
    {
      stage: `browser_agent_${status}`,
      scanned: result.scanned || 0,
      considered: result.considered || result.scanned || 0,
      applied: result.applied || 0,
      skipped: result.skipped || 0,
      last_note: result.message || "",
    },
    result.message || "",
    result.applied_jobs || [],
  );
  return result;
}

chrome.runtime.onMessage.addListener((message, _sender, sendResponse) => {
  (async () => {
    if (message?.type === "boss-agent:get-config") {
      sendResponse(await getConfig());
      return;
    }
    if (message?.type === "boss-agent:set-config") {
      sendResponse(await setConfig(message.payload || {}));
      return;
    }
    if (message?.type === "boss-agent:profile-parse") {
      sendResponse(await parseProfile(message.rawText || ""));
      return;
    }
    if (message?.type === "boss-agent:run-task") {
      sendResponse(await runTask(message.payload || {}));
      return;
    }
    if (message?.type === "boss-agent:health") {
      const config = await getConfig();
      sendResponse({
        status: "ok",
        scope: "browser-extension-agent",
        config_ready: Boolean(config.base_url && config.api_key && config.model),
        model: config.model || "",
      });
      return;
    }
    sendResponse({ error: "unknown_message_type" });
  })().catch((error) => sendResponse({ error: error?.message || String(error) }));
  return true;
});
