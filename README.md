# MCP 项目查询与报告写入

Python 客户端通过 stdio 启动独立 MCP 服务端，发现两个工具，查询 P001，再根据查询结果生成摘要。演示最后从 SQLite 回读报告，核对项目、作者、正文和记录增量。

**团队入口 run.py 可运行 secure、baseline 与 mock。** baseline 使用真实 MCP 传输和 SQLite，固定账号 bob，无身份认证、消息完整性保护或防重放，仅用于本机模拟数据。请勿部署为对外服务。mock 只在进程内运行。

**1 号权限模块已接入。** 使用 `python -m p1_policy.demo` 查看 alice 与 bob 的读写权限，使用 `python test_contract.py 1 2` 联调权限表与 SQLite 工具。详见[权限模块说明](p1_policy/README.md)和[安全协议设计与分析](p1_policy/design.md)。

**3 号安全模块已接入。** 使用 `python -m p3_security.demo` 查看认证、篡改、时间窗口、并发与持久化防重放演示，使用 `python test_contract.py 1 2 3` 联调核心模块，使用 `.\.venv\Scripts\python.exe -X utf8 run.py demo --target secure` 经真实 MCP 运行安全版。详见[安全模块交接说明](p3_security/README.md)和[认证、密钥管理与防重放实现](p3_security/design.md)。

**4 号安全验收已接入。** 使用 `python -X utf8 run.py qa --target secure` 经真实 MCP 核对 8 个用例的返回结果、报告增量及写入回读。见[复现与交接](p4_qa/README.md)、[实验章节](p4_qa/design.md)、[四页 PDF](output/pdf/MCP安全实验与写入核验.pdf) 和[小组演示视频（10 分 06 秒）](output/video/MCP小组演示.mp4)。

控制台将 P001 的预置合计 120 解释为模拟业务记录总数（条）。查询后可预览统计报告，写入后展开数据库回读正文进行核对。命令行演示仍使用“项目合计 120”以兼容组内验收。

## Windows 双击启动

1. 安装 Python 3.12，安装时勾选 Add Python to PATH。已有项目虚拟环境的同学可直接启动。
2. [下载源码 ZIP](https://github.com/zczc66/MCP-system/archive/refs/heads/main.zip) 后完整解压，或克隆仓库。进入含 run.py 的目录，双击 **start-console.bat**。
3. 首次运行会创建 .venv 并联网安装依赖。等待浏览器自动打开，依次点击“查询数据”和“写入报告”。若浏览器未打开，访问 [本地控制台](http://127.0.0.1:8765/)。
4. 保持启动窗口运行，在该窗口按 Ctrl+C 停止服务。重复双击会打开已有实验。

启动器不调用 PowerShell 脚本，无需修改执行策略。若出现错误，窗口会保留提示。请勿只下载单个 BAT 文件。

[控制台演示](docs/控制台.md) · [协作与分工](CONTRIBUTING.md) · [实现章节](实现章节草稿.md)

## 命令行验收

[部署与使用报告（含架构图、时序图）](docs/部署与使用报告.md) · [版本记录](CHANGELOG.md)

以下 PowerShell 脚本仅用于可选的命令行验收。系统限制脚本时，使用上方 BAT 启动界面，或使用下方 Python 手动运行命令。

```powershell
.\scripts\lab.ps1 all
.\scripts\lab.ps1 show
.\scripts\lab.ps1 export
```

## Windows 手动运行

已验证 Windows、Python 3.12.10、mcp 1.30.0。下载并解压或克隆仓库，进入含 run.py 的目录。在 PowerShell 执行以下命令，无需激活脚本。首次安装需要访问 Python 包源。

```powershell
python -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements.txt
.\.venv\Scripts\python.exe -m pip check
.\.venv\Scripts\python.exe -X utf8 run.py demo --target baseline
```

预期输出如下。

```text
请求启动 MCP 环境 baseline
实验目录 <项目目录>\results\<运行编号>
查询 Reply(code='OK', data={'project_id': 'P001', 'total': 120})
写入 Reply(code='OK', data={'report_id': 1})
数据库核对通过 P001 bob 项目合计 120 新增 1 条
```

每次 baseline 演示使用独立数据库，退出时关闭会话并保留 results 下的数据库和调用日志。因此第二次启动编号仍从 1 开始。无需手动启动服务端，无需 238、API 密钥或大模型。

## 测试

```powershell
.\.venv\Scripts\python.exe -X utf8 run.py demo --use 2
.\.venv\Scripts\python.exe -X utf8 -m unittest discover -v
```

第一条只在模拟网关环境使用真实业务库。第二条运行 9 项契约测试、15 项权限与网关测试、15 项认证与防重放测试（含真实 MCP `secure` 端到端用例）、9 项安全验收脚本测试、10 项业务及集成测试，以上共 58 项。[PR #3 复测版](https://github.com/zczc66/MCP-system/pull/3) 另外包含 5 号的 19 项测试，共 77 项。覆盖权限矩阵、HMAC-SHA256 认证与篡改拦截、时间窗口边界、多线程/多进程并发与重启防重放、失败时停止执行、重开数据库、真实会话及清理、动态摘要、输入边界、并发写入和未实现目标拒绝回退。另测异常退出、超时、数据库故障、导出和控制台闭环。模拟安全用例不能作为正式安全实验结果。

## 文件与接口

| 文件 | 用途 |
|---|---|
| p1_policy/ | 用户、工具与项目授权表，权限演示及网关测试 |
| p3_security/ | 规范化编码、HMAC-SHA256 认证、SQLite 持久化防重放及安全测试 |
| p4_qa/ | 安全验收、分步 CSV、数据库增量及回读核验、实验报告 |
| run.py | 规则客户端与统一命令行入口 |
| p2_mcp/live.py | open_lab、客户端会话、工具发现、结果解析和资源清理 |
| p2_mcp/server.py | 服务端注册、请求分派及 Reply 编码 |
| p2_mcp/tools.py | 参数化 SQL、项目和报告表、测试回读 |
| p2_mcp/baseline.py | 固定测试账号、等长认证占位字段 |
| test_p2.py | 业务与跨进程集成测试 |
| kit/ | 组内公共接口、网关及模拟模块 |

服务端只公布 query_data 和 write_report。前者接收 project_id，返回 project_id 和整数 total。后者另需 1 至 1000 字符的非空白 content，返回整数 report_id。计数及回读只给本地测试使用。参数细节见[接口约定](接口约定.md)，原包协作指南见[团队开发包说明](团队开发包说明.md)。

## 组内接入

在仓库根目录用同一虚拟环境运行以下示例，可保存为临时 Python 文件。

```python
import asyncio
from p2_mcp.live import open_lab

async def example():
    async with open_lab("baseline") as lab:
        req = lab.bob.seal("query_data", {"project_id": "P001"})
        print(await lab.send(req))

asyncio.run(example())
```

- 5 号在 PR #3 中提供独立入口。含该模块的源码可执行 `python -m p5_bench qa --target optimized`。复测时未更改团队入口或权限、认证逻辑。
- 1 号的 `allowed` 与 3 号的 `make_signer`、`make_guard` 均已接入服务端 `secure` 分支，可直接执行 `.\.venv\Scripts\python.exe -X utf8 run.py demo --target secure`。本地测试夹具每次生成两把临时密钥，通过子进程环境传递。此方式仅用于可信本机联调。
- 4 号已补齐 cases.run，执行 `python run.py qa --target secure`。lab.send 原样传递已封装请求，不重新签名。超时、未知工具和非约定响应均按运行异常处理。日志位于 `results/<target>/qa/`，两版在同一次复测中均通过 8 个用例。详见[逐步核对和复现命令](p4_qa/README.md)。
- 在含完整 5 号模块的版本中执行 `python -m p5_bench.suite --stages` 完成三组测量。单次计时示例不能代替五轮实验。

## 排错与发布

若提示找不到 mcp，请检查是否使用安装依赖时的同一个 python.exe。出现中文乱码请保留 -X utf8。服务端标准输出专供协议使用，调试信息写 stderr。上传 GitHub 时仅提交当前仓库目录，不包含上级目录、虚拟环境、日志、数据库或密钥。
