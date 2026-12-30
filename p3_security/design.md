# 认证、密钥管理与防重放实现

本章对应 3 号安全模块（`p3_security/`），承接 1 号安全协议设计与 2 号 MCP 传输层，说明请求规范化编码、HMAC-SHA256 消息认证、时间窗口校验、SQLite 持久化去重、密钥生命周期管理以及模块级验证结果。

---

## 1 密码机制选型与保护边界

### 1.1 为什么选用 HMAC-SHA256

本系统是一个本地 MCP 客户端与单个工具服务器之间的受控工具调用原型，仅包含少量预配置身份（演示中为 `alice` 与 `bob`），且服务端需要高频验证每条 `tools/call` 请求。相比非对称数字签名，对称消息认证码（MAC）在该场景下具有以下优势：

- **同时提供身份认证与消息完整性**：每名用户分配独立且高熵的共享密钥，服务端验证标签有效即可确认请求由持有对应密钥的主体生成，且受保护字段在传输途中未被篡改。
- **计算开销低、实现成熟**：采用 Python 标准库 `hmac` 与 `hashlib.sha256`（RFC 2104 / FIPS 198-1），避免引入额外密码库实现风险，也便于 5 号测量真实通信与存储开销。
- **密钥强度匹配哈希输出**：按 RFC 2104 第 3 节建议，本实现强制要求每名用户密钥为不少于 32 字节（256 位）的 `bytes`（`MIN_KEY_BYTES = 32`），与 SHA-256 输出长度一致，避免弱密钥或短密钥配置。

### 1.2 受保护字段与明文边界

客户端和服务端明确区分“受 MAC 保护的请求字段”与“未加密或未覆盖的范围”：

| 类别 | 具体字段 / 内容 | 保护效果与说明 |
|---|---|---|
| 受 MAC 保护 | `domain`（固定为 `course-mcp-report-v1`） | 域隔离，防止本协议标签被复用到其他消息格式或上下文 |
| 受 MAC 保护 | `tool`（服务端取实际命中的 MCP 工具名） | 防止跨工具替换攻击（例如将 `query_data` 的签名用于 `write_report`） |
| 受 MAC 保护 | `payload`（`project_id` 及写入时的 `content`） | 任何项目编号或报告正文改动均导致 `AUTH_FAILED` |
| 受 MAC 保护 | `v`、`kid`、`ts`、`nonce` | 防止降级版本号、冒充密钥标识、延长时间戳或篡改一次性编号 |
| 认证码自身 | `tag`（64 位小写十六进制） | 不参与 `encode_for_mac` 输入，由 HMAC-SHA256 输出并与请求携带值比对 |
| **仍为明文** | `payload`（含 `project_id`、`content`）、`auth` 元数据 | **本方案不提供内容保密性**；若需机密性须叠加传输层加密（如 TLS）或应用层 AEAD |
| **未覆盖范围** | MCP 工具响应结果、第三方不可否认性、提示注入后的合法新签发 | 服务端响应未签名；对称 MAC 无法向第三方证明“仅客户端能生成标签”；若已授权客户端被提示注入诱导而主动调用 `seal`，生成的仍是合法新请求 |

---

## 2 规范化编码与消息封装

### 2.1 确定性编码 `encode_for_mac`

JSON 同一语义对象在不同键顺序、空格格式或转义方式下会对应不同字节串，若直接对原始 JSON 字节计算 MAC，可能造成两端验签失败或序列化歧义。参考 RFC 8785（JSON Canonicalization Scheme, JCS）解决“确定性字节表示”的思路，并结合本项目只使用受限字符串与整数的特点，客户端与服务端在 [message.py](message.py) 中复用同一个 `encode_for_mac(req) -> bytes` 函数：

1. **严格类型检查**：拒绝非 `str` 键/值、拒绝把 `bool` 隐式当作 `int`（Python 中 `isinstance(True, int)` 为真，代码采用 `type(x) is int` 精确校验），拒绝无法编码为 UTF-8 的孤立代理码位（`[\ud800-\udfff]`）。
2. **固定字典结构**：构造仅包含 `domain`、`tool`、`payload`、`v`、`kid`、`ts`、`nonce` 七个键的对象，明确排除 `tag`。
3. **确定性序列化**：使用 `json.dumps(body, ensure_ascii=False, sort_keys=True, separators=(",", ":"), allow_nan=False).encode("utf-8")`，固定键升序、无多余空白、保留 UTF-8 中文原文且禁止 `NaN`/`Infinity`。

### 2.2 客户端封装 `HmacSigner.seal`

在 [factory.py](factory.py) 中，`make_signer(kid, key)` 返回仅持有当前用户独立密钥的 `HmacSigner`：

- 封装时先对入参 `payload` 做防御性拷贝（`dict(payload)`），避免调用方后续修改原字典破坏已签发请求的完整性；
- 使用当前 Unix 秒级整数生成 `ts`，调用密码学安全随机数生成器 `secrets.token_hex(16)` 生成 16 字节（128 位熵、32 位小写十六进制）`nonce`；
- 调用 `encode_for_mac` 得到规范化字节串后计算 HMAC-SHA256，输出 64 位小写十六进制 `tag`，组装为不可变 `Request` 对象。

---

## 3 服务端校验顺序与持久化防重放

### 3.1 校验路径与顺序设计

服务端调用链路位于 [kit/gateway.py](../kit/gateway.py) 与 [factory.py](factory.py) 之间，遵循“结构检查 → 认证与完整性 → 时间窗口 → 权限判断 → 原子去重 → 业务执行”的严格顺序：

```mermaid
flowchart LR
    A["parse 结构校验"] -->|失败| E1["BAD_REQUEST"]
    A -->|通过| B["verify: 查找密钥 + HMAC 比对"]
    B -->|未知 kid 或 tag 不符| E2["AUTH_FAILED"]
    B -->|MAC 通过| C["verify: 检查 abs(now - ts) <= 60"]
    C -->|超窗| E3["EXPIRED"]
    C -->|在窗内| D["allowed: 1 号权限判断"]
    D -->|拒绝| E4["FORBIDDEN"]
    D -->|允许| F["claim: SQLite 原子插入 (user, nonce)"]
    F -->|唯一冲突| E5["REPLAY"]
    F -->|数据库故障| E6["抛出 sqlite3.Error -> STORAGE_ERROR"]
    F -->|登记已提交| G["execute: 写入/查询业务库"]
```

关键安全细节：

1. **先 MAC 后时间窗**：即使攻击者篡改了一条已过期消息或使用未知 `kid`，`verify` 也优先返回 `AUTH_FAILED`，避免泄露时间状态或用无效消息探测窗口。
2. **常量时间比对与未知身份防探测**：标签比对严格使用 `hmac.compare_digest`。当 `kid` 不存在于可信密钥表时，校验器仍用实例启动时生成的随机哑密钥执行一次 HMAC 与 `compare_digest` 再统一抛出 `Denied("AUTH_FAILED")`，降低通过耗时差异枚举有效 `kid` 的风险。
3. **认证与授权通过后再占号**：`claim` 位于 `verify` 和 `allowed` 之后，因此伪造请求、超窗请求以及 `alice` 的越权写入均不会写入去重表，防止攻击者借未授权请求消耗合法用户的 `nonce` 或撑爆去重库。

### 3.2 持久化去重与并发原子性

参考 RFC 9421 第 7.2.2 节“时间窗口 + 一次性编号”的防重放原则，[replay.py](replay.py) 在独立 SQLite 文件 `replay.sqlite` 中维护 `used_nonces` 表：

```sql
CREATE TABLE IF NOT EXISTS used_nonces (
    user TEXT NOT NULL CHECK(length(user) > 0),
    nonce TEXT NOT NULL CHECK(length(nonce) = 32),
    ts INTEGER NOT NULL,
    claimed_at INTEGER NOT NULL,
    PRIMARY KEY (user, nonce)
) WITHOUT ROWID, STRICT
```

实现要点如下：

- **原子判重与并发串行化**：每次 `claim` 使用 `isolation_level=None` 手动开启 `BEGIN IMMEDIATE` 写事务，并通过 `sqlite3.connect(..., timeout=5.0)` 在 C 层启用 5 秒忙等待。相较默认的 `DEFERRED` 事务，`BEGIN IMMEDIATE` 在事务开始即获取写锁并遵守忙等待超时，不会在多线程、多实例或多进程并发竞争同一 `(user, nonce)` 时误触发 `SQLITE_BUSY` 死锁退避，从而保证并发提交的相同请求**严格至多一个提交成功**，其余立即命中主键冲突。
- **跨用户隔离与强类型约束**：联合主键为 `(user, nonce)`，不同用户独立命名空间；`WITHOUT ROWID, STRICT` 与 `CHECK` 约束在存储层拒绝空用户、非法长度 `nonce` 与非整数时间戳，且初始化阶段明确禁止 `:memory:` 内存库，确保跨进程与重启持久化。
- **精确异常处理（Fail-Closed）**：仅当 `sqlite3.IntegrityError.sqlite_errorcode` 属于 `SQLITE_CONSTRAINT_PRIMARYKEY`（1555）或 `SQLITE_CONSTRAINT_UNIQUE`（2067）时，回滚事务并抛出 `Denied("REPLAY")`。表缺失、磁盘满、文件只读、权限不足等其他 `sqlite3.Error` 均原样向上传播，由 [p2_mcp/server.py](../p2_mcp/server.py) 返回 `STORAGE_ERROR`，网关立即中止，**绝不进入业务写入，也不伪装为重放拦截**。
- **与 1 号理论证明的衔接**：上述实现直接满足 [p1_policy/design.md](../p1_policy/design.md) 第 3.2 节中“同一已认证请求至多写入一次”的三个核心前提——同一 `(user, nonce)` 具有唯一约束、跨重启持久化保留、以及登记失败或异常时立即阻断业务执行。

---

## 4 密钥生命周期管理与运维约束

为满足课程大作业对密钥管理与异常处理的分析要求，本模块明确以下规范：

1. **生成**：每名用户使用操作系统密码学安全随机源（`secrets.token_bytes(32)`）独立生成 256 位密钥；禁止在多用户间共享同一密钥，禁止使用弱口令或可预测种子派生。
2. **分发与保管**：
   - 正式部署时，客户端仅通过本机受限权限配置文件或密钥管理服务获取本人密钥，服务端从只读受限配置读取 `kid -> key` 映射；
   - 本地测试夹具（[p2_mcp/live.py](../p2_mcp/live.py)）每次启动动态生成两把临时随机密钥，通过子进程环境变量传递给本地 stdio 服务端，且 [p2_mcp/server.py](../p2_mcp/server.py) 读取后立即 `os.environ.pop` 清除，仅适用于可信本机联调；
   - 严禁将任何密钥写入源代码仓库、请求参数、控制台输出、日志文件或演示视频。`HmacSigner.__repr__`、`HmacGuard.__repr__` 及 `Denied` 异常均不输出密钥或原始标签，初始化时对传入的 `keys` 映射做防御性拷贝。
3. **轮换与停用**：
   - **当前 v1 接口（`keys: Mapping[str, bytes]`）**：按 [接口约定](../接口约定.md) 与 [p1_policy/rules.py](../p1_policy/rules.py)，`kid` 与用户名一对一绑定（`alice`、`bob`），`verify` 直接返回已验证的 `kid` 作为授权身份。因此 v1 轮换密钥采用受控切换窗口：在客户端与服务端同步更新该用户的 32 字节密钥并重启生效，同时**保留 `replay.sqlite` 不清空**。
   - **生产平滑轮换扩展（零停机）**：若生产环境需要无中断轮换，可将服务端密钥表扩展为 `kid -> (user, key)` 映射（使多个密钥版本如 `bob-v1`、`bob-v2` 均解析为同一规范身份 `user="bob"`，授权与 `(user, nonce)` 去重均以规范身份为准），在新旧密钥并存至少 `2 × max_skew = 120` 秒后移除旧 `kid`；1 号的网关测试已为此预留了 `verify` 返回值与 `kid` 解耦的验证逻辑。
   - **应急撤销**：发现某用户密钥泄露时，立即从服务端密钥表中移除对应条目（使后续请求直接返回 `AUTH_FAILED`），且绝不清空去重库记录。
4. **去重库清理边界**：
   - 课程实验与演示期间保留全部 `used_nonces` 记录，不做清理；
   - 若未来在生产环境引入周期清理，仅允许删除满足 `ts < now - max_skew - Δ`（其中 `Δ` 为预留安全余量，覆盖时钟抖动与在途事务）的过期记录，严禁提前删除仍可能通过时间窗口检查的 `nonce`。

---

## 5 模块验证结果与范围说明

在 Windows、Python 3.12.10、SQLite 3.49.1 与 `mcp==1.30.0`（项目 `.venv`）环境下，使用真实 3 号安全模块配合公共网关、1 号真实权限表和 2 号真实 MCP/SQLite 服务完成以下可复现检查：

| 命令 | 测试规模与结果 | 覆盖核心验证点 |
|---|---|---|
| `.\.venv\Scripts\python.exe -X utf8 -m unittest -v p3_security.test_guard` | 15 项全部通过 | 规范化编码字节一致性、非法类型/代理码位拒绝、密钥长度校验与防泄漏、未知身份/错密钥/全字段篡改（含跨工具替换）、`±60s` 与 `±61s` 边界、先 MAC 后时间窗顺序、认证/授权/超窗失败不占 nonce、16 线程并发重放、8 实例共享去重库并发、4 进程跨进程并发重放、重开数据库重放、删表/损坏文件/非重复约束冲突拦截、以及经真实 MCP stdio 的端到端安全验收 |
| `python -X utf8 test_contract.py 3` / `1 2 3` | 9 项均通过 | 3 号独立接入及 1+2+3 号进程内联调通过 |
| `.\.venv\Scripts\python.exe -X utf8 run.py demo --target secure` | 正常通过 | 真实 MCP stdio 安全版查询 P001 合计 120、写入报告 1 并通过数据库回读核对 |
| `.\.venv\Scripts\python.exe -X utf8 -m unittest discover -v` | 49 项全部通过 | 全仓库 1/2/3 号测试与控制台集成测试无回归 |

**验证范围说明**：本节结果验证了 3 号安全模块自身的密码正确性、并发与持久化防重放、失败关闭语义以及真实 MCP `secure` 链路可运行性；三类攻击的正式取证报告与 CSV 证据由 4 号执行 `python run.py qa --target secure` 产出，安全时延开销与优化收益由 5 号在 `baseline` / `secure` / `optimized` 三组下实测给出。
