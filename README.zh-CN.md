<br>

<h1 align="center">Codex「Selected model is at capacity」</h1>

<p align="center"><strong>这个报错不是它字面上的意思。已经有人修掉了大半。下面是我这边仍然坏掉的那一段。</strong></p>

<p align="center"><sub>仅本机 &nbsp; / &nbsp; Python 3.9+ &nbsp; / &nbsp; 仅标准库 &nbsp; / &nbsp; Windows · macOS · Linux &nbsp; / &nbsp; MIT</sub></p>

<p align="center"><a href="#先说结论">先说结论</a> · <a href="#欠的账newbeem4n-的中继">欠的账</a> · <a href="#对我仍然坏掉的那一段">仍然坏掉的部分</a> · <a href="#安装">安装</a> · <a href="AGENTS.md">AI 修复手册</a> · <a href="docs/fix-runbook.zh-CN.md">中文手册</a></p>

<p align="center"><a href="README.md">English</a></p>

<br>

> 这是止血带，不是解药。它压住的是中断，不增加服务端容量、不提高配额、也不会让模型变聪明。
> 安装前请读[它不解决什么](#它不解决什么)。

<br>

## 先说结论

1. `Selected model is at capacity. Please try a different model.` 几乎从来不是"模型"的问题。它是以
   `error` 事件出现在 **HTTP 200 的 SSE 流里**的，所以任何只看状态码的重试都看不见它。
2. [NewBeeM4n 的中继](https://github.com/NewBeeM4n/codex-overload-fix) 已经解决了常见情况：在输出
   之前重试。我用过它，也很感谢它。如果你还没试过，应该先试它。
3. 但在我这里它仍然会循环：上游有时回 **HTTP 200 + 空 `Content-Type`**，先发一串只有占位事件的
   "假开头"，然后要么发 `server_is_overloaded`，要么直接断开——内嵌的 `Retry-After` 是
   319–369 秒。旧中继把这具身体原样转发了，还把占位事件当成输出提交了。这个独立构建补的就是
   这一段，并且附了一个离线证明，省得你只听到我一句"感觉好了"。

**现在就想修：** `python tools/verify_fix.py` → `VERIFY: PASS`；用对应系统的安装脚本；完全重启
Codex；新建对话，再试之前失败的 `/compact`。

<br>

## 欠的账：NewBeeM4n 的中继

我不是从零发现这些的。地基是 [**NewBeeM4n/codex-overload-fix**](https://github.com/NewBeeM4n/codex-overload-fix)，
MIT 许可。这句话必须说清楚：没有它，我现在还在每两轮就重启一次 Codex。

它做对了什么，也是我原样保留的部分：

- 它在**流内部**识别满载——`server_is_overloaded`、`service_unavailable_error`、
  `flex_unavailable`、`queue_full`、HTTP 429/5xx——而不是盯着状态行。
- 它**只在第一个输出 token 之前**重试，所以同一个回答永远不会出现两遍。
- 三个平台都装成隐藏的用户级服务，只改 `config.toml` 根部的两处；按字符区间拼接而不是重新序列化
  TOML，有备份，卸载逐字节还原。
- Windows 启动器刻意不闪控制台窗口——每隔几秒闪一次本身就是个 bug。这部分不是我的工作。

如果上游中继能解决你的情况，就用它。它更小、更老、看的人比我这里多。再放一次链接：
**https://github.com/NewBeeM4n/codex-overload-fix**。谢谢。

<br>

## 对我仍然坏掉的那一段

装上上游中继之后，普通回合确实好转了——然后同一条线程还是反复掉进 `Reconnecting… /5`，接着就是
满载提示，通常发生在 `/compact`。中继日志里看到的不是常见形状的满载响应，而是这样：

```
HTTP/1.1 200 OK
Content-Type:            ← 空的

data: {"type":"response.created","response":{"output":[]}}
data: {"type":"response.output_item.added","item":{"type":"message","role":"assistant","content":[]}}
data: {"type":"response.output_item.added","item":{"type":"reasoning"}}
data: {"type":"response.content_part.added"}
data: {"type":"response.reasoning_summary_part.added"}

data: {"type":"error","error":{"code":"server_is_overloaded",
       "headers":{"retry-after":"319"}}}
```

或者同样的开头，然后连接直接结束——没有结束事件，没有错误，什么都没有。

旧路径上坏了两件事，而这两件只要只看 HTTP 状态就都看不见：

1. **空 `Content-Type` 没有被当成 SSE 解析。** 整段身体被当作不可读的流转发，内嵌的 overload
   事件根本没被识别。Codex 收到一条死流，于是重连。
2. **占位事件被算成了输出。** `response.created`（output 为空）、空的 assistant 消息、reasoning
   item、content part——它们都不包含答案，却把响应"提交"了。提交之后，中继按规则不能再重试。
   于是错误赢了。

还有第三个更安静的问题：内嵌提示写着 319 秒。一条提示就能吃掉整个 300 秒预算，就算重试逻辑是
对的，等待也比客户端愿意待的时间更长。

这就是这个构建要补的洞。

<br>

## 改了什么

`relay/relay.py` 仍然是一个文件、只用标准库、不需要碰的内容逐字节透传。区别在这几处：

- **空 `Content-Type` 按 SSE 解析**，内嵌的 overload 事件不再被盲目转发。
- **占位事件不再提交。** 空 assistant 消息、reasoning item、content part，都不再结束重试窗口。
- **输出前的提前 EOF 可重试**，而不是被当成一条完整结束的流。
- **`--retry-after-cap`**（默认 30 秒）限制内嵌 `Retry-After`，319 秒的建议吃不掉整个重试预算。
- 第一个真实输出 token 之后依然不可碰：中继只转发、不重放。这条保证正是这个方案能安全存在的
  原因。

修复本身留下的现场记录，如实写在这里：一个新会话在三次 overload 重试后返回了 `PONG`；一条
263 KB / 363 项的长线程在六次连接错误加一次 319 秒（被截到 30 秒）的提示之后正常回答。两组观察，
不是对你账号的承诺。

<br>

## 证据，不是感觉

我不想让这又是一个"相信我，感觉好多了"的 README。所以仓库里带了一个离线端到端验证器：

```
python tools/verify_fix.py
```

它启动真实中继，对接一个本地假上游，精确复现上面那条故障——HTTP 200、空 `Content-Type`、占位
开头、带 319 秒提示的内嵌 overload、静默 EOF，以及输出开始之后的断流——然后断言：

```
VERIFY scenario=hidden-overload-and-silent-eof-retried result=PASS calls=3 elapsed=...
VERIFY scenario=post-commit-drop-not-replayed result=PASS calls=1 elapsed=...
VERIFY scenario=json-passthrough-untouched result=PASS calls=1 elapsed=...
VERIFY: PASS
```

不需要账号、不需要网络、不需要装 Codex。如果你的 checkout 没有打印 `VERIFY: PASS`（退出码 0），
就不要装。装好之后，`python tools/verify_fix.py --installed` 还会报告配置的 base URL 和监听是否
可达。

<br>

## 为什么大线程更容易中招——以及免费的那一半

上游的测量值得重复，因为它解释了故障的形状。同一台机器、同一个账号上的 71 次 `/responses`
调用，所需尝试次数不是渐变，是悬崖：

| 请求体 | n | 所需尝试（均值） | 最差 |
|---|---|---|---|
| < 100 KB | 20 | 1.95 | 5 |
| 100–200 KB | 24 | 1.96 | 9 |
| 200–500 KB | 23 | 1.74 | 4 |
| **> 500 KB** | **4** | **6.75** | **9** |

长线程每一轮都要重发整段历史。实测有一条线程压缩前约 724 KB，而一个新对话约 89 KB。所以修复的
另一半是免费的，和这个仓库没有关系：

**开一个新对话。** 在新线程里把任务做完，旧线程留着查阅。这是你手上效果最大的杠杆，而且不花钱。

<br>

## 安装

安装器是上游的，里面换成了这个构建的中继。Python 3.9+，无依赖，不需要管理员权限。

<details>
<summary><strong>Windows</strong></summary>

```powershell
git clone https://github.com/ezydong924/codex-at-capacity-fix.git
cd codex-at-capacity-fix
powershell -ExecutionPolicy Bypass -File scripts\install.ps1
```

有自己的 HTTP 代理时加 `-Proxy http://127.0.0.1:7897`；`-Port`、`-StateDir`、`-NoConfig`、
`-NoAutostart` 按文档行为。启动器、identity key 和日志在 `%USERPROFILE%\.codex-overload-fix`。
卸载：`scripts\uninstall.ps1`。

</details>

<details>
<summary><strong>macOS</strong></summary>

```bash
git clone https://github.com/ezydong924/codex-at-capacity-fix.git
cd codex-at-capacity-fix
bash scripts/install-mac.sh
```

用户级 LaunchAgent，`KeepAlive` 自动重启。`--dry-run` 只打印 plist，不改任何东西。卸载：
`scripts/uninstall-mac.sh`（`--purge` 同时删除日志）。

</details>

<details>
<summary><strong>Linux</strong></summary>

```bash
git clone https://github.com/ezydong924/codex-at-capacity-fix.git
cd codex-at-capacity-fix
bash scripts/install-linux.sh
```

systemd `--user` 服务，`Restart=always`。通过 SSH 使用的机器加 `--linger`（或
`loginctl enable-linger $USER`）。卸载：`scripts/uninstall-linux.sh`。

</details>

**一次好的安装长这样：** `127.0.0.1:8787` 上有通过验证的中继；旁边有备份
`config.toml.overload-fix.<hex>.bak`；配置根部有这两行：

```toml
model_provider = "openai"
openai_base_url = "http://127.0.0.1:8787"
```

然后**完全重启 Codex**。配置只在启动时读取，不重启等于没装。

如果安装器拒绝修改 `config.toml`，它会一个字都不写，只打印片段。这是故意的。不要绕过去手改——
把原文报出来。

<br>

## 验证、还原，以及其余

- **实测：** 重启 Codex，新建对话，发一句简单问题，再试之前失败的 `/compact`。日志里偶尔一行
  重试是正常的；循环不是。
- **卸载：** 运行对应平台的卸载脚本。配置会**先**从备份恢复，**再**停止中继。除非你确定，不要
  清除日志或备份。
- **手动启动**（任意系统）：`python3 relay/relay.py --port 8787 --log relay.log --max-attempts 30
  --backoff-base 1 --backoff-max 8`，然后写入那两行配置。
- **可视化面板**（可选）：`python dashboard/server.py`，打开 `http://127.0.0.1:8899/`。只读日志
  计数，不捕获回答或凭据。
- **Skill：** 确定性流程在 [AGENTS.md](AGENTS.md)；中文镜像在
  [docs/fix-runbook.zh-CN.md](docs/fix-runbook.zh-CN.md)；可安装的 Skill 在
  `skills/codex-overload-fix/`。单装它不会启动服务。

<br>

## 如果还是失败

| 现象 | 含义 | 处理 |
| --- | --- | --- |
| 安装器：identity 校验失败 / 端口占用 | 端口冲突或启动慢 | 报告 8787 被占用；改用 `-Port`/`--port`，不要杀进程。 |
| 安装器：配置编辑被拒绝 | TOML 形态无法安全拼接 | 报告原文；不要手改。 |
| `--installed`：listener unreachable | 中继没在跑 | 重跑安装器；Unix 查 `launchctl print` / `systemctl --user status`。 |
| 完全重启后仍然循环 | 配置没加载，或上游仍在拒绝 | 确认 Codex 实际读取的配置含 `openai_base_url`；看日志里的 retry 行。 |
| resume 报 provider mismatch | 推理前的客户端错误 | 加再多重试也没用；不要改会话文件或数据库里的 provider。 |
| 偶发一次错误后正常回答 | 中继干了它该干的事 | 无需处理。 |

<br>

## 它不解决什么

- **配额、登录、网络故障。** 是不同的错误，原样透传。
- **模型降智。** 如果模型本身变笨了，这里没有任何东西能改变它。中继把**完全用不了**变成
  **能用**，不会让模型变聪明。
- **服务端容量或账号级分配。** 这是本地软件重试一个服务器已经拒绝的请求；不共享凭据、不绕过
  配额、不冒充任何人。
- **输出开始之后的任何事。** 提交后的失败属于客户端；中继不会重放已提交输出。
- **不认 `openai_base_url` 的客户端**，或无法从 WebSocket 回落到 HTTP/SSE 的客户端。那中继就
  不在链路上，我会直说，而不是假装连上了。
- **零账号风险。** 任何改变请求时序的客户端都超出默认行为。保守起见，把 `--max-attempts` 降到
  10 并拉长退避。

<br>

## 致谢

- **[NewBeeM4n/codex-overload-fix](https://github.com/NewBeeM4n/codex-overload-fix)** —— 中继、
  安装器、配置拼接、无控制台窗口的工作，以及上面引用的测量数据。没有它，这个构建不存在。谢谢
  作者。
- 在上游提交复现和 fork 的人——Job Object 看门狗 bug、SSE 分帧边界、事件覆盖，这些代码能在这里
  是因为他们。
- OpenAI，提供了官方的 `openai_base_url` 覆盖，让本地中继这件事成立。

这个构建里的错误是我的，不是他们的。

<br>

## 许可证

MIT。原始版权声明保留在 [LICENSE](LICENSE)。与 OpenAI 无关。`docs/` 里的历史笔记是转自上游的
技术背景；验证器、静默断流修复与手册由本仓库维护。更新日志：[CHANGELOG.md](CHANGELOG.md)。