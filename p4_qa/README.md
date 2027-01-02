# 4 号安全验收与演示

[安全实验章节](design.md) · [四页 PDF](../output/pdf/MCP安全实验与写入核验.pdf) · [中文旁白演示](../output/video/MCP安全验收演示.mp4) · [验收脚本](cases.py) · [日志格式](evidence.py) · [自动化测试](test_cases.py)

## 在仓库根目录复现

按[根目录说明](../README.md)安装依赖后，在 PowerShell 中运行以下命令。

```powershell
$python = ".\.venv\Scripts\python.exe"
& $python -X utf8 run.py qa --target secure
& $python -X utf8 -m unittest -v p4_qa.test_cases
& $python -X utf8 -m unittest discover -v
```

第一条命令启动独立 MCP 服务端并顺序完成 8 个用例。正常情况下显示 `secure 通过 8/8`，13 步中 5 步新增报告，六次拒绝都未额外写入。测试数据库在会话结束后清理，CSV 单独保留。第二条命令验证验收脚本能发现异常，含一轮独立的真实 MCP 实验。第三条用于合并前检查全仓。

只想检查脚本时可运行 `python run.py qa` 或 `python run.py qa --use 1 2 3`。二者都属于 mock。baseline 固定使用 bob 且无安全校验，不参加验收。时间超窗使用 3 号的可控时钟单独验证，见 `python -m p3_security.demo` 和 `p3_security.test_guard.GuardSecurityTests.test_time_window_boundaries_and_mac_before_time_order`。

## 如何读日志

每轮生成 `results/<target>/qa/<UTC时间>-<随机后缀>.csv`。该目录由 Git 忽略。原始日志留在本机，公开报告只提供用例汇总。控制台不展示密钥、认证码、原始请求或回复正文。

| 字段 | 含义 |
|---|---|
| target、case_id、case、step、action | 运行目标、用例编号、名称、步骤序号与操作 |
| expected、actual | 预期和实测返回码。未知返回码或调用异常记为 ERROR |
| before、after、expected_delta、delta | P001 调用前后报告数、预期与实测新增。Q05 另检查 P002 不变 |
| passed、detail | 判定及异常摘要。无读数时留空，不能当零处理 |

同一用例前置步骤失败时停止该用例，继续收集其他用例。整轮有失败则退出非零。超时后已提交状态可能变化，应核对服务端记录并用独立环境重跑。请勿将超时、协议异常、存储故障或未知工具视为预期拒绝。

## 给 5 号的复测步骤

接入优化目标后，在同一版本依次执行以下命令。当前仓库还没有 optimized 的实现，选择该目标时明确退出，不回退至 secure 或 mock。

```powershell
& $python -X utf8 run.py qa --target secure
if ($LASTEXITCODE -ne 0) { throw "secure 验收失败" }
& $python -X utf8 run.py qa --target optimized
if ($LASTEXITCODE -ne 0) { throw "optimized 尚未接入或验收失败" }
$fields = "case_id","step","expected","actual","expected_delta","delta","before","after","passed"
$secure = Get-ChildItem results/secure/qa/*.csv | Sort-Object Name | Select-Object -Last 1
$optimized = Get-ChildItem results/optimized/qa/*.csv | Sort-Object Name | Select-Object -Last 1
Compare-Object (Import-Csv $secure.FullName) (Import-Csv $optimized.FullName) -Property $fields
```

串行独占运行，两轮都应通过且最后一行命令无差异输出。将版本号、运行目标及差异说明交给 1 号统稿。只有两轮真实数据齐全后才能写优化前后对照结论。

## 视频剪辑与贡献

[4 号片段](../output/video/MCP安全验收演示.mp4)为约 4 分 11 秒的实测结果讲解，采用中文合成旁白和按调用顺序生成的对照画面。全组视频约 10 分钟，合成时可按下表定位，避免与正常流程的录屏重复。

| 片段起点 | 内容 |
|---|---|
| 00:00 | 问题、环境、计数与回读方法 |
| 00:41 | Q01 正常查询与写入 |
| 01:06 | Q02 改动正文 |
| 01:22 | Q03 同一请求重复提交 |
| 01:50 | Q04 只读身份先查后写 |
| 02:17 | Q05 至 Q08 及同文新请求对照 |
| 03:37 | 3 号进程内补充验证与本轮结论 |

已核对 1 号权限演示、2 号 secure 正常流程、3 号可控时钟和并发演示。合片时由 1 号说明场景与权限，2 号展示控制台，3 号解释认证和去重，再接本片段和 5 号实测对比。其余成员的个人录屏和优化后复测结果仍待收齐。终稿需核对字幕、数据口径和文件大小，控制在 200 MB 以内。

**4 号个人贡献**　设计并实现四个核心用例和四个回归用例，按步骤记录返回码与数据库增量，核对成功写入的作者、项目和正文。新增九项自动化测试，验证验收脚本能发现额外写入、错误响应和超时。完成安全实验章节、预期与实测对照表、复测步骤和个人演示片段。
