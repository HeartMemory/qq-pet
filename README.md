# qq-pet

把 QQ 里分享的 **B 站 / 抖音链接**自动解析，按内容类型原样发回去：

| 解析出来是什么 | 发出去是什么 |
|---|---|
| 视频 | 合并转发：文字卡 + 封面 + 视频 |
| 图集 / 图文 | 合并转发：文字卡 + 每一张图 |
| 纯文字（专栏 / 动态） | 合并转发：文字卡 + 正文（长文自动分包，不截断） |
| 音乐 | 合并转发：文字卡 + 语音（网关自动转成 QQ 语音格式） |

私聊和群聊都支持。

> 当前版本只做这一件事。自动回话、记忆、表情包还没做。

## 前提

| 需要 | 说明 |
|---|---|
| Python **3.14** | 仓库带 `.python-version`，`uv` 会自动装对应版本 |
| [uv](https://docs.astral.sh/uv/) | 装依赖、跑程序都用它 |
| 一个 OneBot v11 网关 | 开发时用的是 [SnowLuma](https://github.com/SnowLuma/SnowLuma)（本地 `127.0.0.1:3001`）。NapCat / LLOneBot 理论上也行，但只有 SnowLuma 实测过 |
| ffmpeg（可选） | 正常解析不依赖它；只有 yt-dlp 兜底路径合并音视频时需要 |

## 安装与启动

### 普通使用（Windows，不用敲命令）

1. 下载 Release 里的 `qq-pet-v0.2.1.zip`，解压到任意目录（路径尽量别带空格）
2. **双击 `启动.bat`**
   - 第一次运行会提示：已从模板生成 `.env`，请先填好再启动
   - 编辑 `.env`，至少填三项：`PET_WS_TOKEN` / `PET_UIN` / `OWNER_UIN`
   - 再双击一次，就会连上网关开始工作
3. 想让它**在后台跑、不留窗口**：双击 `start-hidden.vbs`
4. 想看它当前在干什么：打开 `logs\qq-pet.log`（每个文件 1 MB，最多留 3 份）

前提：机器上要装 [uv](https://docs.astral.sh/uv/getting-started/installation/)（一次性），首次运行会联网下载依赖（约 300 MB，其中约 126 MB 是解析库自带的 OpenCV）。

### 从源码（开发者）

```powershell
git clone <repo>
uv sync
Copy-Item .env.example .env        # 填真值
uv run qq-pet
```

### 停止

- 前台窗口：`Ctrl+C`
- 静默模式：任务管理器里结束 `python.exe`（或 `taskkill /f /im python.exe`）

`.env` 与 `config.toml` 都已被 `.gitignore` 挡住，不会进仓库；`roles/` 下只有 `default/` 会入库。

## 网关要求

在 SnowLuma（或同类 OneBot v11 实现）里确认：

| 项 | 要求 | 为什么 |
|---|---|---|
| 正向 WebSocket | 监听 `127.0.0.1:3001` | 程序连这个端口 |
| `messageFormat` | **`array`** | 段数组格式；写错的表现是「收得到、发出去是空」 |
| `accessToken` | 与 `.env` 的 `PET_WS_TOKEN` 逐字符一致 | 握手鉴权 |
| `reportSelfMessage` | `false`（推荐） | 自己发的消息不回显，避免自问自答 |

网关没起来时程序会在连接阶段报错退出，先确认 `Get-NetTCPConnection -State Listen -LocalPort 3001` 有监听。

## 配置

### `.env`（机器与密钥，不入库）

| 键 | 必填 | 说明 |
|---|---|---|
| `PET_WS_TOKEN` | ✅ | 网关 WebSocket 的 accessToken |
| `PET_UIN` | ✅ | 机器人自己的 QQ 号（整数） |
| `OWNER_UIN` | ✅ | 主人号（整数）。私聊白名单默认放行它 |
| `PET_HTTP_TOKEN` | | HTTP 服务的 token，当前不使用 |
| `GATEWAY_WS_URL` | | 默认 `ws://127.0.0.1:3001/` |
| `GATEWAY_HTTP_URL` | | 默认 `http://127.0.0.1:3000`，当前不使用 |
| `VIDEO_FORWARD_PROXY` | | 解析/下载走代理时填，如 `http://127.0.0.1:7890` |
| `QQ_PET_CONFIG` | | 配置文件路径，默认仓库根 `config.toml` |
| `LLM_API_KEY` / `LLM_BASE_URL` / `LLM_MODEL` | | 供将来的自动回话使用，当前版本不读 |

### `config.toml`（偏好，可入库；缺失则全部走默认）

| 段 | 作用 |
|---|---|
| `[general]` | `character`（用哪张角色卡）、`log_level`（info / debug） |
| `[media_forward]` | 总开关、发不发文字卡片（`show_card`）、卡片显示什么、去重窗口、解析与下载超时、临时目录 |
| `[media_forward.video]` `.images` `.text` `.audio` | 四类内容各管各的：`include`（发不发本体）、`forward`（打包还是逐条发）；video 另有 `cover` |
| `[private]` | 私聊开关、`allow_owner`（主人始终放行）、`allowed`（主人之外还放谁） |
| `[group]` | 群聊开关、群号白名单、`reply`（at / all，只影响"说话"，不影响视频转发） |
| `[reply]` `[memory]` `[voice]` | 尚未实现，开关暂时无效 |

改坏了不会崩：读不懂的值退回默认并打一条 warning。**存盘即生效，不用重启**：下一条消息（或 30 秒一次的心跳）到达时自动重读 `config.toml`、`roles/<id>/card.toml`、`roles/<id>/persona.md`，最多等 30 秒，日志里会出现一行「配置已热重载」。

改到一半存盘（TOML 语法还没成型）不会被当成新配置：解析失败会打一条 warning 并**继续用旧值**，同一份坏文件只警告一次；改好后自动恢复。

`.env` 里的东西**仍需重启**（token / QQ 号 / 网关地址属于启动期参数）。

### 角色卡 `roles/<id>/`

```
roles/default/
  card.toml     # name（转发节点显示的昵称）+ [wording] 五组话术池
  persona.md    # 人格正文；当前版本不读（接自动回话后才用）
```

`card.toml` 里五组话术：`video_parsing`（开始处理）/ `video_queued`（排队）/ `video_duplicate`（重复链接）/ `video_parse_failed`（链接类型不支持，比如直播间 / 番剧）/ `video_failed`（其他失败，统一一句）。每组是数组，随机取一句；没有的键退回内置默认句。

原则：**用户能改的才细说，其他失败只给一句统一的「没弄成」**——解析超时、下载失败、网关拒收这些原因只进日志，用户在群里帮不上忙。

想做自己的角色卡：复制 `roles/default/` 成 `roles/你的名字/`，再把 `config.toml` 的 `general.character` 改成那个名字。个人卡默认不入库。

## 用法

在私聊或群（需在 `[group] allowed` 白名单里）发一条 B 站 / 抖音的分享消息：

```
【标题-哔哩哔哩】 https://b23.tv/xxxxxx
```

机器人会先回一句「我看看这个……」，随后发出合并转发。群聊里不需要 @ 它，白名单群里带链接就会处理。

规则：

- 默认把一次分享的结果**打包成一条聊天记录**（合并转发）；四个子表里的 `forward = false` 可分别改成逐条单独发
- 一条消息最多处理 **2 个链接**，串行执行
- 同一条链接的去重窗口默认 **300 秒**，重复发只回一句「这个我刚才发过啦」，不重复下载
- 同时最多 3 个任务（含正在跑的），超出的直接丢弃并记日志
- 解析超时 10 秒、下载超时 20 秒，到点判失败
- 临时文件发完即删

## 已知限制

- 只支持 **B 站**（`bilibili.com` / `b23.tv` / `bili2233.cn` / `bilibili.tv`）与**抖音**（`douyin.com` / `v.douyin.com` / `iesdouyin.com`）
  - B 站：视频、动态（图文）、音频（`audio/au...`）
  - 抖音：视频、图集（图集不带音乐，解析库没有这个字段）
- **抖音拿不到视频封面**（图床 403）→ 抖音视频只发「文字 + 视频」2 个节点，B 站是 3 个
- 私聊里的视频比例可能看起来怪（网关在 c2c 上传时不填宽高），群聊正常
- 大视频慢：实测 232 MB / 24 分钟的视频，下载约 20 秒，上传到 QQ 更久（发送超时给到 180 秒）
- 卡片里的「作者」字段拿不到（解析库不提供），所以不显示

### 容量上限：实测都没有

| 内容 | 实测上限 | 结论 |
|---|---|---|
| 合并转发里的文字 | 15 万字回查逐字一致 | 不截断（长文按 2 万字拆成多个节点） |
| 合并转发里的图片 | 35 张一次装下 | 不限张数 |
| 语音时长 | 5 s / 65 s / 125 s 都能发；聊天记录里测过 3 s 可播放 | 不限时长 |

## 常见问题

| 现象 | 原因 / 解决 |
|---|---|
| `[ERROR] uv is not installed` | 这台机器没装 uv，按提示装一次即可（[安装说明](https://docs.astral.sh/uv/getting-started/installation/)） |
| `连不上网关 ws://127.0.0.1:3001` | 协议端没启动，或端口 / `GATEWAY_WS_URL` 不对 |
| 群里发链接没反应 | `config.toml` 的 `[group] allowed` 默认是空表，要自己填群号 |
| 别人私聊发链接没反应 | `[private] allowed` 默认空，只回主人；要放行就填 QQ 号 |
| 启动完成但一句话都不说 | 正常 —— 白名单外的会话、没带链接的消息都不处理 |
| 终端说「已生成 config.toml」 | 首次运行的正常行为，之后改这个文件即可 |
| 找不到 `config.toml` | 首次运行时自动从 `config.toml.example` 复制；删掉也会重新生成 |
| 改了 `config.toml` 没立刻生效 | 检查点是「收到消息或心跳时」，最多等 30 秒；生效时日志里有「配置已热重载」 |
| 改配置改出一半被忽略 | TOML 语法不完整时按失败处理：打一条 warning、**继续用旧值**，改好后自动恢复 |

启动成功的样子：

```
[INFO] Starting qq-pet (Ctrl+C to stop)...
2026-12-05 22:07:09,401 INFO qq_pet: 启动完成：千夏（3025270490）| 群白名单 2 个 | 私聊白名单 1 人（主人另计） | Ctrl+C 退出
```

## 风险提示

**用小号 + 第三方协议端（SnowLuma / NapCat 等）存在封号风险**，这不是本项目的责任范围。建议只用小号，不要把主号接进来。

## 目录结构

```
启动.bat                 双击入口（转发到 run.bat，中文名只是好认）
run.bat                  真正的启动流程（检查 .env → uv sync → 启动）
start-hidden.vbs         后台启动（无窗口）
logs/qq-pet.log          运行日志（自动滚动）
src/qq_pet/
  __init__.py      入口：main() 读配置、配日志、清残留、起主循环
  channel.py       主循环：收事件 → 四道闸（post_type / message_type / chat_id / 白名单）
  gateway.py       OneBot v11 传输：WS 收事件、call() 发动作、close()
  config.py        .env + config.toml + roles/ → Settings；ConfigLoader 负责热重载
  links.py         从文本 / 卡片 json / xml 里抽链接、判平台
  media_parse.py   parsehub 解析 + 下载 + 双超时，按结果分出视频 / 图片 / 文字 / 音频
  forward.py       组装合并转发节点（文字卡 / 封面 / 图片 / 视频 / 语音）
  media_forward.py 去重、排队、话术、发送、清理
  media.py         取图片字节（封面用）
  provider.py      OpenAI 封装（为将来的自动回话准备，当前未接入）
config.toml.example / .env.example / roles/default/   模板
```

## 版本

版本号遵循[语义化版本](https://semver.org/lang/zh-CN/)：修 bug 加修订号、加功能加次版本号、不兼容改动加次版本号（还没到 1.0）。每个版本的变更记在 [CHANGELOG.md](CHANGELOG.md)。

## 许可

MIT。依赖里的 [parsehub](https://github.com/z-mio/ParseHub) 同为 MIT（版权归其作者）。
