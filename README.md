# ysp-live｜轻量级电视直播网关

[![GitHub Stars](https://img.shields.io/github/stars/tmxk2020/ysp-live?style=for-the-badge&logo=github&label=STARS)](https://github.com/tmxk2020/ysp-live/stargazers)

> 为电视、手机及 IPTV 播放器打造的统一直播入口。整合多线路资源，兼顾**启动速度、播放稳定性与画面清晰度**，让直播管理更简单。

ysp-live 是一款基于 Docker 运行的轻量级直播网关，提供统一 M3U 订阅、线路调度、按需拉流和运行诊断等能力，适用于 OpenWrt 及常见 Linux 设备。

## 核心特性

### 流畅播放体验
- **快速换台**：优化频道请求与切换流程，减少等待时间。
- **多线路切换**：线路异常时自动切换备用线路，提升频道可用性。
- **高码率与 4K**：支持高码率线路及 4K/8K 频道，在快速启动与清晰画质之间取得平衡。
- **7 天回看**：订阅自带回看标签，兼容的播放器可直接回看近 7 天节目。
- **节目单**：订阅内置 EPG 节目单地址，播放器可直接显示节目指南。
- **央视与卫视**：覆盖央视、各大卫视等多个直播频道。
- **超高清频道**：新增「超高清」分组，包含央视 3 路（CCTV-4K、CCTV-16 4K、CCTV-8K）与 13 路卫视 4K（含河北卫视4K 试播源），位于「卫视」分组之后，原有央视/卫视分组保持不变。

### 灵活的资源调度
- **按需拉流**：根据实际播放需求获取直播流，减少不必要的上游连接。
- **并发控制**：对高码率线路进行并发管理，更合理地利用上游资源。
- **TS 缓存**：提供直播数据缓存能力，辅助改善播放连续性。

### 简单部署与管理
- **统一 M3U 订阅**：一个地址获取全频道列表，兼容常见直播播放器。
- **运行状态与诊断**：提供健康检查、频道状态及运行诊断信息，方便排查问题。
- **Docker 部署**：支持 Docker 环境及 host 网络模式，可部署于 OpenWrt 和常见 Linux 设备。

## 项目热度

通过 Star History 查看项目在 GitHub 上的 Star 增长趋势：

[![Star History Chart](https://api.star-history.com/svg?repos=tmxk2020/ysp-live&type=Date)](https://star-history.com/#tmxk2020/ysp-live&Date)

**如果您觉得项目对您有帮助，请给一个 Star 🌟，这是对我最大的鼓励！**

## 一键部署

在终端（SSH）中运行以下命令，即可通过 Docker 一键安装或更新到 GitHub 最新版本。

国内网络推荐（jsDelivr CDN，通常比 GitHub 直连更快）：

```sh
sh -c "$(wget -O- https://cdn.jsdelivr.net/gh/tmxk2020/ysp-live@main/install.sh)"
```

GitHub 直连：

```sh
sh -c "$(wget -O- https://raw.githubusercontent.com/tmxk2020/ysp-live/main/install.sh)"
```

> 安装脚本已针对国内网络做下载加速与自动切换；若脚本拉取失败，可改用上面的另一条命令，或手动 `git clone` 后执行 `docker compose up -d --build`。

## 访问入口

| 功能 | 地址 |
|---|---|
| 全频道 M3U 订阅 | `http://设备IP:8767/all.m3u` |
| 超高清分组订阅（16 路 / 20 条线路） | `http://设备IP:8767/all.m3u?group=超高清` |
| 海外扩展订阅（需华视界 token） | `http://设备IP:8767/overseas.m3u` |
| 健康检查 | `http://设备IP:8767/health` |
| 运行诊断 | `http://设备IP:8767/diag` |

将地址中的“设备IP”替换为运行 ysp-live 的设备局域网 IP。

## 更多内容请关注

- **大亨分享**：[项目主页 / 社区](https://tmxk.pp.ua)
- **Telegram 频道**：[TMXKの分享](https://t.me/tmxktg)
- **项目源码**：[GitHub - tmxk2020/ysp-live](https://github.com/tmxk2020/ysp-live)

## 华视界扩展线路（可选）

默认不启用，原有 64 路央视频/卫视逻辑保持不变；配置 `YSP_HSJ_TOKEN` 后，`/all.m3u` 末尾会额外追加华视界分组频道，海外分组另有独立订阅 `/overseas.m3u`。海外分组与国内频道互不影响，换台互不干扰。

### 获取 token

华视界 token 可通过以下任一方式获取：

1. **Telegram 机器人**：点击 [@DAHENGTMXK_BOT](https://t.me/DAHENGTMXK_BOT)，发送 `token` 即可获取。
2. **B站抽奖**：前往 [https://www.bilibili.com/toy/tmxktree/index.html](https://www.bilibili.com/toy/tmxktree/index.html) 抽奖获取。

> 拿到 token 后填入下方 `YSP_HSJ_TOKEN` 即可启用，token 属于个人凭据，请勿提交到仓库或公开分享。

### 启用方式

```sh
YSP_HSJ_TOKEN=你的token sh -c "$(wget -O- https://cdn.jsdelivr.net/gh/tmxk2020/ysp-live@main/install.sh)"
```

或在 `docker-compose.yml` 同目录新建 `.env`：

```
YSP_HSJ_TOKEN=你的token
```

### 订阅参数

| 参数 | 说明 |
|---|---|
| `/all.m3u` | 原有 64 路 + 华视界分组（默认） |
| `/all.m3u?hsj=0` | 只输出原有 64 路 |
| `/all.m3u?lines=main` | 只输出原有 64 路 |
| `/all.m3u?group=體育` | 只保留分组名包含该关键字的频道 |
| `/overseas.m3u` | 只输出华视界海外分组频道 |

### 环境变量

| 变量 | 默认 | 说明 |
|---|---|---|
| `YSP_HSJ_TOKEN` | 空 | 华视界清单 token，留空则关闭 |
| `YSP_HSJ_URL` | 内置地址 | 清单地址（`?token=` 形式），填了则优先于 `YSP_HSJ_TOKEN` |
| `YSP_HSJ_GROUPS` | 空 | 分组白名单，逗号分隔，例如 `港澳頻道,台灣頻道` |
| `YSP_HSJ_BLOCK` | 空 | 追加屏蔽的频道关键词，逗号分隔 |
| `YSP_HSJ_DEAD_TTL` | 1800 | 无信号频道隐藏秒数 |
| `YSP_HSJ_RELAY` | `overseas` | 海外分组是否经网关中转：`overseas` 海外中转、国内直连；`all` 全部中转；`0` 全部直连 |
| `YSP_HSJ_PROXY` | 空 | 海外分组中转时使用的 HTTP 代理，例如 `http://192.168.1.2:7890`；国内线路始终直连 |

### 可观看内容

启用后共 19 个分组、约 940 路频道：

- **港澳台**：港澳頻道、台灣頻道
- **国内补充**：大陸頻道、地方頻道（含各大卫视）
- **专题**：體育頻道、電影頻道、紀實頻道、少兒頻道、新聞頻道、音樂佛教
- **海外**：韩国、日本、马来、印度、英国、泰国、加拿大、俄罗斯、新加坡

频道附带台标，港澳台、大陆及专题分组已接入节目单（以实际匹配为准）。

> 海外频道能否正常播放取决于你的网络环境。

## 超高清频道（4K/8K）

「超高清」分组紧跟「卫视」分组之后，只收录 4K/8K 及以上频道，原有「央视」「卫视」分类及全部 64 路频道保持不变。

- **央视 3 路**：CCTV-4K 超高清、CCTV-16 4K、CCTV-8K 超高清
- **卫视 13 路**：北京卫视4K、辽宁卫视4K、东方卫视4K、江苏卫视4K、浙江卫视4K、江西卫视4K、山东卫视4K、湖南卫视4K、广东卫视4K、重庆卫视4K、贵州卫视4K、深圳卫视4K、河北卫视4K
- 天津卫视、四川卫视目前没有 4K 线路，不列入「超高清」分组（仍在「卫视」分组中）。

说明：

- 卫视 4K 地址自动获取并定时刷新，无需手动配置；河北卫视4K 目前为试播画面。
- **同频道多线路**：浙江、江苏、贵州、深圳各提供 2 条 4K 线路。订阅中同一频道以相同频道名连续列出，不添加「线路2」等后缀，方便支持同频道多线路的播放器自动归组；主线路异常时自动切换备用线路。
- **4K 台标**：卫视 4K 使用各自透明底 4K 台标（`/logos/<频道>4k.png`），央视 3 路沿用原有 4K/8K 台标。
- 订阅方式：`/all.m3u` 末尾自动追加「超高清」分组；`/all.m3u?group=超高清` 可单独获取该分组（共 20 条：16 路频道 + 4 条同频道线路）；`/all.m3u?k4=1` 仍只输出原有 3 路 4K/8K 频道。
- 超高清频道节目单标识（`tvg-id`）与对应高清频道一致。

## 免责声明

本项目仅供技术学习、个人研究及合法合规的技术交流使用。项目提供的是直播网关与播放管理功能，不提供、不存储也不保证任何第三方直播内容的合法性、准确性、持续可用性或完整性。用户应自行确认所使用的直播信号及内容来源具有合法授权，并遵守所在地法律法规及相关平台服务条款。因用户自行配置、传播、使用本项目或第三方内容而产生的任何责任与风险，由用户自行承担。项目按现状提供，作者不对服务中断、线路变化、播放效果或数据损失作出保证。

