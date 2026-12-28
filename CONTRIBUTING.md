# 五人协作说明

从 main 创建自己的分支。每次改动通过 Pull Request 合并，先运行测试并检查 GitHub Actions。仓库所有者在 Settings → Collaborators 中邀请需要写权限的成员。没有写权限的成员也可通过 Fork 提交 PR。

| 人员 | 建议分支 | 负责目录与联调入口 |
|---|---|---|
| 1 号 | feature/policy | p1_policy，维护 kit 和权限表 |
| 2 号 | feature/mcp | p2_mcp、run.py、scripts、部署文档与集成 |
| 3 号 | feature/security | p3_security，提供 make_signer、make_guard |
| 4 号 | feature/qa | p4_qa，记录返回码和写入增量 |
| 5 号 | feature/benchmark | p5_bench，统一计时、保留原始数据 |

以 3 号为例，在本地工作目录执行以下命令。

```powershell
git clone https://github.com/zczc66/MCP-system.git
cd MCP-system
git switch -c feature/security
.\scripts\lab.ps1 all
# 修改模块后复测
.\scripts\lab.ps1 test
git add p3_security
git diff --cached
git commit -m "实现认证与请求去重"
git push -u origin feature/security
```

在 GitHub 发起目标为 main 的 PR。跨目录修改请对应负责人复核。涉及 kit/contract.py、kit/gateway.py、工具名、认证字段或错误码时，先讨论兼容性，同步更新接口说明与契约测试。保留 P001 合计 120，P002 仅作拒绝测试。不得将本地密钥、真实请求、数据库或实验日志提交到公开仓库。

## 联调顺序

1. 全员先运行 baseline 和现有测试。模拟测试只用于检查模块接口。
2. 1、3 号交付后，2 号执行 `python run.py demo --target secure`，确认数据库增量。
3. 4 号执行 `python run.py qa --target secure`，核对正常、篡改、重放和越权结果。
4. 5 号先测 baseline 和 secure，再按实测瓶颈优化。4 号复跑优化版安全用例。
5. 2 号打包，另一名组员在干净环境复跑。上述 python 命令均使用项目虚拟环境。
