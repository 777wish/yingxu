# Windows 开发与构建

使用 Windows x64、Python 3.12 和 PowerShell。以下命令从仓库根目录执行。构建目录不包含任何剪映草稿或用户资料。

## 安装依赖

```powershell
py -3.12 -m venv .venv
$python = (Resolve-Path .\.venv\Scripts\python.exe).Path
& $python -m pip install -r requirements.txt
```

## 测试

测试使用临时工程与模拟服务。测试前关闭可能影响锁测试的其他开发实例。没有必要在测试环境登录剧梦。

```powershell
$env:PYTHONPATH = "$PWD\source;$PWD\tests"
$env:QT_QPA_PLATFORM = 'offscreen'
$env:JY_UI_TEST = Join-Path $env:TEMP ('yingxu-' + [guid]::NewGuid().ToString('N') + '.png')
& $python -B -X utf8 -m unittest discover -s tests
$env:JY_UI_TEST = $null
$env:QT_QPA_PLATFORM = $null
```

## 打包

```powershell
& $python -B -X utf8 -m PyInstaller --distpath dist --workpath build .\source\超分回套.spec
.\dist\yingxu.exe version
.\dist\yingxu.exe doctor
```

一个 spec 产生窗口版和 CLI 两个独立程序。保留两个 EXE 的同级关系。源码与发布版采用通用用户路径。发布前以新配置检查启动和账号状态，使用临时工程演练修复。不要在真实项目中试扣费。

## WebView2 登录辅助程序

`source/wv2` 内有 C# 源码、嵌入式 JS、预编译的辅助 EXE 和 Microsoft WebView2 运行库依赖。常规构建直接使用已验证组件。需要重新编译时安装 .NET Framework 4.x 和 WebView2 Runtime，使用下列命令将新文件输出到独立目录，验证后再更新组件。

```powershell
$wv = (Resolve-Path .\source\wv2).Path
$out = New-Item -ItemType Directory -Force -Path .\build\login
& "$env:windir\Microsoft.NET\Framework64\v4.0.30319\csc.exe" /nologo /target:winexe /platform:x64 /optimize+ /codepage:65001 `
  "/out:$($out.FullName)\DreamaLogin.exe" "/resource:$wv\dreama_web.js,site.js" `
  /reference:System.Windows.Forms.dll /reference:System.Drawing.dll /reference:System.Web.Extensions.dll `
  "/reference:$wv\Microsoft.Web.WebView2.Core.dll" "/reference:$wv\Microsoft.Web.WebView2.WinForms.dll" "$wv\DreamaLogin.cs"
```

编译后的辅助程序需与同一版本的 WebView2 DLL 一起使用。不要将账号、令牌、浏览器用户目录或任务数据加入发布包。

## 当前用户安装器

从仓库根目录构建。更新版本时依次更新安装器内的 ZIP 与文件校验值、发布安装器、同步 `deploy.cjs` 和 `INSTALL.md` 的安装器校验值。

```powershell
$out = New-Item -ItemType Directory -Force -Path .\build\installer
$exe = Join-Path $out.FullName 'Yingxu-Setup-6.0.0.exe'
& "$env:windir\Microsoft.NET\Framework64\v4.0.30319\csc.exe" /nologo /platform:x64 /target:exe /optimize+ /codepage:65001 `
  /reference:System.IO.Compression.dll /reference:System.Web.Extensions.dll /reference:Microsoft.CSharp.dll `
  "/win32icon:$PWD\source\yingxu.ico" "/out:$exe" "$PWD\installer\Setup.cs"
if ($LASTEXITCODE -ne 0) { throw 'Build failed' }
& $exe --sandbox "$($out.FullName)\test-profile"
```

隔离测试会将应用、快捷方式和技能写入指定测试目录。使用 `--archive` 传入已下载的官方完整包可离线测试。重复执行应返回 `verified`，校验不一致时应保留用户修改的文件并返回非零退出码。
