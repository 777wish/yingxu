# 给 Agent 的映序部署指令

仅在用户要求安装映序时执行。适用于 Windows x64 当前用户，无需管理员权限、Python、GitHub 账号或修改执行策略。

## 自动部署

先确认系统是 Windows x64。若已安装 Node.js 18+ 与 npx，可执行这一条命令。

```powershell
npx.cmd --yes https://codeload.github.com/777wish/yingxu/tar.gz/refs/heads/main
```

如果没有 npx，或 npm 无法访问 GitHub，直接用以下 PowerShell 命令完成同一项安装。使用系统的 HTTPS 客户端下载固定版本，校验安装程序后才运行。两种方式任选一种。

```powershell
& {
    $ErrorActionPreference = 'Stop'
    $url = 'https://github.com/777wish/yingxu/releases/download/v5.7.0/Yingxu-Setup-5.7.0.exe'
    $sha = '19145f34785b31ddbdeb67bc102c9e9a9da13b850d92df8d0aef12a5b43da4f7'
    $exe = Join-Path $env:TEMP ('yingxu-' + [guid]::NewGuid().ToString('N') + '.exe')
    try {
        Invoke-WebRequest -UseBasicParsing -Uri $url -OutFile $exe
        if ((Get-FileHash -LiteralPath $exe -Algorithm SHA256).Hash -ne $sha) {
            throw 'Installer SHA256 mismatch'
        }
        & $exe
        if ($LASTEXITCODE -ne 0) { throw 'Setup did not finish' }
    } finally {
        if ([IO.File]::Exists($exe)) { [IO.File]::Delete($exe) }
    }
}
```

## 验收

- 等待安装器结束。它会下载约 181 MB 的完整包，校验 ZIP 和每个文件，创建桌面快捷方式，安装 CLI 和 Codex 技能，执行 `version`、`doctor`，最后输出 JSON。重复执行会核对现有文件并补齐缺失项。
- 成功条件为退出码 0、`ok=true` 和 `doctor=ok`。向用户报告版本、快捷方式和 CLI 路径。当前会话可立即按返回的 `cli` 路径操作，Codex 新会话可自动发现技能。
- `accountVerified=false` 表示当前用户尚未有效验证剧梦账号。仅在实际使用剧梦时需要本人在窗口中验证。`jianyingDetected=false` 表示未找到可调用的剪映客户端。两者均不影响映序程序安装。部署期间不要调用超分、回套、拆分或其他写入项目的命令。
- 网络错误时，先检查现有文件和原返回值再重试。若已有官方完整 ZIP，可直接向安装程序传入 `--archive "完整包路径"`。发现用户改过的文件或校验失败时保留原文件，禁止绕过校验、禁用防护或要求用户发送令牌。
- 默认安装到 `%LOCALAPPDATA%\Programs\Yingxu\5.7.0`，技能放在 `%CODEX_HOME%\skills\yingxu-agent`，未设置 CODEX_HOME 时使用 `%USERPROFILE%\.codex\skills\yingxu-agent`。识别到受支持的同版本本机版时保留现有入口和归档路径。不会修改系统 PATH。

[安装程序源码](installer/Setup.cs) · [命令行说明](docs/cli.md) · [下载页](https://github.com/777wish/yingxu/releases/tag/v5.7.0)
