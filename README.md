# 《万智牌：竞技场》(MTGA) macOS 一键简体中文汉化与全自动更新器

> **Magic: The Gathering Arena (MTGA) macOS Chinese Localization & Auto-Updater** — 专为 Mac（完美支持 **Apple Silicon M1/M2/M3/M4 原生 `arm64`** 与 Intel）打造的**零配置一键汉化 + 后台全自动更新工具**。

[![Platform: macOS](https://img.shields.io/badge/Platform-macOS%20(Apple%20Silicon%20%26%20Intel)-blue.svg)](#兼容性)
[![Game: MTG Arena](https://img.shields.io/badge/Game-MTG%20Arena%20(Steam%20%26%20Epic)-orange.svg)](#兼容性)
[![Latest Release](https://img.shields.io/github/v/release/hsjx945/mtga-mac-cn-auto-updater?label=Download%20Release)](https://github.com/hsjx945/mtga-mac-cn-auto-updater/releases/latest)

**一句话总结**：下载解压后只需**双击一次 `一键安装汉化.command`**，就会自动找到本机游戏目录、下载最新中文文本并转为 macOS 格式、修复 Mac 版界面中文缺字方块（`□`）、自动帮你把游戏语言切换为简体中文、并启用开机自启后台监听——以后游戏每次更新都能**弹窗一键全自动完成更新并带实时进度条**，再也不用手动找补丁包、手动替换文件！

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
   - 打开解压后的文件夹，直接双击 **`一键安装汉化.command`**（文件夹内也附带了纯文本版 [**`使用说明（先看这个）.txt`**](./使用说明（先看这个）.txt)）。
   - 如果 macOS 弹出“无法打开，因为无法验证开发者”：右键点击 `一键安装汉化.command` → 选择 **「打开」** → 再点 **「打开」**；或在终端执行 `xattr -dr com.apple.quarantine . && bash ./install.sh`。
3. **等待进度条走完**：
   - 程序会自动搜索游戏目录、安装依赖环境、实时下载最新汉化包并转化写入，**自动设置客户端语言为中文**，随后自动启动《万智牌：竞技场》。
   - 安装完成后，**你可以直接删除下载的文件夹**，所有运行文件已常驻在 `~/Library/Application Support/MTGA_CN_AutoUpdater/`。

---

## 为什么做这个工具？（对比传统 Mac 汉化补丁）

| 功能对比 | 传统手动 Mac 汉化包 | 本全自动汉化更新器 |
| --- | --- | --- |
| **游戏更新后** | 直接失效变回外文，必须等群里发新版 Mac 包 | **自动检测官方新清单并实时转换适配**，无需等专版 Mac 包 |
| **汉化文本来源** | 依赖人工不定期打包 | **自动对接在线汉化更新服务器**，第一时间同步最新牌面与活动文本 |
| **Apple Silicon (`arm64`) & 字体渲染** | 部分补丁要求替换 Intel `GameAssembly.dylib` 或出现缺字/阴影重影 | **不替换 `GameAssembly.dylib`**；自动启用 `Hiragino Sans GB` 消灭方块字（`□`），并**基于 Manifest 依赖图全量扫描清理全游戏字体材质的阴影重影与橙色外发光块** |
| **切换游戏语言** | 需进游戏手动改日语 | **安装/更新时自动写入语言偏好**，打开游戏直接显示简体中文 |
| **安装与更新体验** | 手动找 `Downloads/Raw`、`MTGA.app/Contents/Resources/Data` 覆盖 | **双击一次自动搜索目录**；后续更新带**原生 Cocoa 实时进度条**，全程无人值守 |
| **安全性与还原** | 忘记备份就只能重新校验全部游戏 | 每次修改前**自动备份官方原文件**，失败自动回滚，支持一键还原 |

---

## 日常使用方式

- **平时开游戏**：直接从 Steam 或 Epic 正常启动即可。
  - **版本与汉化均为最新**：后台静默检查通过，**不会有任何弹窗打扰**。
  - **游戏刚更新 / 在线服务器发布了新汉化**：仅弹出一次提示框告知原因，点击 **「立即一键更新汉化」**，弹出悬浮进度条自动完成下载、转换、重签名并自动重启游戏。
- **手动触发检查**：可随时双击 `~/Library/Application Support/MTGA_CN_AutoUpdater/手动检查更新汉化.command`。
- **一键卸载 / 还原官方原版**：双击仓库内的 **`一键卸载汉化.command`**（或运行 `bash ./uninstall.sh`），可选择还原官方原文件并移除后台服务。

---

## 兼容性

- **系统要求**：macOS 12 Monterey 及以上（已实测 Apple Silicon M1 / M2 / M3 / M4 与 Intel Mac）。
- **游戏渠道**：Steam 版（`AppID: 2141910`，支持默认目录及 `libraryfolders.vdf` 自定义多硬盘库）与 Epic Games 版（`/Users/Shared/Epic Games/MagicTheGathering`），并支持 Spotlight 自动查找。
- **运行环境**：需要 Python 3.10+（macOS 若已安装 Homebrew，安装脚本会在缺少 Python 时自动尝试安装）。

---

## 工作原理（技术架构）

1. **自动目录发现**：自动识别游戏根目录及对应的资源下载目录（Steam 为 `MTGA_Data/Downloads/`，Epic 为 `~/Library/Application Support/com.wizards.mtga/Downloads/`），并从最新 `Manifest*.mtga` 动态定位当前版本活跃的数据库和字体包文件名。
2. **动态中文文本注入**：拉取在线汉化源内的 `Raw_ClientLocalization.mtga` 与 `Raw_CardDatabase.mtga` 简体中文数据，按 `Key` 与 `LocId` 注入到当前版本的官方 SQLite 数据库 `jaJP` 栏中，完整保留官方表结构与 `enUS` 英文原版数据。
3. **跨版本中文字体移植与 CRC 修正**：通过 `UnityPy` 将 [assets/font_donor.tar.xz](./assets/font_donor.tar.xz) 中的 21 个核心中文字体资产移植至新版官方 `Bucket_Card.FieldFont_0`、`Bucket_Card.FontMaterialSettings_0` 与 `Fonts` 资源包中，并通过逆向计算 UnityFS CRC32 校验尾缀使输出文件与官方清单哈希完全一致，从而无需修改游戏二进制文件。
4. **Apple Silicon 动态字体回退与全量材质溢出修复**：同步修改 `Data/resources.assets`（更新 `LocLibraryData`）、`Data/sharedassets0.assets` 及 `Fonts` 资源包中的 4 个 `DynamicFallback` 字体配置，将其指向 macOS 内置简体中文字体 `Hiragino Sans GB` 并开启 `DynamicOS` 多图集模式，彻底解决缺字显示 `□` 的问题；同时基于 `Manifest` 依赖关系图**全量扫描** `resources.assets`、`sharedassets0.assets`、`FieldFont_0`、`Fonts` 及所有依赖 TMP 字体的界面/对局/轮抽/商店/徽章/计时器资源包并清理外发光与阴影参数、重算 UnityFS CRC，彻底消除文字重影与橙色外发光块。
5. **自动重签名与语言切换**：修改 `MTGA.app` 内部资产后自动执行 `codesign --force --sign -` 签名校验，并写入 `com.wizards.mtga` 偏好设置自动启用日语栏（简体中文）。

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
<summary><strong>2. 安装后游戏里还是英文怎么办？</strong></summary>

安装器会自动将客户端语言偏好设为日语栏（简体中文）。如果游戏内仍显示英文（例如被云端配置覆盖），只需在游戏右上角 **Settings（齿轮）→ Graphics / Language** 中选择 **日本語 (Japanese)** 即可。如果需要看英文原版牌面描述，也可随时切回 English。
</details>

<details>
<summary><strong>3. 为什么汉化后部分牌面或提示显示正确，不会导致卡顿？</strong></summary>

本工具不替换 `GameAssembly.dylib`，保持 Apple Silicon 原生 `arm64` 指令集运行；同时仅更新当前版本的汉化字段与字体图集，不修改游戏网络通讯逻辑。
</details>

<details>
<summary><strong>4. 如果游戏大更新导致本地还没下载完新资源就弹窗怎么办？</strong></summary>

若游戏启动后仍在游戏内下载官方补丁，更新器检测到缺失最新资源时会自动跳过或提示先让官方更新下载完毕；你也可以在官方下载完成后运行 `~/Library/Application Support/MTGA_CN_AutoUpdater/手动检查更新汉化.command`。
</details>

<details>
<summary><strong>5. 如何彻底恢复官方原版或查看日志？</strong></summary>

- **还原**：双击 `一键卸载汉化.command` 选择「还原官方原版并卸载」，或直接在 Steam 验证游戏文件完整性。
- **日志位置**：`~/Library/Application Support/MTGA_CN_AutoUpdater/updater.log` 与 `launchd.log`。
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
├── install.sh                    # 安装脚本（自动寻址、环境部署、编译进度窗口、注册 LaunchAgent）
├── uninstall.sh                  # 卸载脚本
├── assets/
│   └── font_donor.tar.xz         # 归档的中文字体母本（1.66 MB，支持跨版本自动移植）
└── src/
    ├── mtga_auto_cn.py           # 核心检测、文本注入、字体移植、动态字体修复、CRC修正与监听引擎
    └── progress_ui.m             # 原生 macOS Cocoa 悬浮实时进度条窗口
```

---

## 特别鸣谢（致谢前人汉化与社区贡献）

本项目的存在完全建立在历代 MTGA 中文社区前辈与维护者的无私付出之上。本项目本身仅负责 macOS 端的自动化寻址、格式转换、字体兼容与无人值守更新链路，所有核心中文译文与字体成果均归功于以下原作者与贡献者，在此致以最诚挚的感谢：

- **晨曦之光**：MTGA 汉化 MOD 的原作者与长期维护者，奠定了客户端与卡牌汉化库及中文字体图集的核心基础。
- **lieyanqzu**：Windows 端 BepInEx「理论不失效汉化 MOD」及 `MtgaModUpdater` 自动更新工具作者；本项目对接的在线汉化版本更新源正得益于其持续维护的更新链路。
- **雾谣@武汉云岭雀庄**：为汉化包在线自动更新提供云存储与高速分发服务支持。
- **蝶翼的女橡柱**：为上游汉化 MOD 做出重要代码贡献。
- **全体社区译者与校对成员**：感谢 **益姐、龙群、老对决群群友、NGA 群群友、ParaTranz 汉化项目成员** 长期以来对新系列卡牌文本、机制术语与活动界面文本的翻译和润色。

---

## 免责声明

- 本工具仅在本地修改游戏客户端显示文本与字体资源，供中文玩家学习与交流使用。使用任何第三方客户端资源修改工具均存在一定风险，请勿将修改后的游戏日志文件发送给官方客服；本项目开源代码与脚本可随时通过一键卸载或 Steam 校验完整还原。
