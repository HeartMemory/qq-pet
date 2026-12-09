# Changelog

本文件记录所有值得注意的变更。

格式基于 [Keep a Changelog](https://keepachangelog.com/zh-CN/1.1.0/)，版本号遵循
[语义化版本](https://semver.org/lang/zh-CN/)。

## [Unreleased]

## [0.2.1] - 2026-12-09

### Fixed

- `MediaJob` 没设 `work_dir` 时清理会删掉当前目录，现在默认不删
- 封面下载挪到线程池：解析带封面的视频期间不再卡住收消息
- 临时目录清理同样挪到线程池，删大视频不再阻塞主循环
- 失败提示分两档：链接类型不支持（直播间 / 番剧 / UP 主页）会说明只支持视频 / 图集 / 图文 / 音乐；其余失败（超时、下载失败、网关拒收、断线）统一一句话，原因只进日志

### Changed

- 启动横幅：`private.enabled = false` 但主人放行时显示「私聊仅主人可用」，不再误报「私聊已关闭」

## [0.2.0] - 2026-12-08

### Added

- 视频 / 图集 / 纯文字 / 音乐四类内容各自独立控制：`include` 决定发不发本体，`forward` 决定打包成聊天记录还是逐条发
- 打包模式下只剩一个内容时也打包成一条聊天记录（原来会退回单条消息）
- 视频的封面开关独立成 `cover`，图集 / 纯文字 / 音乐不再受它影响
- 新增 `show_card`：文字卡片本身可以关掉，关掉后只剩内容本体；卡片里显示什么仍由 `show_author` / `show_duration` / `show_link` 控制

### Changed

- **配置结构变更**：`[media_forward]` 下平铺的 `include_video` / `include_cover` / `include_images` / `forward` 迁移到 `[media_forward.video]` / `.images` / `.text` / `.audio` 子表；旧键失效，启动时打 warning 提示迁移

## [0.1.2] - 2026-12-06

### Fixed

- B 站短链 `bili2233.cn` 分享后完全没有反应（平台判定失败，消息被当普通文本丢弃）
- 补上 B 站国际版域名 `bilibili.tv`（`play/<id>/<id>`、`video/<id>`）

## [0.1.1] - 2026-12-06

### Added

- 配置热重载：改 `config.toml`、角色卡 `card.toml` / `persona.md` 后最多 30 秒自动生效，不用重启
- `general.log_level` 同样支持热切换
- 配置改坏时保留旧值并只警告一次，改好后自动恢复

### Changed

- 音乐分享的语音并入合并转发（实测聊天记录里可正常播放），不再单独多发一条

## [0.1.0] - 2026-12-05

首个可用版本。

### Added

- 解析 B 站 / 抖音的分享链接，按内容类型发回：视频、图集 / 图文、纯文字、音乐
- 合并转发输出：文字卡 + 封面 + 视频；图集每张图一个节点；长文按 2 万字拆节点
- 私聊与群聊同步支持，白名单默认拒绝（名单外不回、也不调模型）
- 同一条链接 300 秒内只处理一次；队列上限 3；解析 10 秒 / 下载 20 秒超时
- 角色卡 `roles/<id>/`：`card.toml` 话术池 + `persona.md` 人格
- 配置分层：`.env` 放机器与密钥，`config.toml` 放使用偏好（模板随仓库、实例不入库）
- 日志同时写控制台与 `logs/qq-pet.log`（1 MB × 3 份滚动）
- 双击启动：`启动.bat` / `run.bat` / `start-hidden.vbs`

[Unreleased]: https://github.com/HeartMemory/qq-pet/compare/v0.2.1...HEAD
[0.2.1]: https://github.com/HeartMemory/qq-pet/compare/v0.2.0...v0.2.1
[0.2.0]: https://github.com/HeartMemory/qq-pet/compare/v0.1.2...v0.2.0
[0.1.2]: https://github.com/HeartMemory/qq-pet/compare/v0.1.1...v0.1.2
[0.1.1]: https://github.com/HeartMemory/qq-pet/compare/v0.1.0...v0.1.1
[0.1.0]: https://github.com/HeartMemory/qq-pet/releases/tag/v0.1.0
