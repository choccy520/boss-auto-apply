(function () {
  const SOURCE = "boss-saas-web";
  const BOSS_CITY_SHENZHEN = "101280600";

  function sleep(ms) {
    return new Promise((resolve) => setTimeout(resolve, ms));
  }

  function absoluteBossUrl(url) {
    if (!url) return "";
    if (url.startsWith("http")) return url;
    return new URL(url, "https://www.zhipin.com").toString();
  }

  function readText(root, selectors) {
    for (const selector of selectors) {
      const el = root.querySelector(selector);
      const text = el?.innerText?.trim();
      if (text) return text;
    }
    return "";
  }

  function getSearchConfig(payload) {
    const search = payload?.config_override?.search || {};
    const limits = payload?.config_override?.limits || {};
    const keywords = Array.isArray(search.keywords) && search.keywords.length ? search.keywords : ["测试开发"];
    return {
      keywords: keywords.map((item) => String(item || "").trim()).filter(Boolean),
      city: search.city_code || BOSS_CITY_SHENZHEN,
      targetCount: Math.max(1, Math.min(Number(payload?.target_count || limits.daily_max || 1), 5)),
      candidateBudget: Math.max(1, Math.min(Number(payload?.candidate_budget || 20), 50)),
    };
  }

  function ensureBossPageReady() {
    if (!location.hostname.includes("zhipin.com")) {
      throw new Error("当前标签页不是 BOSS 页面");
    }
    return { status: "ok", url: location.href, title: document.title };
  }

  function isLoginRequired() {
    const text = document.body?.innerText || "";
    return /登录|扫码|验证码/.test(text) && /BOSS直聘|zhipin/i.test(document.title + text);
  }

  async function waitForJobCards(timeoutMs = 12000) {
    const start = Date.now();
    while (Date.now() - start < timeoutMs) {
      const cards = collectJobCards();
      if (cards.length) return cards;
      if (isLoginRequired()) throw new Error("BOSS 页面需要登录，请先在当前浏览器完成登录。");
      await sleep(500);
    }
    return collectJobCards();
  }

  function collectJobCards() {
    const linkCandidates = Array.from(document.querySelectorAll("a.job-name, a[href*='/job_detail/'], a[href*='job_detail']"));
    const seen = new Set();
    const jobs = [];
    for (const link of linkCandidates) {
      const href = absoluteBossUrl(link.getAttribute("href") || "");
      const title = (link.innerText || link.textContent || "").trim();
      if (!href || !title || seen.has(href)) continue;
      seen.add(href);
      const card = link.closest("li, .job-card-wrap, .card-area, [class*='job-card']") || link.parentElement || document;
      jobs.push({
        title,
        url: href,
        company: readText(card, [".boss-name", ".company-name", "[class*='company-name']", "[class*='boss-name']"]),
        salary_text: readText(card, [".job-salary", "[class*='salary']"]),
        city: readText(card, [".company-location", "[class*='location']"]),
      });
    }
    return jobs;
  }

  function visibleElement(el) {
    if (!el) return false;
    const rect = el.getBoundingClientRect();
    const style = window.getComputedStyle(el);
    return rect.width > 0 && rect.height > 0 && style.visibility !== "hidden" && style.display !== "none";
  }

  function findCommunicationButton() {
    const candidates = Array.from(document.querySelectorAll("button, a, span, div"))
      .filter(visibleElement)
      .filter((el) => /立即沟通|打招呼|沟通|继续沟通/.test((el.innerText || el.textContent || "").trim()));
    const already = candidates.find((el) => /继续沟通|已沟通/.test((el.innerText || el.textContent || "").trim()));
    if (already) return "already_chatted";
    return candidates.find((el) => /立即沟通|打招呼|沟通/.test((el.innerText || el.textContent || "").trim())) || null;
  }

  async function applyCurrentJob(job) {
    if (isLoginRequired()) throw new Error("BOSS 页面需要登录，请先在当前浏览器完成登录。");
    const button = findCommunicationButton();
    if (button === "already_chatted") return { status: "skipped", reason: "already_chatted", job };
    if (!button) return { status: "skipped", reason: "no_communication_button", job };
    button.click();
    await sleep(2500);
    const text = document.body?.innerText || "";
    if (/无法进行沟通|明天再来|休息一下|150位BOSS/.test(text)) {
      return { status: "limit", reason: "daily_limit", job };
    }
    return { status: "applied", reason: "communication_clicked", job };
  }

  async function scanSearch() {
    ensureBossPageReady();
    const jobs = await waitForJobCards();
    return { status: "ok", jobs };
  }

  async function runTask(payload) {
    ensureBossPageReady();
    return {
      status: "failed",
      applied: 0,
      message: "当前扩展版本由 background 统一调度任务，请刷新工作台后重试。",
    };
  }

  window.addEventListener("message", (event) => {
    if (event.source !== window) return;
    const data = event.data;
    if (!data || data.source !== SOURCE || !data.requestId || !data.type) return;
    chrome.runtime.sendMessage(data, (response) => {
      window.postMessage(
        {
          source: "boss-browser-agent",
          requestId: data.requestId,
          ok: !response?.error,
          payload: response,
        },
        "*",
      );
    });
  });

  chrome.runtime.onMessage.addListener((message, _sender, sendResponse) => {
    (async () => {
      if (message?.type === "boss-agent:ensure-page-ready") {
        sendResponse(ensureBossPageReady());
        return;
      }
      if (message?.type === "boss-agent:run-task") {
        sendResponse(await runTask(message.payload || {}));
        return;
      }
      if (message?.type === "boss-agent:scan-search") {
        sendResponse(await scanSearch(message.payload || {}));
        return;
      }
      if (message?.type === "boss-agent:apply-current-job") {
        sendResponse(await applyCurrentJob(message.job || {}));
        return;
      }
      sendResponse({ error: "unknown_content_message" });
    })().catch((error) => sendResponse({ error: error?.message || String(error) }));
    return true;
  });
})();
