# 映序 Yingxu

Windows 轻量剪辑工作台，按剪映时间线整理分集素材、拆分草稿、预览成片，并支持剧梦视频超分与回套。窗口和命令行共用任务记录。

**当前版本 5.7.0 · Windows x64**　[下载与版本记录](../../releases/latest) · [CLI 使用说明](docs/cli.md) · [Agent 技能](yingxu-agent/SKILL.md)

## 选择下载文件

| 文件 | 适用场景 |
| --- | --- |
| `Yingxu-5.7.0-Windows-x64-with-CLI.zip` | 推荐。解压后可使用映序窗口、命令行、中文说明和 Codex 技能 |
| `Yingxu-5.7.0-Windows-x64.exe` | 单独使用映序窗口 |
| `SHA256SUMS.txt` | 对照下载文件的 SHA256 校验值 |

运行发布版无需安装 Python。剪映原生操作需要本机安装剪映专业版，剧梦相关操作由每位使用者在自己的电脑上验证账号。仓库为私有，下载需要登录有权限的 GitHub 账号。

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
