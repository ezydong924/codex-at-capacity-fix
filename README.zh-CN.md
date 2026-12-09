<br>

<h1 align="center">Codex「Selected model is at capacity」修复</h1>

<p align="center"><strong>终止 <code>Selected model is at capacity. Please try a different model.</code> 与 <code>Reconnecting… /5</code> 的循环。</strong></p>

<p align="center">本机重试中继：只在输出前重试，并处理 HTTP 200 静默断流、空 <code>Content-Type</code> 与 319 秒 <code>Retry-After</code> 提示。</p>

<p align="center"><sub>仅本机 &nbsp; / &nbsp; Python 3.9+ &nbsp; / &nbsp; 仅标准库 &nbsp; / &nbsp; Windows · macOS · Linux &nbsp; / &nbsp; MIT</sub></p>

<p align="center"><a href="#快速开始">快速开始</a> · <a href="#验证修复">验证</a> · <a href="AGENTS.md">AI 修复手册</a> · <a href="docs/fix-runbook.zh-CN.md">中文手册</a> · <a href="CHANGELOG.md">更新日志</a></p>

<p align="center"><a href="README.md">English</a></p>

<br>

> 它缓解容量报错造成的中断，不增加服务端容量，也不能改善模型质量。使用前请阅读[局限](#局限)。

<br>

## 三步修好

1. **先离线证明修复有效**（无需账号、无需网络）：`python tools/verify_fix.py` → `VERIFY: PASS`。
2. **安装**对应系统：`scripts/install.ps1`、`scripts/install-mac.sh` 或 `scripts/install-linux.sh`，见[快速开始](#快速开始)。
3. **完全重启 Codex**，新建对话，再试之前失败的 `/compact` 或长回合。

**AI 代理**请按 [AGENTS.md](AGENTS.md) 或 [docs/fix-runbook.zh-CN.md](docs/fix-runbook.zh-CN.md) 逐步执行。手册是确定性的，并以明确的成功标准收尾。

<br>

## 是否符合你的情况

仅在出现以下一种或多种情况时适用：

- 正常对话中反复出现 `Selected model is at capacity. Please try a different model.`；
- 回答中途反复显示 `Reconnecting… /5`；
- `/compact` 报同样的 capacity 错误。

以下情况**不适用**：登录过期、用量配额耗尽、上下文长度错误、网络故障、模型质量抱怨。它们是
不同的失败，会原样透传。

原因一句话：容量拒绝是以 `error` 事件（`code: "server_is_overloaded"`）出现在 **HTTP 200** 的
SSE 流里的，而且常常先来一段只有占位事件的"假开头"，所以只看 HTTP 状态码的重试永远不会触发。

<br>

## 修复了什么

`relay/relay.py` 是单文件、仅标准库的 HTTP 中继，监听 `127.0.0.1`，位于 Codex 与官方端点之间：

1. **识别满载**——`server_is_overloaded`、`server_overloaded`、`service_unavailable_error`、
   `flex_unavailable`、`queue_full`，以及 HTTP 429/5xx。
2. **只在提交前重试**——一旦开始输出，后续事件原样透传、不再重试，输出绝不重复。
3. **处理静默断流**——HTTP 200、空 `Content-Type`、只有占位事件（空 assistant 消息、reasoning
   item、content part）的开头，随后是内嵌 overload 事件或静默关闭。这些都会重试；占位事件不再
   被视为已提交输出。
4. **限制内嵌提示**——319–369 秒的 `Retry-After` 不能吃掉整个预算；`--retry-after-cap` 默认
   30 秒。
5. **你停它就停**——Codex 取消回合或退出后，放弃重试，不空耗额度。

其余内容逐字节透传：请求体（含 zstd 压缩）、认证头、SSE 负载都不改动。背景与测量数据见
[docs/silent-overload-streams.zh-CN.md](docs/silent-overload-streams.zh-CN.md)、
[docs/findings.zh-CN.md](docs/findings.zh-CN.md)。

<br>

## 验证修复

```
python tools/verify_fix.py              # 离线证明，无需账号与网络
python tools/verify_fix.py --installed  # 额外打印 base URL 与监听可达性
```

验证器会启动真实 relay，对接本地假上游，精确复现故障：HTTP 200、空 `Content-Type`、只有占位
事件的开头、带 319 秒 `Retry-After` 的内嵌 overload 事件、静默 EOF，以及输出之后的断流。它断言
前三种情况会重试且不重复输出、已提交输出绝不重放、普通 JSON 原样透传。最终出现 `VERIFY: PASS`
且退出码为 0，才是与安装无关的修复证据；真实环境还要在完全重启 Codex 后跑一次普通对话。详细
步骤与排障表见 [AGENTS.md](AGENTS.md)、[docs/fix-runbook.zh-CN.md](docs/fix-runbook.zh-CN.md)。

<br>

## 快速开始

<details>
<summary><strong>Windows 安装</strong></summary>

```powershell
git clone https://github.com/ezydong924/codex-at-capacity-fix.git
cd codex-at-capacity-fix
powershell -ExecutionPolicy Bypass -File scripts\install.ps1
```

用户有自己的 HTTP 代理时加 `-Proxy http://127.0.0.1:7897`；其他选项：`-Port`、`-StateDir`、
`-NoConfig`、`-NoAutostart`。按上面的写法使用 `-ExecutionPolicy Bypass`，不需要管理员权限。

安装器会：

1. 定位 Python 3.9+（仅标准库）。
2. 在改动任何东西前预检 `config.toml`；无法安全拼接时什么都不装，并说明原因。
3. 在 `HKCU\...\Run` 注册隐藏启动器与看门狗——没有控制台窗口。启动器、identity key 与日志位于
   `%USERPROFILE%\.codex-overload-fix`。
4. 等待目标 relay 的签名就绪校验（不只是端口开着），然后只改本项目在 `config.toml` 的两处
   条目指向它。安装前文件会被备份，卸载时逐字节恢复。

停止：`scripts\uninstall.ps1`。

</details>

<details>
<summary><strong>macOS 安装</strong></summary>

```bash
git clone https://github.com/ezydong924/codex-at-capacity-fix.git
cd codex-at-capacity-fix
bash scripts/install-mac.sh
```

注册为用户级 LaunchAgent（`~/Library/LaunchAgents/com.codex-overload-fix.relay.plist`），无需
管理员权限，`KeepAlive` 自动重启。选项：`--port`、`--proxy`、`--python-path`、`--state-dir`、
`--no-autostart`、`--no-config`、`--dry-run`。

```bash
bash scripts/install-mac.sh --dry-run            # 先检查
bash scripts/install-mac.sh --proxy http://127.0.0.1:7897
bash scripts/uninstall-mac.sh                    # 加 --purge 同时删除日志
```

</details>

<details>
<summary><strong>Linux 安装</strong></summary>

```bash
git clone https://github.com/ezydong924/codex-at-capacity-fix.git
cd codex-at-capacity-fix
bash scripts/install-linux.sh
```

注册为 systemd `--user` 服务（`~/.config/systemd/user/codex-overload-fix.service`），无需 root，
`Restart=always`。选项：`--port`、`--proxy`、`--python-path`、`--state-dir`、`--no-autostart`、
`--no-config`、`--dry-run`、`--linger`（或 `loginctl enable-linger $USER`，SSH 退出后仍运行）。
没有 `logind` 的 WSL2/容器会写好 unit 并打印手动启动命令。

```bash
bash scripts/uninstall-linux.sh
```

</details>

**三个平台的通用成功标志：** 在 `127.0.0.1:8787` 上通过验证的监听中继；安装前备份
`config.toml.overload-fix.<hex>.bak`；根部配置含 `model_provider = "openai"` 与
`openai_base_url = "http://127.0.0.1:8787"`。之后完全重启 Codex。

**升级：** 先运行卸载脚本，再安装。旧 relay 无法通过 identity 校验，其端口不会被复用。

<br>

## 配置与卸载

安装器只改 `~/.codex/config.toml`（Windows 为 `%USERPROFILE%\.codex\config.toml`；设置了
`$CODEX_HOME` 则为 `$CODEX_HOME/config.toml`）里的上述两个根部条目。注释、键顺序、CRLF 与 BOM
都会保留；遇到不理解的格式会拒绝而不是猜测；安装→卸载逐字节一致。

卸载脚本会**先**从备份恢复配置，**再**停止 relay；若文件已不再匹配写入内容，它不会停止任何
东西。除非用户要求，不要清除日志或备份。之后重启 Codex。

使用 `--no-config` / `-NoConfig` 时，安装器只打印片段：`model_provider = "openai"` 与
`openai_base_url = "http://127.0.0.1:8787"`。

<br>

## 手动启动

任意支持 Python 3.9+ 的系统——不装脚本、不注册自启动：

```bash
python3 relay/relay.py --port 8787 --log relay.log --max-attempts 30 --backoff-base 1 --backoff-max 8
```

然后写入同样的两个配置条目并重启 Codex。

<br>

## 可选的本地可视化面板

```bash
python dashboard/server.py            # http://127.0.0.1:8899/
python dashboard/server.py --log "/path/to/relay.log" --minutes 120
```

只读当前日志，显示请求数、重试、已开始流、重试耗尽、取消与 HTTP 错误。不捕获回答或凭据，不
暴露原始日志，仅绑定回环并做 Host/Origin 校验。"已开始流"只表示转发开始，不代表回答完成。
Ctrl+C 停止；不随登录启动。

<br>

## 通过 Skill 调用

Skill 位于 `skills/codex-overload-fix/`。请保留完整仓库目录：Skill 会向上两级解析项目。

1. 用你的代理的本地 Skill 机制安装该目录（支持项目级 `.agents/skills` 的客户端可放到
   `.agents/skills/codex-overload-fix/`）。
2. 提问："用 codex-overload-fix skill 诊断我反复出现的 Codex 容量错误。安装 relay 前先解释
   会改什么。"
3. 授权安装并验证："用 codex-overload-fix skill 在这台机器上安装并验证本地 relay。"
4. 完全重启 Codex。撤销："用 codex-overload-fix skill 移除 relay 并恢复我的配置。"

仅安装 Skill 不会启动服务、不会改配置。见 [SKILL.md](skills/codex-overload-fix/SKILL.md)。

<br>

## 排障

| 现象 | 含义 | 处理 |
| --- | --- | --- |
| 安装器：identity 校验失败 / 端口占用 | 端口冲突或启动慢 | 停止并报告 8787 被占用；改用 `-Port`/`--port`，不要杀进程。 |
| 安装器：配置编辑被拒绝 | TOML 形态无法安全拼接 | 报告原文；不要手改。 |
| `--installed`：listener unreachable | relay 未运行 | 重跑安装器；Unix 查 `launchctl print gui/$UID/com.codex-overload-fix.relay` 或 `systemctl --user status codex-overload-fix`。 |
| 重启后仍报错 | 配置未加载或上游仍拒绝 | 确认 Codex 实际读取的配置含 `openai_base_url`；看日志 retry 行。 |
| resume 报 provider mismatch | 推理前的客户端错误 | 加再多重试也无效；不要改会话文件或数据库。 |
| 偶发一次错误后正常回答 | 正常重试 | 预期行为，无需处理。 |

<br>

## 局限

- **不解决配额、登录或网络问题。** 它们是不同的错误，会原样透传。
- **不解决模型降智。** 如果模型本身变笨了，这里没有任何东西能改变它。中继把**完全用不了**变成
  **能用**，不会让模型变聪明。
- **服务端容量与账号级分配不属于本地软件。** 本项目只重试服务器已经拒绝的请求。
- **提交后的失败属于客户端。** 首个输出 token 之后，relay 不会重放已提交输出。
- **客户端必须认 `openai_base_url`**，并能从 WebSocket 回落到 HTTP/SSE。否则 relay 不在链路上。
- **样本有限。** 关联文档中的请求体积数据是历史观察，不是普适的账号路由规律。
- **账号风险不为零。** 任何改变请求时序的客户端都超出默认行为；本中继不共享凭据、不绕过配额，
  只重发服务器已经拒绝的请求。保守起见可把 `--max-attempts` 降到 10 并拉长退避。

<br>

## 开发

```
python -m unittest discover -s tests
python tools/verify_fix.py
```

贡献者规则（TOML 拼接、卸载顺序、Windows 启动器与看门狗、发布包构建）见
[docs/contributing.md](docs/contributing.md)。部分机器上非 ASCII Python 路径会因 PowerShell 代码页
导致一个 Windows 安装器测试失败；它与 relay 无关，上游基线同样可复现。

<br>

## 许可证与出处

MIT。本仓库是基于 [NewBeeM4n/codex-overload-fix](https://github.com/NewBeeM4n/codex-overload-fix)
的独立构建，包含 2026 年 12 月 9 日的静默断流修复。原始版权声明保留在 [LICENSE](LICENSE)。与
OpenAI 无关。`docs/` 中的历史上游笔记仅作技术背景；安装器、验证器与手册由本仓库维护。