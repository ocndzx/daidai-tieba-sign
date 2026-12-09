#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
呆呆面板专用 · 百度贴吧自动签到脚本
=====================================

功能：
  1. 自动扫描环境变量 Ocn_BaiDuCookie__0 / __1 / __2 ... 直到不存在为止（多账号，串行处理）
  2. 智能识别变量值：完整 Cookie 或纯 BDUSS
       - 若是完整 Cookie，自动提取 BDUSS -> 调登录接口取昵称 -> 通过呆呆面板 Open API
         把该变量「覆盖为 BDUSS 值」并在「备注 remarks」写入昵称
  3. 三层签到链路（尽量多拿经验）：
       - 成长值签到（sign_growth）
       - 一键签到（sign_forums）
       - 逐个补签（sign_forum，失败自动重试）
  4. 每次运行都推送结果（复用呆呆面板通知 helper，零配置，支持面板所有渠道）

设计目标：占用最低（仅 requests 标准库内建会话）、跑完即退、日志仅标准输出。

环境变量说明（全部由呆呆面板注入或你在面板里配置）：
  Ocn_BaiDuCookie__N   第 N 个账号，值为 BDUSS 或完整 Cookie（N 从 0 开始连续编号）
  TIEBA_SKIP           要屏蔽不签的贴吧名，逗号分隔，如 "吧1,吧2"
  TIEBA_DELAY          每个贴吧之间的固定延时（秒），默认 2
  TIEBA_MAX_RETRY      单吧签到失败的最大重试次数，默认 3
  （以下由呆呆面板自动注入，无需手动配置：）
  DAIDAI_API_BASE      面板 API 根地址
  DAIDAI_TOKEN         面板 Bearer 令牌（任务运行时自动注入）
  DAIDAI_NOTIFY_URL    通知 helper 用
  DAIDAI_NOTIFY_TOKEN  通知 helper 用

  （以下为「外部/长期对接」场景可选，仅当 DAIDAI_TOKEN 未注入时使用：）
  DAIDAI_APP_KEY       Open API 应用的 app_key（系统设置 → Open API 新建应用获取）
  DAIDAI_APP_SECRET    Open API 应用的 app_secret（同上，仅显示一次）
  DAIDAI_API_BASE      若在面板外运行且未注入地址，可手动填，如 http://127.0.0.1:5700/api/v1
"""

import os
import re
import sys
import time
import json
import random
import hashlib
import urllib.parse
import urllib.request

import requests

# ---------------------------------------------------------------------------
# 常量
# ---------------------------------------------------------------------------
TBS_URL = "http://tieba.baidu.com/dc/common/tbs"
LIKE_URL = "http://c.tieba.baidu.com/c/f/forum/like"
SIGN_FORUM_URL = "http://c.tieba.baidu.com/c/c/forum/sign"
SIGN_FORUMS_URL = "http://c.tieba.baidu.com/c/c/forum/sign_add"      # 一键签到
SIGN_GROWTH_URL = "http://tieba.baidu.com/sign/add"                  # 成长值签到
USER_INFO_URL = "http://tieba.baidu.com/dc/common/tbs"               # 登录态校验（同 tbs）

SIGN_KEY = "tiebaclient!!!"

HEADERS = {
    "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
                  "(KHTML, like Gecko) Chrome/125.0.0.0 Safari/537.36",
    "Connection": "keep-alive",
    "Accept-Encoding": "gzip, deflate",
    "Cache-Control": "no-cache",
    "Accept": "text/html,application/xhtml+xml,application/xml;q=0.9,image/webp,*/*;q=0.8",
}

# 客户端签到基础参数（移动端 wap 内核，经验相对更多）
SIGN_DATA = {
    "_client_type": "2",
    "_client_id": "wappc_1534235498291_488",
    "_client_version": "9.7.8.0",
    "_phone_imei": "000000000000000",
    "model": "MI+5",
    "net_type": "1",
}

# 通知 helper 是否可用（面板会自动把 notify.py 放进 PYTHONPATH）
try:
    from notify import send as _panel_send  # noqa: E402
    _HAS_PANEL_NOTIFY = True
except ImportError:
    _HAS_PANEL_NOTIFY = False

# ---------------------------------------------------------------------------
# 工具函数
# ---------------------------------------------------------------------------
def log(msg):
    """统一日志输出（仅标准输出）。"""
    print(msg, flush=True)


def env_int(name, default):
    try:
        return int(os.environ.get(name, default))
    except (TypeError, ValueError):
        return default


def encode_data(data):
    """生成贴吧接口签名（按 key 排序拼接后 md5 + SIGN_KEY，转大写）。"""
    s = ""
    for key in sorted(data.keys()):
        s += "%s=%s" % (key, data[key])
    data["sign"] = hashlib.md5((s + SIGN_KEY).encode("utf-8")).hexdigest().upper()
    return data


# ---------------------------------------------------------------------------
# 面板 Open API（令牌自动获取：优先任务注入的 DAIDAI_TOKEN，回退 AppKey/Secret 换令牌）
# ---------------------------------------------------------------------------
_token_cache = {"token": None}


def _panel_token():
    """获取面板 Bearer 令牌。

    优先使用任务运行时面板自动注入的 DAIDAI_TOKEN；
    若未注入，则用 DAIDAI_APP_KEY / DAIDAI_APP_SECRET 调 /open-api/token 换取
    应用令牌（24 小时有效，进程内缓存避免重复请求）。
    """
    token = os.environ.get("DAIDAI_TOKEN", "").strip()
    if token:
        return token
    cached = _token_cache.get("token")
    if cached:
        return cached
    base = os.environ.get("DAIDAI_API_BASE", "").rstrip("/")
    app_key = os.environ.get("DAIDAI_APP_KEY", "").strip()
    app_secret = os.environ.get("DAIDAI_APP_SECRET", "").strip()
    if not base or not app_key or not app_secret:
        return None
    payload = {"app_key": app_key, "app_secret": app_secret}
    data = json.dumps(payload).encode("utf-8")
    req = urllib.request.Request(
        base + "/open-api/token", data=data, method="POST",
        headers={"Content-Type": "application/json"},
    )
    try:
        with urllib.request.urlopen(req, timeout=15) as resp:
            j = json.loads(resp.read().decode("utf-8"))
    except Exception as e:  # noqa: BLE001
        log("[面板API] 换取 access_token 失败: %s" % e)
        return None
    access_token = j.get("access_token") or j.get("token") or j.get("data", {}).get("access_token")
    if access_token:
        _token_cache["token"] = access_token
    return access_token


def panel_api(method, path, payload=None):
    """调用呆呆面板 Open API。

    鉴权顺序：任务注入的 DAIDAI_TOKEN 优先；否则用 AppKey/Secret 换 token。
    """
    base = os.environ.get("DAIDAI_API_BASE", "").rstrip("/")
    token = _panel_token()
    if not base or not token:
        return None
    url = base + path
    data = None
    headers = {"Authorization": "Bearer " + token}
    if payload is not None:
        headers["Content-Type"] = "application/json"
        data = json.dumps(payload).encode("utf-8")
    req = urllib.request.Request(url, data=data, method=method, headers=headers)
    try:
        with urllib.request.urlopen(req, timeout=15) as resp:
            return json.loads(resp.read().decode("utf-8"))
    except Exception as e:  # noqa: BLE001
        log("[面板API] 调用失败 %s %s: %s" % (method, path, e))
        return None


def upsert_env(name, value, remarks=None):
    """按名字写回/更新环境变量，remarks 省略则不改动。"""
    payload = {"name": name, "value": value}
    if remarks is not None:
        payload["remarks"] = remarks
    return panel_api("PUT", "/envs/by-name", payload)


# ---------------------------------------------------------------------------
# 通知（优先面板 helper，失败回退 HTTP 直调）
# ---------------------------------------------------------------------------
def push(title, content):
    if _HAS_PANEL_NOTIFY:
        try:
            _panel_send(title, content)
            return
        except Exception as e:  # noqa: BLE001
            log("[通知] helper 发送失败: %s，回退 HTTP 直调" % e)
    panel_api("POST", "/notifications/send", {"title": title, "content": content})


# ---------------------------------------------------------------------------
# Cookie / BDUSS 处理
# ---------------------------------------------------------------------------
def extract_bduss(raw):
    """从原始值中提取 BDUSS（兼容纯 BDUSS 或完整 Cookie 字符串）。"""
    raw = (raw or "").strip()
    if not raw:
        return ""
    # 纯 BDUSS（常见为 base64 风格，不含 = 或 ;）
    if "=" not in raw and ";" not in raw and " " not in raw:
        return raw
    # 完整 Cookie：逐段解析
    for seg in raw.split(";"):
        seg = seg.strip()
        if seg.lower().startswith("bduss="):
            return seg.split("=", 1)[1].strip()
    # 也兼容 "BDUSS=xxx" 的单独形式
    if raw.lower().startswith("bduss="):
        return raw.split("=", 1)[1].strip()
    return ""


def get_nickname(session, bduss):
    """通过登录态接口获取昵称/用户名。失败返回空。"""
    try:
        r = session.get(USER_INFO_URL, timeout=15)
        j = r.json()
        if j.get("is_login") == 1:
            user = j.get("user") or {}
            for key in ("name", "name_show", "uname", "user_name"):
                if user.get(key):
                    return str(user[key])
            if j.get("user_name"):
                return str(j["user_name"])
    except Exception:  # noqa: BLE001
        pass
    return ""


# ---------------------------------------------------------------------------
# 贴吧签到核心
# ---------------------------------------------------------------------------
class TiebaSigner:
    def __init__(self, bduss, index=1):
        self.bduss = bduss
        self.index = index
        self.session = requests.Session()
        self.session.headers.update(HEADERS)
        self.session.cookies.set("BDUSS", bduss)

    def _get_tbs(self):
        r = self.session.get(TBS_URL, timeout=15).json()
        if r.get("is_login") != 1:
            raise RuntimeError("BDUSS 失效，请重新获取")
        return r.get("tbs", "")

    def _get_favorite(self):
        """分页拉取关注的全部贴吧。"""
        forums = []
        page_no = 1
        while True:
            data = dict(SIGN_DATA)
            data.update({
                "BDUSS": self.bduss,
                "from": "1008621y",
                "page_no": str(page_no),
                "page_size": "200",
                "timestamp": str(int(time.time())),
                "vcode_tag": "11",
            })
            data = encode_data(data)
            res = self.session.post(LIKE_URL, data=data, timeout=15).json()
            if "forum_list" in res:
                for ft in ("non-gconforum", "gconforum"):
                    if ft in res["forum_list"]:
                        items = res["forum_list"][ft]
                        if isinstance(items, list):
                            forums.extend(items)
                        elif isinstance(items, dict):
                            forums.append(items)
            if res.get("has_more") != "1":
                break
            page_no += 1
            time.sleep(random.uniform(1, 2))
        return forums

    def _sign_growth(self):
        """成长值签到。"""
        try:
            r = self.session.post(SIGN_GROWTH_URL, timeout=15).json()
            return r
        except Exception:  # noqa: BLE001
            return None

    def _sign_forums_all(self, tbs):
        """一键签到全部贴吧。"""
        data = dict(SIGN_DATA)
        data.update({"BDUSS": self.bduss, "tbs": tbs,
                     "timestamp": str(int(time.time()))})
        data = encode_data(data)
        try:
            r = self.session.post(SIGN_FORUMS_URL, data=data, timeout=15).json()
            return r
        except Exception:  # noqa: BLE001
            return None

    def _sign_forum(self, tbs, forum):
        """对单个贴吧签到，返回 error_code。"""
        data = dict(SIGN_DATA)
        data.update({
            "BDUSS": self.bduss,
            "fid": forum.get("id", ""),
            "kw": forum.get("name", ""),
            "tbs": tbs,
            "timestamp": str(int(time.time())),
        })
        data = encode_data(data)
        r = self.session.post(SIGN_FORUM_URL, data=data, timeout=15).json()
        return r

    def run(self, skip_set, delay, max_retry):
        """执行单个账号的完整签到，返回统计字典。"""
        stats = {"success": 0, "already": 0, "failed": 0, "skipped": 0,
                 "rank": None, "nickname": "", "error": None}

        tbs = self._get_tbs()

        # 1) 成长值签到
        self._sign_growth()

        # 2) 一键签到
        all_res = self._sign_forums_all(tbs)
        all_ok = bool(all_res and str(all_res.get("error_code", "")) == "0")

        # 3) 逐个补签
        forums = self._get_favorite()
        if not forums:
            stats["error"] = "未获取到关注贴吧（可能未关注或登录异常）"
            return stats

        for idx, forum in enumerate(forums, 1):
            name = forum.get("name", "")
            fid = forum.get("id", "")
            # 屏蔽名单
            if name in skip_set:
                stats["skipped"] += 1
                log("  ⏭️  [%d/%d] %s —— 已屏蔽跳过" % (idx, len(forums), name))
                continue
            # 固定延时
            if idx > 1:
                time.sleep(delay)
            # 若一键签到已成功覆盖，尝试判断是否已签（先试探性签到，接口会返回已签状态）
            res = self._sign_forum(tbs, forum)
            code = str(res.get("error_code", ""))
            if code == "0":
                stats["success"] += 1
                rank = res.get("user_info", {}).get("user_sign_rank")
                if rank:
                    stats["rank"] = rank
                log("  ✅  [%d/%d] %s —— 签到成功" % (idx, len(forums), name))
            elif code == "160002":
                stats["already"] += 1
                log("  ☑️  [%d/%d] %s —— 今日已签" % (idx, len(forums), name))
            elif code == "340006":
                stats["skipped"] += 1
                log("  🚫  [%d/%d] %s —— 贴吧被屏蔽" % (idx, len(forums), name))
            else:
                # 失败重试
                ok = False
                for retry in range(1, max_retry + 1):
                    time.sleep(delay)
                    res2 = self._sign_forum(tbs, forum)
                    code2 = str(res2.get("error_code", ""))
                    if code2 == "0":
                        stats["success"] += 1
                        log("  ✅  [%d/%d] %s —— 第%d次重试成功" % (idx, len(forums), name, retry))
                        ok = True
                        break
                    elif code2 == "160002":
                        stats["already"] += 1
                        log("  ☑️  [%d/%d] %s —— 今日已签" % (idx, len(forums), name))
                        ok = True
                        break
                if not ok:
                    stats["failed"] += 1
                    log("  ❌  [%d/%d] %s —— 签到失败" % (idx, len(forums), name))
        return stats


# ---------------------------------------------------------------------------
# 主流程
# ---------------------------------------------------------------------------
def scan_accounts():
    """自动扫描 Ocn_BaiDuCookie__N 直到不存在，返回 [(变量名, 原始值)]。"""
    accounts = []
    i = 0
    while True:
        name = "Ocn_BaiDuCookie__%d" % i
        val = os.environ.get(name)
        if not val:
            break
        accounts.append((name, val.strip()))
        i += 1
    return accounts


def main():
    log("=" * 56)
    log("🤖 百度贴吧自动签到 · 呆呆面板专用")
    log("=" * 56)

    skip_set = set()
    skip_raw = os.environ.get("TIEBA_SKIP", "")
    if skip_raw:
        skip_set = {s.strip() for s in skip_raw.split(",") if s.strip()}
        log("📌 屏蔽贴吧：%s" % "、".join(sorted(skip_set)))

    delay = max(0, env_int("TIEBA_DELAY", 2))
    max_retry = max(0, env_int("TIEBA_MAX_RETRY", 3))
    log("⏱️  固定延时：%d 秒 / 重试上限：%d 次" % (delay, max_retry))

    accounts = scan_accounts()
    if not accounts:
        log("⚠️  未发现任何账号变量（Ocn_BaiDuCookie__0 起），请先在面板环境变量中配置。")
        return

    log("👥 检测到 %d 个账号，开始串行处理\n" % len(accounts))

    total_summary = []

    for name, raw in accounts:
        log("-" * 56)
        log("🔑 处理账号变量：%s" % name)

        bduss = extract_bduss(raw)
        if not bduss:
            log("  ❌ 无法从值中提取 BDUSS，跳过")
            total_summary.append((name, None, None, {"error": "无法提取 BDUSS"}))
            continue

        # 若原始值是完整 Cookie（非纯 BDUSS），执行自动转换 + 回写 + 备注昵称
        if bduss != raw:
            log("  🔄 检测到完整 Cookie，自动转换为 BDUSS ...")
            s = requests.Session()
            s.headers.update(HEADERS)
            s.cookies.set("BDUSS", bduss)
            nickname = get_nickname(s, bduss)
            ok = upsert_env(name, bduss, remarks=nickname if nickname else None)
            if ok is not None:
                log("  💾 已回写环境变量：值覆盖为 BDUSS，备注昵称「%s」" % (nickname or "未知"))
            else:
                log("  ⚠️  回写环境变量失败（DAIDAI_API_BASE/TOKEN 未注入？），本次仍用内存中的 BDUSS 继续签到")

        signer = TiebaSigner(bduss, len(total_summary) + 1)
        try:
            stats = signer.run(skip_set, delay, max_retry)
        except RuntimeError as e:
            log("  ❌ %s" % e)
            total_summary.append((name, bduss, None, {"error": str(e)}))
            continue
        except Exception as e:  # noqa: BLE001
            log("  ❌ 账号处理异常：%s" % e)
            total_summary.append((name, bduss, None, {"error": str(e)}))
            continue

        # 尝试补充昵称到统计
        if not stats.get("nickname"):
            s = requests.Session()
            s.headers.update(HEADERS)
            s.cookies.set("BDUSS", bduss)
            stats["nickname"] = get_nickname(s, bduss) or ""
        total_summary.append((name, bduss, stats.get("nickname", ""), stats))

    # 汇总推送
    lines = []
    lines.append("📊 百度贴吧签到报告")
    lines.append("")
    for name, bduss, nick, stats in total_summary:
        if stats and not stats.get("error"):
            lines.append("👤 %s（%s）" % (nick or "账号", name))
            lines.append("   ✅ 成功 %d · ☑️ 已签 %d · ❌ 失败 %d · ⏭️ 跳过/屏蔽 %d" % (
                stats["success"], stats["already"], stats["failed"], stats["skipped"]))
        else:
            lines.append("👤 %s —— ⚠️ 处理失败：%s" % (name, (stats or {}).get("error", "未知")))
        lines.append("")
    lines.append("🕐 " + time.strftime("%Y-%m-%d %H:%M:%S"))

    report = "\n".join(lines)
    log("\n" + report)
    push("百度贴吧签到报告", report)


if __name__ == "__main__":
    try:
        main()
    except KeyboardInterrupt:
        log("程序被手动中断")
        sys.exit(0)
    except Exception as e:  # noqa: BLE001
        log("程序运行出错：%s" % e)
        sys.exit(1)
