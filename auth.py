from __future__ import annotations

"""
登录 & Cookie管理
- 首次: 打开BOSS直聘登录页，用户手动扫码，保存Cookie
- 后续: 自动加载Cookie，检测有效性
"""
import json
import os
import socket
import subprocess
import threading
import time
from pathlib import Path
from DrissionPage import ChromiumPage, ChromiumOptions


class BossAuth:
    _SHARED = {}
    _SHARED_LOCK = threading.Lock()
    COOKIE_FILE = "cookies.json"
    BASE_URL = "https://www.zhipin.com"
    LOGIN_URL = "https://www.zhipin.com/web/user/?ka=header-login"
    CHAT_URL = os.environ.get("BOSS_CHAT_URL", "https://www.zhipin.com/web/geek/chat")
    LOGGED_IN_SELECTORS = (
        ".user-nav",
        ".nav-figure",
        ".job-list",
        ".job-card-wrapper",
        ".job-card-body",
        ".search-job-result",
        ".chat-conversation",
        ".chat-content-wrap",
        ".chat-message",
        ".chat-record",
        ".message-controls",
        ".friend-list",
        ".friend-content",
        ".friend-content-warp",
        ".chat-no-data",
        ".rec-job-list",
    )
    NEGATIVE_LOGIN_MARKERS = (
        "扫码登录",
        "密码登录",
        "验证码",
        "安全验证",
        "请完成验证",
        "登录后",
        "登录/注册",
        "登录注册后",
        "我要找工作 我要招聘",
    )
    BROWSER_PATH_HINT = (
        "请安装 Google Chrome，或设置环境变量 BOSS_CHROME_PATH 指向 chrome.exe/msedge.exe。"
    )
    # 每个 profile 固定一个调试端口：不同账号的浏览器不能共用同一个端口，
    # 否则会 attach 到别人的浏览器上（表现为「登录态无效」）。
    PORT_MAP = {
        "chrome_profile_fengshen": 9333,
        "chrome_profile_sunny": 9334,
    }

    def __init__(self, data_dir: Path, *, profile_name: str | None = None, debug_port: int | None = None):
        self.data_dir = data_dir
        self.profile_name = (profile_name or os.environ.get("BOSS_PROFILE_NAME", "chrome_profile_fengshen")).strip() or "chrome_profile_fengshen"
        env_managed_profile = os.environ.get("BOSS_MANAGED_PROFILE_NAME", "").strip()
        managed_profile_name = env_managed_profile if profile_name is None and env_managed_profile else f"{self.profile_name}_managed"
        self.profile_path = data_dir / managed_profile_name
        cookie_name = self.COOKIE_FILE if self.profile_name == "chrome_profile" else f"cookies.{self.profile_name}.json"
        self.cookie_path = data_dir / cookie_name
        self.debug_port = debug_port
        self._chrome_process = None
        self.page = None
        self._last_alert_text = ""
        self._init_browser_with_recovery()

    @classmethod
    def get_shared(cls, data_dir: Path, *, profile_name: str | None = None, debug_port: int | None = None):
        key = (str(Path(data_dir).resolve()), profile_name or "", debug_port or 0)
        with cls._SHARED_LOCK:
            inst = cls._SHARED.get(key)
            if inst is not None and inst._is_browser_alive():
                return inst
            inst = cls(Path(data_dir), profile_name=profile_name, debug_port=debug_port)
            cls._SHARED[key] = inst
            return inst

    def _is_browser_alive(self) -> bool:
        """轻量健康检测：能拿到 url 就算活。"""
        try:
            _ = self.page.url
            return True
        except Exception:
            return False

    def _kill_stale_chrome(self):
        """清理残留 Chrome 进程（Windows 侧）。仅在 attach 失败时调用。"""
        import subprocess
        try:
            # 只杀我们启动的那个 user-data-dir 对应的进程不可靠，
            # 保守做法：只 kill 不影响用户主 Chrome 的边缘进程——跳过这步，
            # 改为换一个新的 user-data-dir。
            pass
        except Exception:
            pass

    def _init_browser_with_recovery(self, max_retry: int = 2):
        last_err = None
        for attempt in range(max_retry + 1):
            try:
                self._init_browser(port_offset=attempt)
                # 立刻做一次健康检测
                if self._is_browser_alive():
                    return
                raise RuntimeError("browser init returned half-dead page")
            except Exception as e:
                last_err = e
                print(f"  ⚠ 浏览器初始化失败 (attempt {attempt+1}/{max_retry+1}): {e}")
                self.page = None
                time.sleep(2)
        raise RuntimeError(f"无法初始化浏览器: {last_err}")

    def _init_browser(self, *, port_offset: int = 0):
        """初始化浏览器（使用Windows Chrome）"""
        co = ChromiumOptions()
        chrome_path = self._resolve_chrome_path()
        co.set_browser_path(chrome_path)
        # 反检测设置
        co.set_argument("--disable-blink-features=AutomationControlled")
        co.set_argument("--no-first-run")
        co.set_argument("--no-default-browser-check")
        # 用户数据目录（持久化登录态）。BOSS 对浏览器身份比较敏感，允许按任务隔离 profile。
        base_port = self._resolve_debug_port()
        port = base_port + port_offset
        profile_path = self.profile_path
        if port_offset:
            profile_path = self.profile_path.with_name(f"{self.profile_path.name}_retry_{port}")
        user_data = str(profile_path)
        co.set_user_data_path(user_data)
        co.set_argument("--remote-debugging-address=127.0.0.1")
        print(f" Chrome debug port: {port}")
        print(f" Chrome profile: {user_data}")
        # 端口可能被别的 profile 占用，实际端口以 _ensure_chrome_process 的返回为准
        port = self._ensure_chrome_process(chrome_path, user_data, port)
        co.set_local_port(port)
        co.set_argument(f"--remote-debugging-port={port}")
        self.page = ChromiumPage(co)

    def _resolve_chrome_path(self) -> str:
        candidates = self._browser_path_candidates()
        for candidate in candidates:
            if candidate and os.path.exists(candidate):
                return candidate
        checked = "\n  ".join(candidate for candidate in candidates if candidate)
        raise FileNotFoundError(
            f"找不到 Chrome/Edge 浏览器程序。{self.BROWSER_PATH_HINT} 已检查:\n  "
            f"{checked}"
        )

    @classmethod
    def find_browser_path(cls) -> str:
        for candidate in cls._browser_path_candidates():
            if candidate and os.path.exists(candidate):
                return candidate
        raise FileNotFoundError(cls.BROWSER_PATH_HINT)

    @staticmethod
    def _browser_path_candidates() -> list[str]:
        env_path = os.environ.get("BOSS_CHROME_PATH", "").strip().strip('"')
        local_app_data = os.environ.get("LOCALAPPDATA", "").strip()
        program_files = os.environ.get("ProgramFiles", r"C:\Program Files").strip()
        program_files_x86 = os.environ.get("ProgramFiles(x86)", r"C:\Program Files (x86)").strip()
        return [
            env_path,
            r"/Applications/Google Chrome.app/Contents/MacOS/Google Chrome",
            r"/Applications/Chromium.app/Contents/MacOS/Chromium",
            str(Path(program_files) / "Google" / "Chrome" / "Application" / "chrome.exe"),
            str(Path(program_files_x86) / "Google" / "Chrome" / "Application" / "chrome.exe"),
            str(Path(local_app_data) / "Google" / "Chrome" / "Application" / "chrome.exe") if local_app_data else "",
            str(Path(program_files) / "Microsoft" / "Edge" / "Application" / "msedge.exe"),
            str(Path(program_files_x86) / "Microsoft" / "Edge" / "Application" / "msedge.exe"),
            str(Path(local_app_data) / "Microsoft" / "Edge" / "Application" / "msedge.exe") if local_app_data else "",
            r"/mnt/c/Program Files/Google/Chrome/Application/chrome.exe",
            r"/mnt/c/Program Files (x86)/Google/Chrome/Application/chrome.exe",
            r"/mnt/c/Program Files/Microsoft/Edge/Application/msedge.exe",
            r"/mnt/c/Program Files (x86)/Microsoft/Edge/Application/msedge.exe",
        ]

    def _resolve_debug_port(self) -> int:
        if self.debug_port:
            return int(self.debug_port)
        raw = os.environ.get("BOSS_CHROME_PORT", "").strip()
        if raw:
            return int(raw)
        # Use a dedicated automation port so we don't attach to the user's ordinary Chrome on 9222.
        # 2026-12-24：不同 profile 必须用不同端口——之前 fengshen 与 sunny 都落在 9333，
        # 端口开着时 auth.py 会直接复用那个浏览器，于是 sunny 流程连到 fengshen 的账号上，
        # 看到未登录 → 误报「登录态无效」。
        preferred = self.PORT_MAP.get(self.profile_name)
        if preferred is None:
            preferred = 9334 if self.profile_name == "chrome_profile_java_agent" else 9333
        return preferred

    def _is_port_open(self, port: int) -> bool:
        try:
            with socket.create_connection(("127.0.0.1", int(port)), timeout=0.5):
                return True
        except OSError:
            return False

    def _port_owned_by_profile(self, port: int, user_data: str) -> bool:
        """确认该调试端口上的 Chrome 用的就是我们的 user-data-dir。

        端口开着只说明「有 Chrome」，不代表「是我们的那个 Chrome」。
        查不到持有端口的进程时按放行处理（与原行为一致）。
        """
        try:
            import subprocess
            # 注意：lsof 的端口过滤必须写成 -i:PORT 或 -iTCP:PORT，
            # 写成 -i PORT 会匹配不到任何进程（2026-12-24 实测踩过）。
            out = subprocess.run(["lsof", "-t", f"-iTCP:{int(port)}"], capture_output=True,
                                 text=True, timeout=5).stdout
            pids = [p.strip() for p in out.split() if p.strip()]
            if not pids:
                return True
            for pid in pids:
                cmd = subprocess.run(["ps", "-p", pid, "-o", "command="], capture_output=True,
                                     text=True, timeout=5).stdout
                if user_data in cmd:
                    return True
            return False
        except Exception:
            return True

    def _ensure_chrome_process(self, chrome_path: str, user_data: str, port: int) -> int:
        """Start the controlled Chrome explicitly before DrissionPage attaches.

        返回实际使用的调试端口：若该端口被**其他 profile** 的 Chrome 占用，
        顺延到下一个空闲端口（沿用同一个 user-data-dir，不新建 profile）。
        """
        if self._is_port_open(port):
            if self._port_owned_by_profile(port, user_data):
                return port
            for cand in range(port + 1, port + 6):
                if not self._is_port_open(cand):
                    port = cand
                    break
            else:
                raise RuntimeError(
                    f"调试端口 {port}~{port+4} 都被其他 Chrome 占用，无法启动受控实例")
            if self._is_port_open(port):
                return port
        Path(user_data).mkdir(parents=True, exist_ok=True)
        args = [
            chrome_path,
            f"--remote-debugging-port={port}",
            "--remote-debugging-address=127.0.0.1",
            f"--user-data-dir={user_data}",
            "--no-first-run",
            "--no-default-browser-check",
            "--disable-blink-features=AutomationControlled",
            self.LOGIN_URL,
        ]
        self._chrome_process = subprocess.Popen(args, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        # 2026-12-24：原先只等 8 秒。1.7GB profile 冷启动要 15-20 秒，
        # 超时后 ChromiumPage 会连上还没启动完的浏览器 → PageDisconnectedError。
        deadline = time.time() + 30
        while time.time() < deadline:
            if self._is_port_open(port):
                # 端口已开但浏览器可能还在初始化，稍等一下再 attach，避免半死连接
                time.sleep(1.0)
                return port
            time.sleep(0.2)
        raise RuntimeError(f"controlled Chrome did not open debug port {port} (waited 30s)")

    def login(self):
        """打开登录页，等待用户扫码。
        2026-12-14 改进：等待 45 分钟（原120秒），二维码每 2 分钟自动刷新，
        避免错过 2 分钟扫码窗口导致当日投递作废。
        """
        print(" 正在打开BOSS直聘登录页...")
        self.page.get(self.LOGIN_URL)

        print(" 请用BOSS直聘APP扫码登录...")
        print("   （等待登录完成，最长45分钟；二维码每2分钟自动刷新，随时可扫）")

        WAIT_MINUTES = int(os.environ.get("BOSS_LOGIN_WAIT_MINUTES", "45") or "45")
        REFRESH_INTERVAL = 120  # 每2分钟刷新一次二维码
        deadline = time.time() + WAIT_MINUTES * 60
        last_refresh = time.time()

        while time.time() < deadline:
            time.sleep(3)
            if self._is_logged_in_page():
                print(" 登录成功!")
                self._save_cookies()
                return True
            # 二维码过期前主动刷新登录页
            if time.time() - last_refresh >= REFRESH_INTERVAL:
                try:
                    self.page.get(self.LOGIN_URL)
                    remaining = int((deadline - time.time()) / 60)
                    print(f"   已刷新二维码，剩余等待 {remaining} 分钟...")
                except Exception:
                    pass
                last_refresh = time.time()

        print(" 登录等待超时（45分钟），请重试")
        return False

    def check_login(self) -> bool:
        """检查登录状态"""
        # 优先信任持久化 Chrome profile。旧 cookies.json 可能过期，启动时先注入会干扰当前会话。
        self._dismiss_pending_alert()
        if self._is_logged_in_page():
            print(" Current BOSS page is logged in")
            self._save_cookies()
            return True

        self._safe_get(self.CHAT_URL)
        time.sleep(3)
        self._dismiss_pending_alert()

        if self._is_logged_in_page():
            print(" Chrome profile valid, logged in")
            self._save_cookies()
            return True

        # 旧 cookies 回灌可能把刚扫码的新登录态污染回失效态；默认关闭，仅排障时手动开启。
        if os.environ.get("BOSS_COOKIE_FALLBACK", "0") == "1" and self._load_cookies():
            self._dismiss_pending_alert()
            self._safe_get(self.CHAT_URL)
            time.sleep(3)
            self._dismiss_pending_alert()
            if self._is_logged_in_page():
                print(" Cookie valid, logged in")
                self._save_cookies()
                return True
        elif self.cookie_path.exists():
            print(" Skip cookies fallback (set BOSS_COOKIE_FALLBACK=1 to enable)")

        # Check if redirected to login page
        if "login" in self.page.url.lower() or "web/user" in self.page.url:
            print(" Cookie expired")
            return False

        return False

    def check_current_page_login(self) -> bool:
        """检查当前页是否已登录，不主动跳转页面。"""
        self._dismiss_pending_alert()
        if self._is_logged_in_page():
            print(" Current BOSS page is logged in")
            self._save_cookies()
            return True
        return False

    def recover_chat_page(self) -> bool:
        """清掉残留提示框并回到新版聊天页，供 apply -> sweep -> watch 阶段切换使用。"""
        self._dismiss_pending_alert()
        self._safe_get(self.CHAT_URL)
        time.sleep(2)
        self._dismiss_pending_alert()
        return self._is_logged_in_page()

    def _safe_get(self, url: str) -> None:
        """Navigate with alert cleanup; BOSS may leave an unsent-draft prompt after chat input."""
        self._last_alert_text = ""
        try:
            self.page.get(url)
            return
        except Exception:
            if self._dismiss_pending_alert():
                self.page.get(url)
                return
            raise

    def _dismiss_pending_alert(self) -> bool:
        """Close a browser alert left by BOSS before navigation or DOM operations."""
        dismissed = False
        self._last_alert_text = ""
        try:
            for _ in range(3):
                text = self.page.handle_alert(accept=True, timeout=0.5)
                if text is False or text is None:
                    break
                self._last_alert_text = str(text)
                print(f" 已关闭页面提示框: {self._last_alert_text[:80]}")
                dismissed = True
        except Exception:
            pass
        return dismissed

    def _is_logged_in_page(self) -> bool:
        """根据页面元素判断当前是否已登录。"""
        url = (self.page.url or "").lower()
        if "登录信息失效" in self._last_alert_text:
            print(f" 登录态检查: 页面提示登录信息失效 url={self.page.url}")
            return False
        if "login" in url:
            print(f" 登录态检查: 当前在登录页 url={self.page.url}")
            return False

        # 明确的未登录/风控页面信号。不要用“找不到登录按钮”反推已登录。
        body_text = ""
        try:
            body = self.page.ele("tag:body", timeout=2)
            body_text = (body.text or "")[:1200] if body else ""
            if any(marker in body_text for marker in self.NEGATIVE_LOGIN_MARKERS):
                print(f" 登录态检查: 命中未登录/验证页面 marker，url={self.page.url}")
                return False
        except Exception:
            pass

        # 明确的登录态：用户导航、聊天壳、聊天列表、消息空态都说明已进入求职者工作区。
        try:
            for selector in self.LOGGED_IN_SELECTORS:
                if self.page.ele(selector, timeout=1):
                    return True
        except Exception:
            pass

        # BOSS 2026 新聊天页偶尔会改 class，导致 selector 全失效。
        # 只在已位于 chat URL 且没有未登录/验证文案时，用聊天页文案兜底，避免刚扫码成功后被误判为失效。
        if "/web/chat/" in url or "/web/chat/index" in url:
            chat_markers = ("全部", "未读", "沟通", "消息", "联系人")
            if body_text and any(marker in body_text for marker in chat_markers):
                print(f" 登录态检查: 聊天页文案兜底通过 url={self.page.url}")
                return True

        if "/web/geek/jobs" in url or "/web/geek/job" in url:
            job_markers = ("职位", "公司", "薪资", "求职类型", "薪资待遇", "工作经验", "学历要求")
            if body_text and any(marker in body_text for marker in job_markers):
                print(f" 登录态检查: 岗位页文案兜底通过 url={self.page.url}")
                return True

        print(f" 登录态检查: 未找到明确登录信号，url={self.page.url}")
        return False

    def _save_cookies(self):
        """保存Cookie到文件"""
        cookies = self.page.cookies(all_domains=True, all_info=True)
        with open(self.cookie_path, "w", encoding="utf-8") as f:
            json.dump(cookies, f, ensure_ascii=False, indent=2)
        print(f"   Cookie已保存到 {self.cookie_path}")

    def _load_cookies(self):
        """从文件加载Cookie"""
        if not self.cookie_path.exists():
            return False
        try:
            with open(self.cookie_path, "r", encoding="utf-8") as f:
                cookies = json.load(f)
            self.page.get(self.BASE_URL)
            time.sleep(1)
            for cookie in cookies:
                try:
                    self.page.set.cookies(cookie)
                except:
                    pass
            return True
        except Exception as e:
            print(f"   加载Cookie失败: {e}")
            return False
