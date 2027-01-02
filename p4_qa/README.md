# 4 号安全验收与演示

[安全实验章节](design.md) · [四页 PDF](../output/pdf/MCP安全实验与写入核验.pdf) · [小组演示](../output/video/MCP小组演示.mp4) · [4 号片段](../output/video/MCP安全验收演示.mp4) · [验收脚本](cases.py) · [日志格式](evidence.py) · [自动化测试](test_cases.py)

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

## 4 号独立复测记录

2027 年 1 月 2 日，从 [5 号 PR #3](https://github.com/zczc66/MCP-system/pull/3) 的提交 [6e4aca7](https://github.com/Agoni-Y/MCP-system/commit/6e4aca7a40841cb83c73f0f6750b1b3bffb7f23e) 单独导出源码。该提交在 `09f8a19` 上仅变更 `p5_bench/`。复测使用 Windows 11、Python 3.12.14、mcp 1.30.0、SQLite 3.53.1 和全新虚拟环境，按 requirements.txt 安装，pip check 正常。复测源码的 77 项测试全部通过，含优化版连接切换、并发竞争、重开和存储故障验证。

### 如何重复两版验收

在当前项目根目录执行下列 PowerShell 命令。若目录已含 `p5_bench/transport.py`，可直接复测当前代码。下例默认导出本报告的固定提交，在单独目录运行两版。对照脚本从当前项目调用，不要求历史版本含有该脚本。

```powershell
$compare = (Resolve-Path p4_qa/compare.py).Path
$rev = '6e4aca7a40841cb83c73f0f6750b1b3bffb7f23e'
$lab = Join-Path $env:TEMP ("mcp-review-" + [guid]::NewGuid())
New-Item -ItemType Directory -Path $lab | Out-Null
git fetch https://github.com/zczc66/MCP-system.git refs/pull/3/head
if ($LASTEXITCODE) { throw "无法获取复测提交" }
git archive --format=zip --output="$lab/source.zip" $rev
if ($LASTEXITCODE) { throw "无法导出指定版本" }
Expand-Archive -LiteralPath "$lab/source.zip" -DestinationPath "$lab/source"
Push-Location "$lab/source"
try {
    python -m venv .venv
    if ($LASTEXITCODE) { throw "创建虚拟环境失败" }
    function Invoke-McpRegressionPython {
        & .\.venv\Scripts\python.exe -X utf8 @args
        if ($LASTEXITCODE) { throw "复测失败，退出码 $LASTEXITCODE" }
    }
    Invoke-McpRegressionPython -m pip install -r requirements.txt
    Invoke-McpRegressionPython -m pip check
    Invoke-McpRegressionPython -m unittest discover -v
    Invoke-McpRegressionPython run.py qa --target secure
    Invoke-McpRegressionPython -m p5_bench qa --target optimized
    $a = (Get-Item results/secure/qa/*.csv).FullName
    $b = (Get-Item results/optimized/qa/*.csv).FullName
    Invoke-McpRegressionPython $compare $a $b
    # 如需复测性能，继续执行以下两行
    Invoke-McpRegressionPython -m p5_bench.suite --stages --output ../bench
    Invoke-McpRegressionPython -m p5_bench.stats ../bench
} finally { Pop-Location }
```

[compare.py](compare.py) 要求每版都从零条报告开始，逐行核对目标、用例、顺序、预期码、实测码、前后计数和增量。缺步、顺序不符、冒用同一目标或任一步判定失败时退出非零。报告正文、项目和作者由 [cases.py](cases.py) 在会话内回读，CSV 不含原文，离线比对不能代替实时回读。

| 项目 | 安全版 | 优化版 |
|---|---:|---:|
| 通过用例 / 调用次数 | 8 / 13 | 8 / 13 |
| 查询成功 / 写入成功 | 2 / 5 | 2 / 5 |
| 拒绝次数 / 拒绝时新增 | 6 / 0 | 6 / 0 |
| 最终报告条数 | 5 | 5 |

### 五轮性能复核

单并发，三版轮换顺序，每轮每个工具预热 20 次、采样 200 次。源码指纹为 `1134b8922a9f88b9`。本次 6,000 次正式调用无失败，15 个会话的报告增量全部正确。下表每格为平均时延和 P95，单位均为毫秒。降幅按未舍入均值相对安全版计算。

| 工具 | 基础版 | 安全版 | 优化版 | 均值降幅 |
|---|---:|---:|---:|---:|
| 查询 | 1.050 / 1.607 | 3.617 / 4.682 | 1.590 / 2.305 | 56.03% |
| 写入 | 3.255 / 4.206 | 5.530 / 7.001 | 3.832 / 4.944 | 30.71% |

独立进程内分段计时中，逐次连接、连接复用、复用加 WAL 三种配置的查询登记均值依次为 1.782、1.190、0.275 ms，写入登记均值依次为 1.868、1.201、0.312 ms。分段计时未走 MCP，不与端到端时延逐项相减。5 号在 Python 3.14.6 上的首测见[原章节](https://github.com/Agoni-Y/MCP-system/blob/6e4aca7a40841cb83c73f0f6750b1b3bffb7f23e/p5_bench/design.md)，两个环境分别报告。原始日志和样本留在本机。

## 小组视频与个人贡献

[小组演示](../output/video/MCP小组演示.mp4)时长 10 分 06 秒，约 12.7 MB，1600 × 900，含中文合成旁白和可选中文字幕。下载后可在播放器内开启字幕。

| 起点 | 内容与来源 |
|---|---|
| 00:00 | 1 号权限模型、场景和网关顺序 |
| 01:00 | 2 号 MCP 工具调用和数据库回读 |
| 01:45 | 3 号消息认证、时间窗口、并发及故障验证 |
| 03:00 | 4 号原有安全验收片段，逐步对照 13 次调用 |
| 07:11 | 性能实验引入，07:21 接入 5 号提供的 75 秒无声视频并配音 |
| 08:36 | 4 号独立复测、两批结果及适用边界 |

仓库未附 1～3 号个人录屏，前三段依据各自代码和本次实际输出重新编排。1 号权限演示为模拟环境，2 号使用真实 secure 会话，3 号为进程内验证。4 号负责安全用例、逐步计数与回读、验收脚本测试、两版对照、独立复测、实验章节、剪辑配音和字幕。5 号原片及优化实现的贡献归 5 号。
