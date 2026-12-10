# 修复手册（中文）

面向 AI 代理与用户：按顺序执行即可消除反复出现的 Codex 容量中断，或确认问题不在本仓库范围内。

## 1. 适用范围（先判断）

仅在用户同时出现以下情况时适用：

- 正常对话中反复出现 `Selected model is at capacity. Please try a different model.`；和/或
- Codex 回答中途反复显示 `Reconnecting… 5` 并重试；和/或
- `/compact` 报同样的 capacity 错误。

以下情况**不适用**：登录过期（401）、用量配额耗尽（提示 quota/limit 而非 capacity）、上下文长度
错误、网络故障、模型质量抱怨、其他服务商。不匹配就停止并说明原因。

原因一句话：容量拒绝是以 `error` 事件（`code: "server_is_overloaded"`）出现在 **HTTP 200** 的 SSE
流里的，而且常常先来一段只有占位事件的"假开头"，所以只看 HTTP 状态码的重试永远不会触发。
"换个模型试试"不是诊断。

## 2. 硬性安全规则（不可违反）

- 不读取、不打印、不复制 `auth.json`、token、完整请求体、会话数据库。
- 不手写、不用 TOML 库重写 `config.toml`；只用仓库自带安装器 / `scripts/configure_codex.py`，
  它会先备份，遇到无法安全拼接的格式会整体拒绝。
- 保留内置 `openai` provider，**不要**新建 `openai-retry`。
- 端口被占用或预检拒绝时：停止并报告原因，不要杀未知进程，不要手改 TOML。
- 中转只在本机转发客户端已有的认证头，安装只改本地配置，不换账号、不改配额、不改 provider 身份。
- 重试只发生在首个输出 token 之前，输出不会重复。
- 需要 Python 3.9+，只用标准库，无需 pip。Pillow 可选，只影响当前图片能否重压；没有它，历史
  图片仍会被替换。
- `--image-budget 0` 时请求体逐字节透传；预算为正时只改写图片部分，不要声称请求体完全未动。
  历史图片是被丢弃而非摘要，视觉上下文会丢失。
- 路径归一化只覆盖开头的 `/v1` 和重复的 `/backend-api/codex`，且仅限 Codex 上游；不要承诺
  Chat Completions、结尾斜杠或 absolute-form 的改写。
- 云执行器（`codex exec-server --remote ...`）不走本地 relay，不要声称已覆盖。

## 3. 第 0 步：在本地离线证明修复有效（不需要账号）

在仓库根目录运行：

```
python tools/verify_fix.py
```

预期最后几行：

```
VERIFY scenario=hidden-overload-and-silent-eof-retried result=PASS calls=3 elapsed=...
VERIFY scenario=post-commit-drop-not-replayed result=PASS calls=1 elapsed=...
VERIFY scenario=json-passthrough-untouched result=PASS calls=1 elapsed=...
VERIFY scenario=codex-v1-path-normalized result=PASS calls=1 elapsed=...
VERIFY scenario=historical-image-replaced result=PASS calls=1 elapsed=...
VERIFY: PASS
```

退出码 0。验证器会启动真实 relay、对接一个本地假上游，精确复现故障：空 `Content-Type`、只有
占位事件的开头、带 319 秒提示的内嵌 overload 事件、静默 EOF、以及输出之后的断流。它还检查
`GET /v1/models` 到达 Codex 上游时变成 `/backend-api/codex/models`，以及 `--image-budget` 会替换
历史图片但不丢当前文本。任一场景 FAIL 就不要安装，直接把输出报告给用户。

## 4. 第 1 步：安装

先向用户确认要修改配置并注册自启动（除非用户已经明确要求安装）。在仓库根目录运行。

**Windows**

```
powershell -NoProfile -ExecutionPolicy Bypass -File scripts/install.ps1
powershell -NoProfile -ExecutionPolicy Bypass -File scripts/install.ps1 -Proxy http://127.0.0.1:7897
```

**macOS**

```
bash scripts/install-mac.sh
bash scripts/install-mac.sh --proxy http://127.0.0.1:7897
```

**Linux**

```
bash scripts/install-linux.sh
```

只有当用户明确说出自己的代理时才传 `-Proxy`/`--proxy`，绝不猜测。其他选项：`--port`、
`--state-dir`、`--max-attempts`、`--total-budget`、`--retry-after-cap`、`--image-budget`、
`--no-autostart`、`--no-config`、`--dry-run`（Windows 对应 `-Port`、`-StateDir`、
`-MaxAttempts`、`-TotalBudget`、`-RetryAfterCap`、`-ImageBudget`、`-NoConfig`）。`--dry-run`
不修改任何东西。

实测配置（60 次、600 秒、15 秒上限、1 MiB 图片预算）是可选方案。只有用户明确要求与原始机器
相同的参数时才用，并先说明代价：重试更多意味着上游吃紧时负载更大，历史图片会丢上下文。代理
仍然只在用户命名时添加。

```
bash scripts/install-linux.sh --max-attempts 60 --total-budget 600 \
  --retry-after-cap 15 --image-budget 1048576
```

安装成功的标志：

- 输出 `verified relay listening on 127.0.0.1:8787`（Unix 在服务管理器报告 running 后打印等价就绪行）。
- `config.toml` 根部含 `model_provider = "openai"` 与 `openai_base_url = "http://127.0.0.1:8787"`。
- 配置旁存在安装前备份 `config.toml.overload-fix.<hex>.bak`。
- Windows 日志：`%USERPROFILE%\.codex-overload-fix\relay.log`；macOS/Linux 日志在安装器选定的
  状态目录内。

如果安装器只打印片段而没有改配置（`--no-config`、预检拒绝、或没有自启动支持），如实报告剩余
手动步骤，不要替用户手改。

## 5. 第 2 步：验证安装

```
python tools/verify_fix.py --installed
```

预期额外出现：

```
VERIFY installed=config openai_base_url=http://127.0.0.1:8787
VERIFY installed=listener reachable 127.0.0.1:8787
VERIFY: PASS
```

`--installed` 是信息性检查：读取 `CODEX_HOME`（默认 `~/.codex`）并尝试 TCP 连接配置的端口。
不要自行探测 relay 的 health 端点，它需要签名 nonce，不是受支持的独立检查方式。

## 6. 第 3 步：重启并实测

1. 让用户**完全退出并重新打开 Codex**（配置只在启动时读取）。
2. 新建一个对话（长线程每轮要重发数百 KB，新对话很小）。
3. 发一句简单问题，预期正常回答、无 capacity 提示。
4. 在出问题的线程上重试 `/compact`，预期不再进入循环。
5. 若仍报错：可能是 relay 已重试但上游持续拒绝，或客户端没读取配置。先看日志中的 retry 行，
   再按下面的表处理。

如实汇报：离线验证 PASS、监听可达是事实；只有用户重启后确认正常，才能说"修好了"。

## 7. 排障决策表

| 现象 | 含义 | 处理 |
| --- | --- | --- |
| 安装器：`relay identity could not be verified` / 端口占用 | 端口冲突或启动慢 | 停止并报告 8787 被占用；不要杀进程。建议换 `-Port`/`--port` 后重跑。 |
| 安装器：配置编辑被拒绝 | TOML 形态无法安全拼接 | 报告原文和打印的片段，不要手改。 |
| `--installed`：listener unreachable | relay 未运行 | 重跑安装器；Unix 查 `launchctl print gui/$UID/com.codex-overload-fix.relay` 或 `systemctl --user status codex-overload-fix`。 |
| 重启后仍报错 | 配置未加载或上游仍拒绝 | 确认 Codex 实际读取的配置（`CODEX_HOME`）里有 `openai_base_url`；看日志 retry 行。 |
| resume 报 provider mismatch | 推理前的客户端错误 | 加再多重试也无效；不要改会话文件或数据库里的 provider ID。 |
| 偶发一次错误后正常回答 | 正常重试 | 预期行为，无需处理。 |
| 登录/401/配额/上下文长度错误 | 不在范围内 | 明确告知用户；本 relay 不解决这些问题。 |

## 8. 卸载

```
powershell -NoProfile -ExecutionPolicy Bypass -File scripts/uninstall.ps1
bash scripts/uninstall-mac.sh     # 加 --purge 同时删除日志
bash scripts/uninstall-linux.sh
```

顺序是先从备份恢复配置，再停止 relay。除非用户要求，否则不要清除日志或备份。

## 9. 成功标准（全部满足才能说"已修复"）

1. `python tools/verify_fix.py` → `VERIFY: PASS`。
2. `python tools/verify_fix.py --installed` → 配置的 base URL + 监听可达。
3. 用户完全重启 Codex 后确认普通对话正常、无 capacity 提示。
4. 之前失败的 `/compact`（或长回合）已顺利完成。

## 10. 它不解决什么（必须如实说明）

- 不创造服务端容量、不改善模型质量、不提高配额、不改变路由。
- 它是止血带：压住的是中断，不是原因。另一半免费——缩短对话、少装不用的 skills/plugins/memory。
- 如果客户端不认 `openai_base_url`，或无法从 WebSocket 回落到 HTTP/SSE，relay 就不在链路上，
  如实报告，不要说已连接。
- 首个输出 token 之后的失败属于客户端，relay 不会重放已提交的输出。
- 云执行器不在 relay 链路上。
- `--image-budget` 管的是图片字节，不是请求体总字节。27 MB 的文本/工具输出仍是 27 MB，并且每次
  重试都会重发。只处理简单的 data-URL PNG/JPEG/WebP；GIF、SVG、`http(s)` 图片 URL，以及
  EXIF/ICC/透明通道的保留，都不处理。

## 11. 仓库开发

开发约定（TOML 拼接、卸载顺序、Windows 无窗口启动器、WMI 启动看门狗、发布包构建）见
[contributing.md](contributing.md)。测试：`python -m unittest discover -s tests`。

Windows 安装器测试 `test_install_selects_a_python_under_a_non_ascii_directory` 在本 checkout 上
已知失败：生成的启动器把非 ASCII 状态路径写坏了。它与 relay 无关，是既有问题；如实报告为已知
失败，不要说"测试全过"。

## 12. 出处与许可

本仓库是 [NewBeeM4n/codex-overload-fix](https://github.com/NewBeeM4n/codex-overload-fix)（MIT）的
独立构建，包含 2026 年 12 月 9 日的静默断流修复，以及 2026 年 12 月 10 日的图片预算与路径
归一化。原始版权声明保留在 `LICENSE`。与 OpenAI 无关。

不要在面向用户的文档里加入推广、捐赠或收集联系方式的内容。许可证：MIT。