# 5 号 · MCP 性能测量与优化

[性能章节](design.md) · [五页 PDF](MCP性能分析与优化.pdf) · [75 秒演示片段](MCP性能演示.mp4) · [配音参考](narration.md)

## 结果与验证范围

报告和视频记录首次五轮实验，基于主线 `9bda855` 加 5 号当时的实现。真实 MCP 调用共 6,000 次，失败 0 次。相对安全版，优化版查询平均时延从 15.697 ms 降至 6.701 ms，写入从 23.396 ms 降至 15.011 ms。结果仅代表本机单并发、固定负载和预热后的会话。

**当前版本只改动 `p5_bench/`。** 基础版与安全版沿用 `p2_mcp.live.open_lab`。优化版由本目录的 `transport.py` 和 `server.py` 建立独立的 stdio 会话，复用公共网关、权限规则和身份认证。仅该服务端实例使用 `optimized.py` 提供的去重存储。团队入口 `run.py` 不能直接启动 `optimized`。

迁入本目录后，以团队主线 `09f8a19` 为基准，在 Windows 11、Python 3.14.6、MCP 1.30.0、SQLite 3.53.2 下通过 77 项测试。两项新增测试检查实例隔离和连接切换。安全版与优化版各通过 8 个验收用例，13 步的返回码和报告增量逐项一致。三组短测合计 60 次，另跑优化版单轮 400 次，均无失败。这些测试用于复核实现，报告保留首次五轮实验的测量值。

本机部分依赖版本与团队锁定文件不同。Python 3.12.14 下另跑了 18 项仅依赖标准库的测试，全部通过。该环境尚未完成带 MCP SDK 的整套测试。

在含 `run.py` 的项目根目录执行下列命令。仅使用本机模拟数据。标准库足以完成统计与绘图，真实传输沿用项目依赖，不额外安装绘图库。

## 复现一次完整实验

已装好项目虚拟环境的同学从第 3 行开始。首次安装需访问包源，建议沿用团队 Python 3.12 环境。

```powershell
python -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements.txt
.\.venv\Scripts\python.exe -X utf8 -m unittest discover -v
.\.venv\Scripts\python.exe -X utf8 -m p5_bench.suite --stages
```

进入脚本打印的 `results/benchmark/<时间编号>/`。默认 5 轮，单并发。每轮为每个版本打开全新 MCP 会话和数据库。三组按基础版、安全版、优化版的顺序逐轮循环移位，以减少先后顺序的影响。组内先查询再写入，每个工具预热 20 次、采样 200 次。每次用 bob 重新封装 P001 请求，写入固定正文“项目合计 120”。测量从封装前至收到响应，不含启动、工具发现、计数、打印及 CSV 写盘。预热记录不计入统计，预热写入单独核对，正式写入数应等于成功样本数。

`--stages` 在上述实验后另做进程内分段计时，复用实际认证、授权、去重与业务函数，省去 SDK 和 stdio，结果只用于定位。可省略该选项。短时演示可用 `python -X utf8 -m p5_bench.suite --rounds 1 --warmup 2 --samples 10`，不得用短测替换正式数字。指定 `--output` 时请使用新目录，以免数据混淆。

## 单轮测量

以下每条命令在现有 Lab 内采一轮，分别保存到 `results/<目标>/<时间编号>/`。合并对比采用上一节的 suite，一次生成三组。mock 仅联调，禁止进入性能对比。

```powershell
python -X utf8 run.py bench --target baseline
python -X utf8 run.py bench --target secure
python -X utf8 -m p5_bench bench --target optimized
python -X utf8 run.py bench --target mock
```

| 输出 | 用法 |
|---|---|
| environment.json | UTC 启动时间、机器和解释器、依赖实装版本、采样参数、源码摘要。revision 是实验相关模块按相对路径汇总的源文件内容指纹，独立于 Git 提交号。 |
| 各版本目录下 round-*.csv | 每次请求的耗时（ns）、应用码或异常类别、成功标记。无密钥、认证字段和正文。 |
| 各版本目录下 counts-*.csv | 每批执行前、预热后、正式采样后观测到的报告条数及核验结果。 |
| rounds.csv、summary.csv | 分轮和汇总的读写平均时延、最近秩 P95、总数、失败数、失败率（0 至 1）。 |
| comparison.csv、latency.svg | 按工具给出绝对差与百分比，以及适合投屏的矢量图。 |
| profile/ | 三种去重策略的逐样本分段时间（ns）和 stages.csv 的分段均值（ms）。 |

使用 `python -X utf8 -m p5_bench.stats <实验目录>` 核对采样编号、源码指纹、记录完整性与写入量，重算汇总和对比图。有 profile/ 时一并检查并重算分段统计。复算中途失败时，旧的未验证图表移入该实验下面单独的 previous- 目录，避免和新结果混用。源码清单按 LF 换行校验。若使用私下保存的原实验归档，复算会优先核对 recorded-source/ 中相应文件的内容，不执行归档代码。单独重画可用 `python -m p5_bench.plot <summary.csv路径> <新图.svg>`。均值及 P95 仅统计成功样本，失败计入总数，整组失败的时延留空。异常写入不自动重试。遇到预热失败、数据库增量异常或样本缺失，排除原因后另开新实验。存在正式失败时保留统计表，停止输出正式对比图。

安全开销率 = (安全版均值 − 基础版均值) / 基础版均值。优化降幅 = (安全版均值 − 优化版均值) / 安全版均值。先合并所有成功样本再取分位数。分段耗时与 MCP 端到端耗时来自两次测试，不做逐项相减。

## 安全回归

按 [4 号的验收说明](../p4_qa/README.md) 对照安全版与优化版每一步的返回码和报告增量。最后一条命令补充检查并发登记、重开数据库和存储故障。

```powershell
python -X utf8 run.py qa --target secure
python -X utf8 -m p5_bench qa --target optimized
python -X utf8 -m unittest -v p3_security.test_guard p5_bench.test_optimized
```

优化版在会话内复用一条 SQLite 连接，互斥锁覆盖每次独立登记和提交。去重库启用 WAL 和 FULL 同步，业务库不变。当前实现沿用 3 号的登记事务，依赖 `HmacGuard._replay` 和 `ReplayStore._connect`。若 3 号调整存储接口，请同步检查 `optimized.py` 并复跑验收。

仅在本机文件系统运行，实验数据、日志、数据库、虚拟环境和密钥不提交至公开仓库。
