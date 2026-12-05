# 《万智牌：竞技场》(MTGA) macOS 一键简体中文汉化、自动更新与 17Lands 轮抽助手

> **Magic: The Gathering Arena (MTGA) macOS Chinese Localization, Auto-Updater & 17Lands Draft Helper** — 专为 Mac（完美支持 **Apple Silicon M1/M2/M3/M4 原生 `arm64`** 与 Intel）打造的**零配置一键简体中文汉化 + 后台全自动更新 + 菜单栏功能开关 + 17Lands 轮抽评分悬浮窗**。

[![Platform: macOS](https://img.shields.io/badge/Platform-macOS%20(Apple%20Silicon%20%26%20Intel)-blue.svg)](#兼容性)
[![Game: MTG Arena](https://img.shields.io/badge/Game-MTG%20Arena%20(Steam%20%26%20Epic)-orange.svg)](#兼容性)
[![Latest Release](https://img.shields.io/github/v/release/hsjx945/mtga-mac-cn-auto-updater?label=Download%20Release)](https://github.com/hsjx945/mtga-mac-cn-auto-updater/releases/latest)

**一句话总结**：下载解压后只需**双击一次 `一键安装汉化.command`**，就会自动定位本机游戏、实时拉取最新中文翻译并转为 macOS 格式、消灭方块缺字（`□`）与字体重影橙色发光块、自动将游戏语言切换为简体中文；同时在右上角菜单栏常驻「**MTGA汉化**」图标，无需进游戏修改二进制，即可一键开关 **卡牌系列/稀有度显示**、**17Lands 轮抽评分悬浮窗**、**自定义卡牌备注 (`memo.json`)**、**剪贴板卡表「中文 ↔ 英文」一键互转** 与 **对局掉线检测提示**。

---

## 快速下载与一键安装（仅需 3 步）

### 前置条件
- 已在 Mac 上安装《万智牌：竞技场》（Steam 或 Epic Games 版），且**至少正常启动过一次游戏**（让游戏完成官方基础资源下载）。

### 安装步骤

1. **下载安装包**（任选一种）：
   - **推荐（直接下载发布版压缩包）**：前往 [**Releases 最新版本页面**](https://github.com/hsjx945/mtga-mac-cn-auto-updater/releases/latest) 下载 `MTGA-Mac-CN-AutoUpdater-*.zip` 并解压。
   - 或在终端克隆仓库：
     ```bash
     git clone https://github.com/hsjx945/mtga-mac-cn-auto-updater.git
     cd mtga-mac-cn-auto-updater
     ```
2. **双击运行一键安装**：
   - 打开解压后的文件夹，直接双击 **`一键安装汉化.command`**（安装包内附带纯文本 [**`使用说明（先看这个）.txt`**](./使用说明（先看这个）.txt)）。
   - 如果 macOS 弹出“无法打开，因为无法验证开发者”：右键点击 `一键安装汉化.command` → 选择 **「打开」** → 再点 **「打开」**；或在终端执行 `xattr -dr com.apple.quarantine . && bash ./install.sh`。
3. **等待进度条走完**：
   - 程序会自动搜索游戏目录、安装依赖环境、实时下载最新汉化包并转化写入，**自动设置客户端语言为中文**，编译启动原生菜单栏助手，随后自动启动《万智牌：竞技场》。
   - 安装完成后，**你可以直接删除下载的文件夹**，所有运行文件已常驻在 `~/Library/Application Support/MTGA_CN_AutoUpdater/`。

---

## v1.1.0 菜单栏助手功能一览（全部支持随时开关）

安装完成后，屏幕右上角 macOS 菜单栏会出现「**MTGA汉化**」图标，所有辅助功能均可按需自由开启或关闭：

1. **🃏 牌面显示系列 / 稀有度 / 编号（底部画师栏，不占规则框）**
   - 开启后会在每张牌最底部黑色边框画师栏前紧凑显示 `系列 稀有度 #编号 · 画师名`（例如 `PIO 稀有 #63 · Karl Kopinski`），完全不修改异能规则框正文，高度还原实体万智牌排版。
   - 全程采用独立备份映射写入本地卡牌库，**关闭开关后一键还原为官方纯净牌面**，无需重新下载游戏文件。
2. **📊 17Lands 轮抽 / 轮抓评分实时悬浮窗（原生 macOS 置顶半透明 HUD）**
   - 监听本地 `Player.log`，在**真人轮抽 (PremierDraft)、传统轮抽 (TradDraft)、快速轮抓 (QuickDraft)、选两张轮抓 (PickTwoDraft)** 选牌时自动弹出：
     - **中文卡名 + 英文原名 + 稀有度着色 + 颜色标识 + 起手/抓到胜率 (GIHWR)、提升值 (IWD)、平均抓位 (ATA)**。
     - **高级轮抽评分开关**：根据已选牌库**自动推断当前色组**（如 `WU 蓝白`）并请求该色组胜率，数值优于系列均值显示绿色、劣于均值显示红色。
     - 完整支持原版全部设置：**快抓强制使用真人轮抓数据 (`AlwaysPremier`)**、**玩家分段筛选 (`all / top / middle / bottom`)**、**样本量最低阈值 (`0 / 100 / 200 / 500`)**。
     - ⚠️ **前置要求**：使用 17Lands 自动选牌识别，请在游戏中打开 **设置 (齿轮) → 账号 (Account) → 勾选「详细日志（插件支持） / Detailed Logs (Plugin Support)」**。也可随时点击菜单栏「预览轮抽评分悬浮窗（示例包）」直接体验效果。
3. **📝 自定义卡牌备注 (`memo.json`)**
   - 完全兼容 Windows 汉化 MOD 的 `memo.json` 格式（`[{"name":"Lightning Bolt","memo":"..."}]`）。
   - 菜单栏可一键打开编辑 `~/Library/Application Support/MTGA_CN_AutoUpdater/memo.json`，开启开关后既可写入游戏牌面，也会在 17Lands 轮抽悬浮窗实时展示。
4. **📋 剪贴板卡表「中文 ↔ 英文」一键互转**
   - 解决游戏汉化后导出卡组全是中文、无法导入 MTGGoldfish / 17Lands / Untapped 等外网，或从国外网站复制英文卡表转回中文归档的痛点。
   - 在游戏内点击导出套牌（或复制任意卡表）后，点一次菜单栏 **「剪贴板卡表：中文 → 英文」**（或反向转换），1 秒内原地替换为对应语言卡表并直接粘贴即可。
5. **🔌 对局掉线检测弹窗提示**
   - 后台静默分析对局连接状态日志，检测到异常掉线或连接中断时立即弹出 macOS 系统通知，提醒按 Ctrl 测试是否已掉线以便及时重连。

---

## 为什么做这个工具？（对比传统 Mac 汉化补丁）

| 功能对比 | 传统手动 Mac 汉化包 | 本全自动汉化更新器 + 助手 |
| --- | --- | --- |
| **游戏更新后** | 直接失效变回外文，必须等群里发新版 Mac 包 | **自动检测官方新清单并实时转换适配**，无需等专版 Mac 包 |
| **汉化文本来源** | 依赖人工不定期打包 | **自动对接在线汉化更新服务器**，第一时间同步最新牌面与活动文本 |
| **Apple Silicon (`arm64`) & 字体渲染** | 部分补丁要求替换 Intel `GameAssembly.dylib` 或出现缺字/阴影重影 | **不替换 `GameAssembly.dylib`**；自动启用 `Hiragino Sans GB` 消灭方块字（`□`），并**基于 Manifest 依赖图全量扫描清理全游戏字体材质的阴影重影与橙色外发光块** |
| **辅助增强功能** | Mac 版通常缺少轮抽评分、卡表导出转换、牌面稀有度查看 | **原生菜单栏自带 17Lands 轮抽悬浮窗、系列/稀有度显示、卡牌备注、卡表中英互转、掉线提醒**，且可随时独立开关 |
| **切换游戏语言** | 需进游戏手动改日语 | **安装/更新时自动写入语言偏好**，打开游戏直接显示简体中文 |
| **安全性与还原** | 忘记备份就只能重新校验全部游戏 | 每次修改前**自动备份官方原文件**，失败自动回滚，支持一键还原 |

---

## 兼容性

- **系统要求**：macOS 12 Monterey 及以上（已实测 Apple Silicon M1 / M2 / M3 / M4 与 Intel Mac）。
- **游戏渠道**：Steam 版（`AppID: 2141910`，支持默认目录及 `libraryfolders.vdf` 自定义多硬盘库）与 Epic Games 版（`/Users/Shared/Epic Games/MagicTheGathering`），并支持 Spotlight 自动查找。
- **运行环境**：需要 Python 3.10+（macOS 若已安装 Homebrew，安装脚本会在缺少 Python 时自动尝试安装）。

---

## 工作原理（技术架构）

1. **自动目录发现**：自动识别游戏根目录及对应的资源下载目录（Steam 为 `MTGA_Data/Downloads/`，Epic 为 `~/Library/Application Support/com.wizards.mtga/Downloads/`），并从最新 `Manifest*.mtga` 动态定位当前版本活跃的数据库和字体包文件名。
2. **动态中文文本注入与可逆牌面扩展**：拉取在线汉化源内的 `Raw_ClientLocalization.mtga` 与 `Raw_CardDatabase.mtga` 简体中文数据，按 `Key` 与 `LocId` 注入到当前版本的官方 SQLite 数据库 `jaJP` 栏中，完整保留官方表结构与 `enUS` 英文原版数据；当开启牌面系列/稀有度或 `memo.json` 备注时，利用独立映射表和高位 `LocId`（`>= 900000000`）可逆写入并在关闭时无损还原。
3. **跨版本中文字体移植与 CRC 修正**：通过 `UnityPy` 将 [assets/font_donor.tar.xz](./assets/font_donor.tar.xz) 中的 21 个核心中文字体资产移植至新版官方 `Bucket_Card.FieldFont_0`、`Bucket_Card.FontMaterialSettings_0` 与 `Fonts` 资源包中，并通过逆向计算 UnityFS CRC32 校验尾缀使输出文件与官方清单哈希完全一致，从而无需修改游戏二进制文件。
4. **Apple Silicon 动态字体回退与全量材质溢出修复**：同步修改 `Data/resources.assets`（更新 `LocLibraryData`）、`Data/sharedassets0.assets` 及 `Fonts` 资源包中的 4 个 `DynamicFallback` 字体配置，将其指向 macOS 内置简体中文字体 `Hiragino Sans GB` 并开启 `DynamicOS` 多图集模式，彻底解决缺字显示 `□` 的问题；同时基于 `Manifest` 依赖关系图**全量扫描** `resources.assets`、`sharedassets0.assets`、`FieldFont_0`、`Fonts` 及所有依赖 TMP 字体的界面/对局/轮抽/商店/徽章/计时器资源包并清理外发光与阴影参数、重算 UnityFS CRC，彻底消除文字重影与橙色外发光块。
5. **原生 macOS 菜单栏与 17Lands 轮抽 HUD**：通过零依赖 Objective-C Cocoa 原生应用 (`mtga_helper_ui`) 与后台 Python 引擎 (`mtga_assistant.py`) 双向通信，不注入游戏进程即可实现 17Lands 轮抽自动查表、色组推断、悬浮窗展示、剪贴板卡表中英互转与断线监控。
6. **自动重签名与语言切换**：修改 `MTGA.app` 内部资产后自动执行 `codesign --force --sign -` 签名校验，并写入 `com.wizards.mtga` 偏好设置自动启用日语栏（简体中文）。

---

## 常见问题 (FAQ)

<details>
<summary><strong>1. 双击「一键安装汉化.command」提示“无法验证开发者”或“没有权限”？</strong></summary>

这是 macOS 的 Gatekeeper 安全机制导致。右键点击 `一键安装汉化.command` 选择 **「打开」**，在弹窗里再次点击 **「打开」** 即可；或者在终端进入该目录执行：
```bash
xattr -dr com.apple.quarantine . && bash ./install.sh
```
</details>

<details>
<summary><strong>2. 进入轮抽后 17Lands 悬浮窗没有自动弹出怎么办？</strong></summary>

1. 确认游戏内已打开 **「设置 → 账号 → 详细日志（插件支持） / Detailed Logs」**，修改后需重开一次游戏生效（在菜单栏下拉顶部可直接看到当前详细日志状态）。
2. 确认菜单栏中 **「17Lands 轮抽评分悬浮窗」** 已勾选。
3. 可先点击菜单栏 **「预览轮抽评分悬浮窗（示例包）」** 检查悬浮窗与网络访问是否正常。
</details>

<details>
<summary><strong>3. 为什么不把辅助开关做到游戏里的「设置」界面内？</strong></summary>

macOS 版 MTGA 是 Apple Silicon 原生 IL2CPP 编译的机器码，不通过修改游戏可执行文件（会破坏签名且有封号风险）无法改动游戏内部菜单界面；因此我们采用了苹果生态最安全稳妥的 **原生 macOS 菜单栏状态图标 + 置顶非激活悬浮窗**，零注入、零封号风险，同时所有功能都能随时开关。
</details>

<details>
<summary><strong>4. 安装后游戏里还是英文怎么办？</strong></summary>

安装器会自动将客户端语言偏好设为日语栏（简体中文）。如果游戏内仍显示英文（例如被云端配置覆盖），只需在游戏右上角 **Settings（齿轮）→ Graphics / Language** 中将语言选为 **日本語 (Japanese)** 即可。如果需要看英文原版牌面描述，也可随时切回 English。
</details>

<details>
<summary><strong>5. 如何彻底恢复官方原版或查看日志？</strong></summary>

- **一键卸载 / 还原**：双击 `一键卸载汉化.command` 选择「还原官方原版并卸载」，或直接在 Steam 验证游戏文件完整性。
- **日志位置**：`~/Library/Application Support/MTGA_CN_AutoUpdater/`（`updater.log`、`launchd.log`、`assistant.log`）。
</details>

---

## 项目结构

```text
mtga-mac-cn-auto-updater/
├── 一键安装汉化.command          # 双击一键安装入口
├── 一键卸载汉化.command          # 双击一键卸载 / 还原入口
├── 使用说明（先看这个）.txt      # 安装包内附带的纯文本详细使用说明
├── README.md                     # GitHub 主说明文档
├── llms.txt                      # 面向 AI 搜索引擎的结构化项目索引 (GEO)
├── install.sh                    # 安装脚本（自动寻址、环境部署、编译原生 UI、注册 LaunchAgent）
├── uninstall.sh                  # 卸载脚本
├── assets/
│   ├── font_donor.tar.xz         # 归档的中文字体母本（1.66 MB，支持跨版本自动移植）
│   └── memo.json.template        # 自定义卡牌备注模板
└── src/
    ├── mtga_auto_cn.py           # 核心检测、文本注入、可逆牌面扩展、字体移植、阴影修复、CRC修正与监听引擎
    ├── mtga_assistant.py         # Player.log 监听、17Lands 轮抽引擎、卡表中英互转、掉线提醒后台
    ├── mtga_helper_ui.m          # 原生 macOS Cocoa 菜单栏图标与 17Lands 轮抽悬浮窗
    └── progress_ui.m             # 原生 macOS Cocoa 悬浮实时进度条窗口
```

---

## 特别鸣谢（致谢前人汉化与社区贡献）

本项目的存在完全建立在历代 MTGA 中文社区前辈与维护者的无私付出之上。本项目本身仅负责 macOS 端的自动化寻址、格式转换、字体兼容、原生菜单栏 UI 与无人值守更新链路，所有核心中文译文与字体成果均归功于以下原作者与贡献者，在此致以最诚挚的感谢：

- **晨曦之光**：MTGA 汉化 MOD 的原作者与长期维护者，奠定了客户端与卡牌汉化库及中文字体图集的核心基础。
- **lieyanqzu**：Windows 端 BepInEx「理论不失效汉化 MOD」及 `MtgaModUpdater` 自动更新工具作者；本项目对接的在线汉化版本更新源，以及牌面系列/稀有度、`memo.json`、17Lands 轮抽评分、卡表转换与掉线检测等功能灵感均源自其优秀项目。
- **雾谣@武汉云岭雀庄**：为汉化包在线自动更新提供云存储与高速分发服务支持。
- **蝶翼的女橡柱**：为上游汉化 MOD 做出重要代码贡献。
- **全体社区译者与校对成员**：感谢 **益姐、龙群、老对决群群友、NGA 群群友、ParaTranz 汉化项目成员** 长期以来对新系列卡牌文本、机制术语与活动界面文本的翻译和润色。

---

## 免责声明

- 本工具仅在本地修改游戏客户端显示文本与字体资源，并通过读取公开日志文件提供独立悬浮窗辅助，供中文玩家学习与交流使用。使用任何第三方客户端资源修改工具均存在一定风险，请勿将修改后的游戏日志文件发送给官方客服；本项目开源代码与脚本可随时通过一键卸载或 Steam 校验完整还原。
