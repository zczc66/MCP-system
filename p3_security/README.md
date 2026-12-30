# 3 号交接与复现说明（认证、完整性与防重放）

## 已交付内容

| 文件 | 用途 |
|---|---|
| [message.py](message.py) | 客户端与服务端共用的规范化编码 `encode_for_mac(req) -> bytes` |
| [replay.py](replay.py) | 独立 SQLite 持久化去重库 `ReplayStore`，为 `(user, nonce)` 提供原子登记 |
| [factory.py](factory.py) | 封装器与校验器工厂 `make_signer`、`make_guard` 及本地联调夹具 `build_test_security` |
| [test_guard.py](test_guard.py) | 14 项安全单元测试（含跨进程并发、损坏库与约束异常检查）+ 1 项真实 MCP `secure` 端到端集成测试（未安装 `mcp` 时自动跳过） |
| [demo.py](demo.py) | 3 号个人演示脚本（`python -X utf8 -m p3_security.demo`），直观展示 12 项正常与拦截结果 |
| [设计与实现](design.md) | 3 号课程报告章节草稿（约 4 页），覆盖编码、认证、去重、密钥管理、异常处理与验证范围 |

## 复现与验证命令

3 号核心实现仅依赖 Python 3.12 标准库和仓库内 `kit/`，在项目根目录即可运行以下检查：

```powershell
# 1) 单独运行 3 号安全单元测试（不依赖 mcp）
python -X utf8 -m unittest -v p3_security.test_guard

# 2) 运行契约测试（仅 3 号 / 1+2+3 号进程内联调）
python -X utf8 test_contract.py 3
python -X utf8 test_contract.py 1 2 3

# 3) 运行 3 号个人可视化演示及模拟环境演示
python -X utf8 -m p3_security.demo
python -X utf8 run.py demo --use 3
python -X utf8 run.py demo --use 1 2 3
```

安装 `requirements.txt`（项目 `.venv`）后，可直接运行真实 MCP 安全版演示与全量测试：

```powershell
.\.venv\Scripts\python.exe -X utf8 run.py demo --target secure
.\.venv\Scripts\python.exe -X utf8 -m unittest discover -v
```

## 给 2 号的初始化与对接说明

[p2_mcp/live.py](../p2_mcp/live.py) 与 [p2_mcp/server.py](../p2_mcp/server.py) 预留的 `secure` 分支已与本模块签名完全一致，无需调整调用方式：

```python
# 客户端侧（只加载当前身份自己的 32 字节密钥）
from p3_security.factory import make_signer

alice = make_signer("alice", alice_key_bytes)
bob = make_signer("bob", bob_key_bytes)

# 服务端侧（由可信配置构造身份到密钥的映射，并指定独立去重库路径）
from pathlib import Path
from p3_security.factory import make_guard

guard = make_guard({"alice": alice_key_bytes, "bob": bob_key_bytes}, Path(folder) / "replay.sqlite")
```

关键约束提示：
- 每名用户的密钥必须为长度不少于 32 字节的 `bytes`（`MIN_KEY_BYTES = 32`）。
- 客户端发往 MCP 时须原样发送 `req.tool` 与 `req.arguments()`，不得重新签名。
- `guard.claim` 遇到重复 `(user, nonce)` 抛出 `Denied("REPLAY")`；遇到数据库损坏、表缺失、只读或锁超时等其他故障时原样抛出 `sqlite3.Error`，由 [server.py](../p2_mcp/server.py) 转为 `STORAGE_ERROR` 并中止业务执行。

## 给 1 号的假设核对与密钥管理说明

已逐项核对 [p1_policy/design.md](../p1_policy/design.md) 中的理论前提：

1. **受保护字段一致**：`encode_for_mac` 绑定 `domain="course-mcp-report-v1"`、服务端实际 `tool`、`payload`、`v`、`kid`、`ts`、`nonce`，不含 `tag`。
2. **校验顺序一致**：`verify` 先完成密钥查找与 `hmac.compare_digest` 校验，再检查 `abs(now - ts) <= 60`；对未知 `kid` 与错 `tag` 统一返回 `AUTH_FAILED`，且对未知 `kid` 执行哑密钥计算降低时序差异。
3. **不提前占号**：仅当 `parse`、`verify`、`allowed` 全部通过后，网关才调用 `claim`；认证失败、超窗、越权均不会写入去重表。
4. **原子持久化一致**：`ReplayStore` 在独立 SQLite 文件使用 `PRIMARY KEY (user, nonce) WITHOUT ROWID, STRICT` 与 `BEGIN IMMEDIATE` 事务（拒绝 `:memory:`）；仅唯一冲突转 `REPLAY`，其他异常（含 `CHECK`/类型约束与库损坏）失败关闭。
5. **密钥管理与异常处理详见 [design.md](design.md)** 第 4 节（密钥生成、受限保管、轮换停用、去重记录保留边界及日志脱敏）。

## 给 4、5 号的联调说明

- **4 号（安全验收）**：现在可直接执行 `python run.py qa --target secure`，验证正常流程、篡改（`AUTH_FAILED`）、重放（`REPLAY`）、越权与跨项目（`FORBIDDEN`）以及报告增量。
- **5 号（性能测量与优化）**：当前 `ReplayStore` 与 `p2_mcp/tools.py` 一致，采用每次请求独立打开并关闭 SQLite 连接的安全基线实现，保证跨进程并发与 Windows 临时目录清理无残留；后续可通过 `profile.py` 评估去重库连接开销，在保持 `(user, nonce)` 原子唯一约束的前提下探索连接复用等优化方案。

## 可直接用于报告与视频的个人贡献说明

**3 号贡献说明**：负责客户端消息封装与服务端安全校验模块的设计与实现，完成客户端/服务端共用的确定性 JSON 规范化编码 `encode_for_mac`、基于 256 位独立共享密钥的 HMAC-SHA256 认证与 `±60` 秒时间窗口校验、基于 SQLite 联合主键 `(user, nonce)` 与 `BEGIN IMMEDIATE` 事务的持久化原子防重放存储，编写覆盖篡改、错密钥、未知身份、时间边界、多线程/多实例并发重放、重启持久化与数据库故障的单元测试，并整理密钥生命周期管理、异常处理及受保护字段边界说明。

### 个人演示讲稿建议（约 1.5 分钟）

先运行 `python -X utf8 -m p3_security.demo` 展示 12 项直观拦截表（也可补充运行 `.\.venv\Scripts\python.exe -X utf8 -m unittest -v p3_security.test_guard`），重点讲清 3 号模块的 4 个核心防护点：第一，所有受保护字段和实际工具名一起做规范化编码并计算 HMAC-SHA256，改一个字符、未知身份或跨工具替换都会立即返回 `AUTH_FAILED`；第二，用可控时钟验证 `±60` 秒边界通过、`±61` 秒报 `EXPIRED`，并且先验 MAC 再验时间，未通过认证或授权的请求绝不占用 nonce；第三，16 线程并发与重开数据库后重放同一请求时，借助 SQLite 联合主键和写事务，严格只有 1 次写入成功、其余全部 `REPLAY`；第四，删除去重表模拟存储故障时，系统直接报数据库异常并停止执行业务写入，不会误判为重放或静默放行。
