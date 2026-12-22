# 映序 6.0.0 · Agent 操作指南

映序提供窗口版和命令行版。把两个 EXE 保持在同一目录，双击“映序”即可继续使用窗口。Agent 可以直接调用 `yingxu.exe`。只有控制窗口时才需要先打开映序。

## 6.0 的批量处理

勾选集数后点「智能超分」。已知的轨道路径和有效核验记录可以直接复用。若同时有可提交素材和需要核验的时间线，可勾选「优先提交已确认的集数，同时核验其余集数」。先核对第一批文件、费用和替换路径。其余时间线在后台核验，核验结束后才允许写回。首批完成后，新增素材单独确认费用。选择常规核验时，所有结果汇总到同一份清单。

任务按条下载、核对并备份替换。遇到异常会保留可用结果。关闭前使用「保存进度并退出」，下次根据原回执继续。尚未确认费用的素材不会自动提交。请勿在任务中途改动原片或移动工程。

Agent 按时间线预检时，enhance 可加 --auto-replace --verified-only，replace 可加 --verified-only，只处理已核实的引用。请同时核对 skipped 列表。确认执行时保留预检参数并使用对应的 plan_id 和用户授权的预算。已付费的素材优先查 queue 和 resume，禁止重新付款。此选项不会自动启动剪映。需要用剪映核验时，按技能说明单独执行 probe。

只有确认引用时才会使用缓存。时间线、相关索引、路径或文件发生变化时会重新核验。无法区分影响范围的工程变更可能需要整批核验。外部视频文件可能同时被多个工程使用，请在提交前看清替换位置。

## 交给 Agent

本机安装了 `yingxu-agent` 技能后，打开新的 Codex 对话即可使用。可以直接说

> 用映序检查这个工程的时间线和缺失素材。能确认内容一致的缺失原片先修复，再给我核对结果。不要提交超分。

> 用映序拆分第 1 至 9 集。先核对时间线，复制实际使用的原片，遇到中断接着拆，保留已有工程。

> 检查映序未完成的超分队列。按原回执找回结果，不新增扣费，不替换原片。

发给同事时，请发完整的“含CLI”压缩包。解压后，使用 Codex 的同事可将包内的 `yingxu-agent` 文件夹复制到 `%USERPROFILE%\.codex\skills\`，再开新会话，把解压路径告诉 Agent。其他 Agent 可以直接读取此说明并调用 EXE。各电脑分别在映序窗口验证自己的剧梦账号。无需安装 Python。

## 本机检查

在两个 EXE 所在目录打开 PowerShell。下列命令只读。命令行输出 JSON，适合由程序读取。

```powershell
$yx = (Resolve-Path -LiteralPath '.\yingxu.exe').Path
& $yx version
& $yx doctor
(& $yx help | ConvertFrom-Json).data.usage
(& $yx split --help | ConvertFrom-Json).data.usage
(& $yx projects | ConvertFrom-Json).data
(& $yx drafts | ConvertFrom-Json).data
& $yx queue --limit 10
```

`--draft` 指剪映草稿，`--project` 指映序整理后的分集目录。可用上面列出的唯一名称或完整路径。示例中的路径需与实际项目一致。

```powershell
$draft = 'D:\剪映草稿\示例总工程'
$project = 'D:\分集素材\示例'
& $yx timelines --draft $draft
& $yx doctor --project $project
& $yx inspect --project $project --episodes 1-9 --details
& $yx repair --project $project
& $yx split --draft $draft --project $project --episodes 1-9 --suffix=-分集
& $yx enhance --project $project --episodes 1-9 --mode low
```

## 常用操作

| 目的 | 命令 | 要核对的结果 |
| --- | --- | --- |
| 查看或切换窗口 | `ui status`、`ui home`、`ui episode --episodes 1` | 当前项目、页面和繁忙状态 |
| 暂停或继续窗口队列 | `ui pause`、`ui resume` | 核对活动批次和暂停状态，已提交云任务继续运行 |
| 整理或刷新 | `collect`、`rescan` | 新目录、来源、素材数量和冲突项 |
| 修复分集目录 | `repair` | actions 为可修复项，unresolved 为仍需核对项。工程改名写回前会备份旧索引 |
| 核实引用或准备预览 | `probe`、`preview` | 需要调用剪映时使用临时副本，请先正常退出剪映 |
| 拆分 | `split` | 核对每集状态。new 为新建，resume 为可续拆，conflict 或 blocked 需处理 |
| 超分 | `enhance` | 查看模式、输出位置、每条费用、总积分和替换范围 |
| 查回执、续任务 | `queue`、`refresh --id <req>`、`resume --id <batch>` | req 是单条请求号，batch 是整个批次号 |
| 只回套或还原 | `replace`、`backups`、`restore` | 核对实际引用位置、备份编号、素材内容和已变化文件 |

## 确认与恢复

1. 写入操作先预检，确认目标后追加 `--apply`。超分、续跑、回套、还原还需要 `--confirm` 加相同参数预检返回的 `data.plan_id`。计划发生变化时重新核对。
2. `enhance` 和 `resume` 默认新增积分上限为 0。用户授权付费后，按授权上限设置 `--budget`。模式可用 `low`、`high`、`a1k`、`a2k`，以 `doctor` 返回的名称和费率为准。默认另存高清。只有明确要求原位替换时才加 `--auto-replace`，注意确认多个工程共用的文件。
3. `--cloud-limit 0` 按平台名额提交。默认先处理可执行任务、保存进度并返回。可用 `--wait 120` 等待队列。若 waiting 大于 0，Agent 需按原批次继续查询和续跑。云端收到任务与本地已下载是两个状态。
4. 连接中断先查 `queue`。只追查旧回执可用 `refresh --id <req> --apply`。不能确认支付结果时暂停该条，不重建任务。不要在命令里放令牌。
5. 进度可用 `--events` 单独输出到标准错误。标准输出含 `schema`、`ok` 和 `data` 或 `error`。退出码 0 表示本次命令执行成功，2 表示参数有误，3 表示需核对，4 表示可稍后复查，5 表示内部异常。先检查任务状态再判断是否全部完成。

Agent 需要在会话中运行。工具会记录进度和诊断信息，不会在后台自行启动 AI 服务。跨版本控制时，先正常退出旧窗口再使用同套新版本。
