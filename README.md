# 映序 Yingxu

Windows 轻量剪辑工作台，按剪映时间线整理分集素材、拆分草稿、预览成片，并支持剧梦视频超分与回套。窗口和命令行共用任务记录。

**当前版本 6.0.0 · Windows x64**　[下载与版本记录](https://github.com/777wish/yingxu/releases/latest) · [CLI 使用说明](docs/cli.md) · [Agent 技能](yingxu-agent/SKILL.md)

## 6.0 更新

- 已确认的时间线可先提交超分。其他时间线在后台核验，核验期间暂停写回。新增的付费项目单独确认。
- 重复扫描会复用仍然有效的引用记录。影响某条时间线的剪辑、素材映射或文件发生变化时，重新核验有关引用。
- Agent 可用 `enhance --auto-replace --verified-only` 或 `replace --verified-only` 限定处理范围。请查看返回的 `skipped`，这些条目仍需核实。
- 下载、校验和备份替换按条处理，单条异常会单独记录。

## 交给 Agent 部署

把下面这句话发给能在 Windows 上执行命令的 Agent。

> 请按 https://raw.githubusercontent.com/777wish/yingxu/main/INSTALL.md 自动安装映序、CLI 和 Agent 技能，完成自检后告诉我结果。

已安装 Node.js 18+ 时，也可以直接在 PowerShell 运行

```powershell
npx.cmd --yes https://codeload.github.com/777wish/yingxu/tar.gz/refs/heads/main
```

没有 Node.js 也可以使用[独立安装程序](https://github.com/777wish/yingxu/releases/download/v6.0.0/Yingxu-Setup-6.0.0.exe)。[部署说明](INSTALL.md) 提供校验值、默认位置和自检方法。

## 选择下载文件

| 文件 | 适用场景 |
| --- | --- |
| `Yingxu-Setup-6.0.0.exe` | 在线安装，自动核对文件、创建快捷方式、安装 CLI 和技能并自检 |
| `Yingxu-6.0.0-Windows-x64-with-CLI.zip` | 推荐。解压后可使用映序窗口、命令行、中文说明和 Codex 技能 |
| `Yingxu-6.0.0-Windows-x64.exe` | 单独使用映序窗口 |
| `SHA256SUMS.txt` | 对照下载文件的 SHA256 校验值 |

运行发布版无需安装 Python。剪映原生操作需要本机安装剪映专业版，剧梦相关操作由每位使用者在自己的电脑上验证账号。仓库公开，无需登录 GitHub 即可下载。

## 常用流程

1. 在映序中选择本机剪映草稿，检查时间线和原片匹配状态。拆分前核对所选分集、输出目录及重名项目。
2. 选择原素材或预览后的成片。核对套餐、模式、费用和输出位置。默认另存高清，只有启用自动替换才会尝试写回素材。
3. 回套前核对真实引用和共用外部文件。需要回退时查看备份。任务中断先查原批次和回执，避免重复付费。

## 命令行与 Agent

在完整压缩包的解压目录中运行以下 PowerShell 命令。这些命令只读。

```powershell
.\yingxu.exe version
.\yingxu.exe doctor
.\yingxu.exe projects
.\yingxu.exe drafts
.\yingxu.exe queue
```

命令按 `yingxu/1` 返回 JSON。写入需显式传入 `--apply`，超分、续跑、回套和还原另需匹配本次预检的 `--confirm`。新增积分预算默认为 0。

将 `yingxu-agent` 目录放入 `%USERPROFILE%\.codex\skills\` 后，新建会话并告诉 Agent 程序的位置。遇到原片缺失、草稿改名或任务中断时，Agent 可以先诊断、按授权范围修复并复验。查看[完整操作说明](docs/cli.md)。

## 开发与构建

[构建指南](docs/build.md) 包含依赖、离线测试、WebView2 辅助程序和 PyInstaller 打包方式。第三方组件与许可见 [notices.txt](source/notices.txt) 和 [WebView2 许可](source/wv2/LICENSE.txt)。

不在 Git 中保存登录信息、项目素材、任务数据库、用户草稿或备份。
