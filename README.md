<p align="center">
  <img src="logo.png" alt="战舰世界·单船最高纪录榜 Logo" width="128" height="128" style="border-radius: 24px;">
</p>

# 战舰世界·单船最高纪录榜 (`astrbot_plugin_wows_top_record`)

![CI](https://github.com/dhc316/astrbot_plugin_wows_top_record/actions/workflows/ci.yml/badge.svg)
![AstrBot](https://img.shields.io/badge/AstrBot-%3E%3D3.4.0%2C%3C5-2563eb)
![Python](https://img.shields.io/badge/Python-%3E%3D3.10-0ba99b)
![License](https://img.shields.io/badge/License-MIT-64748b)

查询《战舰世界》账号的**单船历史最高纪录榜单**（支持自定义 TOP 1–20 与等级 / 舰种 / 系别筛选）以及**单船六维巅峰档案**，覆盖单场伤害、基础经验、击沉、击落飞机、点亮敌舰与潜在伤害。直连 Wargaming / Lesta 官方公开 API，自动拉取**亚服原版未和谐中文船名**（`zh_sg`）与 WG 官方战舰图鉴立绘，在本地零依赖渲染高清典藏海报（亦支持纯文本模式与出图失败自动降级）。

> **数据口径说明**：受 Wargaming 官方 API 限制（官方不提供全历史逐场战斗日志），本榜单基于各艘战舰随机战（PvP）的历史单场峰值字段统计，**每艘战舰最多收录一条最高纪录**，并非历史全部场次的排行；榜单顶部同时展示账号级历史最高值供对照。

---

## 效果预览

### 1. 单船伤害 TOP 10（瓷白鎏金领奖台 + 战舰图鉴表）

![单船伤害 TOP 10 预览](docs/screenshots/records-damage.png)

### 2. 条件筛选榜单（例：`/wws me 伤害 10 T10 驱逐舰`）

![条件筛选 TOP 10 预览](docs/screenshots/records-filtered.png)

### 3. 单船六维巅峰档案（例：`/wws me 船 猫鲨`）

![单船巅峰档案预览](docs/screenshots/ship-profile.png)

### 4. 单船基础经验 TOP 5（默认按高账 ÷ 1.65 换算，加值 / 特种船金色船名）

![单船经验 TOP 5 预览](docs/screenshots/records-xp.png)

### 5. 高清指令帮助卡（`/wws 帮助`）

![指令帮助卡预览](docs/screenshots/help-card.png)

---

## 核心特性

- **多维历史单船纪录（TOP 1–20）**：支持 `伤害`、`经验`（默认按战舰高账 `÷ 1.65` 换算基础经验，可在配置中切换为 `raw` API 原始值）、`击沉`、`击落`、`点亮`、`潜在伤害`。
- **灵活组合筛选（v2.1 新增）**：支持按 **等级**（`T8` / `T8-T10` / `超战`）、**舰种**（`战列` / `巡洋` / `驱逐` / `航母` / `潜艇`）、**系别**（`日系` / `美系` / `德系` 等）任意组合筛选单船纪录榜。
- **单船六维巅峰档案（v2.1 新增）**：发送 `/wws me 船 <船名>` 即可查看单艘战舰的随机战生涯场均（场次 / 胜率 / 存活率 / 场均伤害 / 场均击沉 / 主炮命中）与全六维单场历史峰值，支持模糊匹配与多舰消歧提示。
- **并行拉取 & 纯文本兜底（v2.1 新增）**：账号概览与战舰战绩通过 `asyncio.gather` 并行拉取；新增 `result_style`（`image` / `text`）配置，出图失败时自动无缝降级为结构化纯文本。
- **亚服原版未和谐中文船名**：自动通过 Vortex `zh_sg` 词典缓存原版简体船名（如 `大和`、`萨摩`、`白龙`、`赤龙`、`信浓`、`猫鲨` 等），并在启动后后台静默预热，拉取失败时自动回退官方 PAPI。
- **官方高清立绘 + 鎏金加值标识**：自动缓存 WG 官方战舰侧视图，离线/缺图自动绘制极简舰船剪影；加值与特种战舰使用纯金色字体区分，界面干净清爽。
- **零浏览器依赖 & 自带中文字体**：纯 Pillow 本地出图，内置开源思源黑体（SIL OFL 1.1），在最小化 Linux / Docker 容器中同样清晰无方块乱码。
- **新老版本全兼容**：适配 **AstrBot `>=3.4.0,<5`**（自动兼容 v3.4 / v3.5 `@register` 与懒初始化、v4.x 自动发现与 `StarTools`）及 **Python `>=3.10`**，内置支持 `HTTP_PROXY` / `HTTPS_PROXY` 环境变量代理。

---

## 安装与配置

### 1. 安装插件

要求：AstrBot **`>=3.4.0,<5`**、Python **`>=3.10`**。

在 AstrBot 插件管理中选择「通过 GitHub 仓库安装」，填入：

```text
https://github.com/dhc316/astrbot_plugin_wows_top_record
```

### 2. 配置官方 API Key

前往 [Wargaming 开发者平台](https://developers.wargaming.net) 免费创建应用获取 `application_id`，在 AstrBot 插件配置面板填入（或通过环境变量 `WOWS_WG_APP_ID` 提供）。如需查询俄服（`api.korabli.su`），可额外填写 `lesta_application_id`。

| 配置项 | 默认值 | 说明 |
| --- | --- | --- |
| `application_id` | `""` | Wargaming 开发者 `application_id`（亚 / 欧 / 美服） |
| `lesta_application_id` | `""` | Lesta 开发者 `application_id`（俄服，可选） |
| `default_top_n` | `10` | 未指定条数时的默认榜单数量（1–20） |
| `xp_display_mode` | `"base_165"` | `base_165`（默认 `÷ 1.65` 换算基础经验）或 `raw`（API 原始值） |
| `result_style` | `"image"` | `image`（渲染高清海报，失败自动降级纯文本）或 `text`（纯文本输出） |
| `ship_cache_ttl_hours` | `24` | 舰船百科与 `zh_sg` 船名词典本地缓存时长（小时） |
| `use_zh_sg_names` | `true` | 优先使用亚服原版未和谐中文船名 |
| `request_timeout_sec` | `30` | 单次 API 请求超时时间（秒） |

---

## 指令用法

支持 `/wws` 与 `/wows` 两种指令前缀：

```text
/wws 帮助                                # 显示高清指令帮助卡
/wws 绑定 亚服 你的昵称                   # 绑定个人游戏账号（支持 /wws bind）
/wws 解绑                                # 解除当前绑定（支持 /wws unbind）
/wws me 伤害 10                          # 查询已绑定账号的单船伤害 TOP 10（N=1~20，可省略默认 10）
/wws me 伤害 10 T8-T10 驱逐舰             # 组合筛选：仅看 T8–T10 驱逐舰伤害 TOP 10
/wws 亚服 dhc316 经验 10 美系 巡洋舰      # 直接查询任意玩家的指定条件 TOP 10
/wws me 船 猫鲨                          # 查询已绑定账号单艘战舰的六维巅峰档案（亦可用 ship）
/wws 亚服 dhc316 船 岛风                 # 查询任意玩家单艘战舰的六维巅峰档案
```

| 参数 | 支持写法 |
| --- | --- |
| **服务器** | `亚服` / `asia`、`欧服` / `eu`、`美服` / `na`、`俄服` / `ru` |
| **指标** | `伤害` / `damage` / `dmg`、`经验` / `xp` / `exp`、`击沉` / `frags`、`击落` / `planes`、`点亮` / `spotted`、`潜在伤害` / `agro` |
| **筛选等级** | `T1`–`T10`、`1级`–`10级`、罗马数字 `I`–`X`、`超战` / `★`、区间如 `T8-T10` / `8-10` |
| **筛选舰种** | `战列` / `BB`、`巡洋` / `CA` / `CL`、`驱逐` / `DD`、`航母` / `CV`、`潜艇` / `SS` |
| **筛选系别** | `日系`、`美系`、`苏系`、`德系`、`英系`、`法系`、`意系`、`泛亚`、`欧洲`、`泛美`、`英联邦`、`荷兰`、`西班牙` |

---

## 开发与测试

```shell
python -m unittest discover -s tests -v
```

仓库包含 **87 项单元测试与 AstrBot 集成测试**（通过 GitHub Actions 在 Python 3.10 & 3.12 自动运行），覆盖指令解析、筛选与单船档案、API 重试、Vortex `zh_sg` 缓存、绑定存储并发安全、卡片渲染与纯文本降级。

## 开源许可

本项目代码采用 [MIT License](LICENSE)；内置字体 `assets/fonts/NotoSansSC-Regular.otf` 采用 SIL Open Font License 1.1（详见 [OFL.txt](assets/fonts/OFL.txt)）。
