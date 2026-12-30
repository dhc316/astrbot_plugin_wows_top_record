# 战舰世界·单船最高纪录榜 (`astrbot_plugin_wows_top_record`)

查询《战舰世界》账号的**单船历史最高纪录榜单**（支持自定义 TOP 1–20），覆盖单场伤害、基础经验、击沉、击落飞机、点亮敌舰与潜在伤害。直连 Wargaming / Lesta 官方公开 API，自动展示**亚服原版未和谐中文船名**（`zh_sg`）与官方战舰图鉴立绘，并输出高清典藏海报图片。

> **口径说明**：受 Wargaming 官方 API 限制（官方不提供全历史逐场战斗日志），本榜单基于各艘战舰随机战（PvP）的历史单场峰值统计，**每艘战舰最多收录一条最高纪录**，并非该账号历史全部场次的 Top 排行；同时会展示账号级总最高纪录作对照。

## 特性一览

- **多维指标 TOP 1–20**：支持单场伤害、单场经验（默认按战舰高账 `÷ 1.65` 换算基础经验，可在配置中切换为 API 原始值）、击沉、击落、点亮、潜在伤害。
- **亚服原版中文船名 + 高清立绘**：自动缓存 Vortex `zh_sg` 亚服原版未和谐中文船名（如 `大和`、`萨摩`、`白龙`、`赤龙`、`信浓`、`猫鲨` 等）与 WG 官方战舰图鉴；加值/特种战舰以纯金色船名标示。
- **零外部渲染依赖**：纯 Pillow 本地渲染瓷白鎏金领奖台 + 排行榜卡片，内置开源思源黑体（OFL），在无中文字体的 Linux / Docker 容器中同样清晰无乱码。
- **广泛版本兼容**：兼容 **AstrBot `>=3.4.0,<5`**（覆盖 v3.4 / v3.5 与 v4.x）及 **Python `>=3.10`**，支持环境变量代理（`HTTP_PROXY` / `HTTPS_PROXY`）。

## 安装方法

在 AstrBot 插件市场 / 插件管理中选择「通过 GitHub 仓库安装」，填入：

```text
https://github.com/dhc316/astrbot_plugin_wows_top_record
```

安装完成后，在插件配置中填入您的 Wargaming `application_id`（前往 [Wargaming 开发者平台](https://developers.wargaming.net) 免费申请，也可通过环境变量 `WOWS_WG_APP_ID` 提供）。如需查询俄服，可额外填写 `lesta_application_id`。

## 指令用法

支持 `/wws` 与 `/wows` 两种指令前缀：

```text
/wws 帮助                         # 查看高清指令帮助卡
/wws 绑定 亚服 你的昵称            # 绑定个人游戏账号（支持 /wws bind）
/wws 解绑                         # 解除当前绑定（支持 /wws unbind）
/wws me 伤害 10                   # 查询已绑定账号的单船伤害 TOP 10（N=1~20，可省略默认 10）
/wws 亚服 dhc316 经验 20           # 直接查询任意玩家的指定指标 TOP 20
```

| 参数 | 支持写法 |
| --- | --- |
| **服务器** | `亚服` / `asia`、`欧服` / `eu`、`美服` / `na`、`俄服` / `ru` |
| **指标** | `伤害` / `damage` / `dmg`、`经验` / `xp` / `exp`、`击沉` / `frags`、`击落` / `planes`、`点亮` / `spotted`、`潜在伤害` / `agro` |

## 配置项

| 配置项 | 默认值 | 说明 |
| --- | --- | --- |
| `application_id` | `""` | Wargaming 开发者 `application_id`（亚/欧/美服） |
| `lesta_application_id` | `""` | Lesta 开发者 `application_id`（俄服，可选） |
| `default_top_n` | `10` | 未填写条数时的默认榜单数量（1–20） |
| `xp_display_mode` | `"base_165"` | `base_165`（默认 `÷ 1.65` 换算基础经验）或 `raw`（API 原始值） |
| `ship_cache_ttl_hours` | `24` | 战舰百科与 `zh_sg` 船名本地缓存有效期（小时） |
| `use_zh_sg_names` | `true` | 优先使用亚服原版未和谐中文船名，失败自动回退 PAPI |
| `request_timeout_sec` | `30` | 单次 API 请求超时时间（秒） |

## 开源许可

本项目采用 MIT License；内置字体 `assets/fonts/NotoSansSC-Regular.otf` 采用 SIL Open Font License 1.1（OFL）。
