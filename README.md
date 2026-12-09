# 呆呆面板 · 百度贴吧自动签到脚本

一个专为 **[呆呆面板 (Daidai Panel)](https://github.com/xlh001/daidai-panel)** 设计的百度贴吧自动签到脚本，单文件、低占用、跑完即退。

## ✨ 功能特性

- 🔑 **多账号自动扫描**：自动识别 `Ocn_BaiDuCookie__0`、`__1`、`__2`… 直到不存在为止，串行签到
- 🔄 **Cookie 自动转 BDUSS**：变量值填完整 Cookie 时，脚本自动提取 BDUSS → 调登录接口取**昵称** → 通过面板 Open API 把变量**覆盖为 BDUSS**、并把**昵称写入备注 `remarks`**
- 🎖️ **三层签到链路**（尽量多拿经验）：
  1. 成长值签到（sign_growth）
  2. 一键签到全部贴吧（sign_forums）
  3. 逐个补签（sign_forum，失败自动重试）
- 📌 **屏蔽名单**：`TIEBA_SKIP` 逗号分隔，命中贴吧跳过
- 🔔 **每次运行推送结果**：复用面板通知 helper，零配置，支持面板已有的全部通知渠道
- 🔐 **两种 Open API 鉴权**：面板内任务零配置（自动注入令牌）；面板外可用 AppKey/AppSecret 换令牌
- 🧩 **仅依赖 `requests`**，无重库，内存/CPU 占用极低

## 📦 部署（订阅拉取）

1. 打开呆呆面板 → **订阅管理** → 添加本仓库地址
2. 白名单填 `tieba_sign`（或留空拉全部）
3. 点击 **拉取** → **立即拉取**
4. 到 **依赖管理** 确认 `requests` 已安装（面板 Alpine 镜像通常自带，缺了装一下）

## ⚙️ 环境变量配置

在面板 **环境变量** 页面新增：

| 变量名 | 必填 | 说明 |
| --- | --- | --- |
| `Ocn_BaiDuCookie__0` | ✅ | 第 1 个账号，值为 **BDUSS** 或 **完整 Cookie**（多账号依次 `__1`、`__2`…） |
| `TIEBA_SKIP` | ❌ | 屏蔽不签的贴吧名，逗号分隔，如 `某吧1,某吧2` |
| `TIEBA_DELAY` | ❌ | 每个贴吧之间固定延时（秒），默认 `2` |
| `TIEBA_MAX_RETRY` | ❌ | 单吧签到失败最大重试次数，默认 `3` |

> 以下变量由呆呆面板**执行任务时自动注入**，无需手动配置：
> `DAIDAI_API_BASE`、`DAIDAI_TOKEN`、`DAIDAI_NOTIFY_URL`、`DAIDAI_NOTIFY_TOKEN`

## 🔐 面板 Open API 鉴权（两种方式，脚本自动选择）

| 场景 | 需要配置的变量 | 说明 |
| --- | --- | --- |
| **面板内定时任务运行**（推荐，零配置） | 无需配置 | 面板自动注入 `DAIDAI_TOKEN`，脚本直接使用 |
| **面板外 / 本地 / 第三方长期对接** | `DAIDAI_APP_KEY` + `DAIDAI_APP_SECRET`（+ `DAIDAI_API_BASE` 手动填） | 脚本用 AppKey/Secret 调 `POST /api/v1/open-api/token` 换取 `access_token`（24h 有效，进程内缓存），再走 Bearer 鉴权 |

**如何获取 App Key / App Secret**：面板 **系统设置 → Open API** 新建一个应用，勾选 `envs`（读写环境变量）和 `notifications`（发通知）权限，记下 `app_key` 与 `app_secret`（**密钥只显示一次**）。

外部场景下，环境变量这样配：

| 变量名 | 必填 | 说明 |
| --- | --- | --- |
| `DAIDAI_APP_KEY` | ✅ | Open API 应用的 app_key |
| `DAIDAI_APP_SECRET` | ✅ | Open API 应用的 app_secret |
| `DAIDAI_API_BASE` | ✅ | 面板 API 根地址，如 `http://127.0.0.1:5700/api/v1`（面板内会自动注入，无需填） |

> ⚠️ **签名说明**：呆呆面板的 Open API **不做复杂签名**，而是「AppKey/Secret 换 token → Bearer 鉴权」两步走。`app_secret` 不能直接当 Bearer 令牌用，脚本内部已正确实现换令牌流程。请勿把 `app_secret` 提交到公开仓库。

### 首次使用（Cookie 自动转 BDUSS）

第一次把账号填成**完整 Cookie**（从浏览器 F12 → Application → Cookies → 复制整段 Cookie 字符串），脚本第一次运行时：

1. 自动提取出 `BDUSS`
2. 调登录接口拿到你的**贴吧昵称**
3. 用面板 Open API 把该变量**覆盖成纯 BDUSS 值**，并在**备注**里写入昵称

之后这个变量就一直是持久化的 BDUSS，备注里能看到是哪个号，无需再手动更新 Cookie。

## 🕐 定时任务（上午/下午各一次冷门时间）

在面板 **定时任务** 新建任务，选 `tieba_sign.py`，cron 用 **5 段式**（注意：呆呆面板是标准 5 段，不要照抄青龙的 6 段）：

| 说明 | cron 表达式 |
| --- | --- |
| 上午冷门时间（约 10:23） | `23 10 * * *` |
| 下午冷门时间（约 15:47） | `47 15 * * *` |

两次签到相隔约 5.5 小时，避开整点高峰，且脚本自带「运行即补签」逻辑——上午漏了下午会自动补上。

> 想改时间：`分 时 日 月 周`，例如 `23 10 * * *` = 每天 10:23。

## 🔔 通知

脚本优先调用面板注入的 `notify` helper 发送，因此**通知走面板「通知渠道」里已配置好的方式**（Bark / Telegram / Server酱 / 企业微信 / 钉钉 / 飞书等 18 种），脚本本身无需再配置推送。

- 任务执行后，面板会把结果推到你绑定的渠道
- 如需「只失败才推」，可把通知改为仅绑定在脚本的失败分支（进阶，见下文）

## 🛠️ 本地调试

```bash
# 模拟面板注入的环境变量
export Ocn_BaiDuCookie__0="你的BDUSS或完整Cookie"
export TIEBA_DELAY=2
python3 tieba_sign.py
```

本地无 `DAIDAI_API_BASE`/`DAIDAI_TOKEN` 时，脚本会跳过「回写环境变量」步骤，仅打印签到结果（不影响签到本身）。

本地想测试「AppKey/Secret 回写」时：

```bash
export DAIDAI_API_BASE="http://127.0.0.1:5700/api/v1"
export DAIDAI_APP_KEY="你的app_key"
export DAIDAI_APP_SECRET="你的app_secret"
export Ocn_BaiDuCookie__0="你的BDUSS或完整Cookie"
python3 tieba_sign.py
```

## 📝 获取 BDUSS

1. 浏览器登录 [百度贴吧](https://tieba.baidu.com)
2. 按 `F12` → `Application`（应用）→ `Cookies` → `https://tieba.baidu.com`
3. 找到 `BDUSS`，复制其 `Value`

> ⚠️ **BDUSS 等同于登录凭证**，请勿提交到公开仓库、勿发给他人。本脚本所有凭证只存于你的呆呆面板环境变量中。

## ❓ 常见问题

- **提示「BDUSS 失效」**：重新获取 BDUSS 更新到环境变量即可
- **回写环境变量失败**：① 面板内跑任务时确认面板版本支持 Open API；② 面板外运行时确认已配 `DAIDAI_API_BASE` + `DAIDAI_APP_KEY` + `DAIDAI_APP_SECRET`，且应用勾选了 `envs` 权限
- **通知没收到**：检查面板「通知渠道」是否已配置并设为默认推送

## 📄 License

MIT# 呆呆面板 · 百度贴吧自动签到脚本

一个专为 **[呆呆面板 (Daidai Panel)](https://github.com/xlh001/daidai-panel)** 设计的百度贴吧自动签到脚本，单文件、低占用、跑完即退。

## ✨ 功能特性

- 🔑 **多账号自动扫描**：自动识别 `Ocn_BaiDuCookie__0`、`__1`、`__2`… 直到不存在为止，串行签到
- 🔄 **Cookie 自动转 BDUSS**：变量值填完整 Cookie 时，脚本自动提取 BDUSS → 调登录接口取**昵称** → 通过面板 Open API 把变量**覆盖为 BDUSS**、并把**昵称写入备注 `remarks`**
- 🎖️ **三层签到链路**（尽量多拿经验）：
  1. 成长值签到（sign_growth）
  2. 一键签到全部贴吧（sign_forums）
  3. 逐个补签（sign_forum，失败自动重试）
- 📌 **屏蔽名单**：`TIEBA_SKIP` 逗号分隔，命中贴吧跳过
- 🔔 **每次运行推送结果**：复用面板通知 helper，零配置，支持面板已有的全部通知渠道
- 🧩 **仅依赖 `requests`**，无重库，内存/CPU 占用极低

## 📦 部署（订阅拉取）

1. 打开呆呆面板 → **订阅管理** → 添加本仓库地址
2. 白名单填 `tieba_sign`（或留空拉全部）
3. 点击 **拉取** → **立即拉取**
4. 到 **依赖管理** 确认 `requests` 已安装（面板 Alpine 镜像通常自带，缺了装一下）

## ⚙️ 环境变量配置

在面板 **环境变量** 页面新增：

| 变量名 | 必填 | 说明 |
| --- | --- | --- |
| `Ocn_BaiDuCookie__0` | ✅ | 第 1 个账号，值为 **BDUSS** 或 **完整 Cookie**（多账号依次 `__1`、`__2`…） |
| `TIEBA_SKIP` | ❌ | 屏蔽不签的贴吧名，逗号分隔，如 `某吧1,某吧2` |
| `TIEBA_DELAY` | ❌ | 每个贴吧之间固定延时（秒），默认 `2` |
| `TIEBA_MAX_RETRY` | ❌ | 单吧签到失败最大重试次数，默认 `3` |

> 以下变量由呆呆面板**执行任务时自动注入**，无需手动配置：
> `DAIDAI_API_BASE`、`DAIDAI_TOKEN`、`DAIDAI_NOTIFY_URL`、`DAIDAI_NOTIFY_TOKEN`

### 首次使用（Cookie 自动转 BDUSS）

第一次把账号填成**完整 Cookie**（从浏览器 F12 → Application → Cookies → 复制整段 Cookie 字符串），脚本第一次运行时：

1. 自动提取出 `BDUSS`
2. 调登录接口拿到你的**贴吧昵称**
3. 用面板 Open API 把该变量**覆盖成纯 BDUSS 值**，并在**备注**里写入昵称

之后这个变量就一直是持久化的 BDUSS，备注里能看到是哪个号，无需再手动更新 Cookie。

## 🕐 定时任务（上午/下午各一次冷门时间）

在面板 **定时任务** 新建任务，选 `tieba_sign.py`，cron 用 **5 段式**（注意：呆呆面板是标准 5 段，不要照抄青龙的 6 段）：

| 说明 | cron 表达式 |
| --- | --- |
| 上午冷门时间（约 10:23） | `23 10 * * *` |
| 下午冷门时间（约 15:47） | `47 15 * * *` |

两次签到相隔约 5.5 小时，避开整点高峰，且脚本自带「运行即补签」逻辑——上午漏了下午会自动补上。

> 想改时间：`分 时 日 月 周`，例如 `23 10 * * *` = 每天 10:23。

## 🔔 通知

脚本优先调用面板注入的 `notify` helper 发送，因此**通知走面板「通知渠道」里已配置好的方式**（Bark / Telegram / Server酱 / 企业微信 / 钉钉 / 飞书等 18 种），脚本本身无需再配置推送。

- 任务执行后，面板会把结果推到你绑定的渠道
- 如需「只失败才推」，可把通知改为仅绑定在脚本的失败分支（进阶）

## 🛠️ 本地调试

```bash
# 模拟面板注入的环境变量
export Ocn_BaiDuCookie__0="你的BDUSS或完整Cookie"
export TIEBA_DELAY=2
python3 tieba_sign.py
```

本地无 `DAIDAI_API_BASE`/`DAIDAI_TOKEN` 时，脚本会跳过「回写环境变量」步骤，仅打印签到结果（不影响签到本身）。

## 📝 获取 BDUSS

1. 浏览器登录 [百度贴吧](https://tieba.baidu.com)
2. 按 `F12` → `Application`（应用）→ `Cookies` → `https://tieba.baidu.com`
3. 找到 `BDUSS`，复制其 `Value`

> ⚠️ **BDUSS 等同于登录凭证**，请勿提交到公开仓库、勿发给他人。本脚本所有凭证只存于你的呆呆面板环境变量中。

## ❓ 常见问题

- **提示「BDUSS 失效」**：重新获取 BDUSS 更新到环境变量即可
- **回写环境变量失败**：确认面板版本支持 Open API，且脚本是通过「定时任务」运行（只有任务执行时才会注入 `DAIDAI_API_BASE`/`DAIDAI_TOKEN`）
- **通知没收到**：检查面板「通知渠道」是否已配置并设为默认推送

## 📄 License

MIT
