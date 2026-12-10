<br>

<h1 align="center">Codex「Selected model is at capacity」</h1>

<p align="center"><strong>这个报错不是它字面上的意思。已经有人修掉了大半。下面是我这边仍然坏掉的那一段。</strong></p>

<p align="center">本机中继：在输出开始<em>之前</em>重试满载拒绝——包括 HTTP 200 的空 <code>Content-Type</code> 静默断流、只有占位事件的开头、提前 EOF，以及 319–369 秒的 <code>Retry-After</code> 提示。</p>

<p align="center"><sub>仅本机 &nbsp; / &nbsp; Python 3.9+ &nbsp; / &nbsp; 仅标准库 &nbsp; / &nbsp; Windows · macOS · Linux &nbsp; / &nbsp; MIT</sub></p>

<p align="center"><a href="#先说结论">先说结论</a> · <a href="#这个报错是什么">报错是什么</a> · <a href="#欠的账newbeem4n-的中继">欠的账</a> · <a href="#对我仍然坏掉的那一段">仍然坏掉的部分</a> · <a href="#上游-vs-本构建">对标</a> · <a href="#安装">安装</a> · <a href="#如果还是失败">排障</a> · <a href="AGENTS.md">AI 修复手册</a> · <a href="docs/fix-runbook.zh-CN.md">中文手册</a></p>

<p align="center"><a href="README.md">English</a></p>

<br>

> 这是止血带，不是解药。它压住的是中断，不增加服务端容量、不提高配额、也不会让模型变聪明。
> 安装前请读[它不解决什么](#它不解决什么)。

<br>

## 先说结论

1. `Selected model is at capacity. Please try a different model.` 几乎从来不是"模型"的问题。它是以
   `error` 事件出现在 **HTTP 200 的 SSE 流里**的，所以任何只看状态码的重试都看不见它。同一次
   响应的头部会带套餐与用量信息，而当时用量离上限还很远。
2. [NewBeeM4n 的中继](https://github.com/NewBeeM4n/codex-overload-fix) 已经解决了常见情况：在输出
   之前重试。我用过它，也很感谢它。如果你还没试过，应该先试它。
3. 但在我这里它仍然会循环：上游有时回 **HTTP 200 + 空 `Content-Type`**，先发一串只有占位事件的
   "假开头"，然后要么发 `server_is_overloaded`，要么直接断开——内嵌的 `Retry-After` 是
   319–369 秒。旧中继把这具身体原样转发了，还把占位事件当成输出提交了。提交之后按规则不能再
   重试，于是错误赢了。这个独立构建补的就是这一段，并且附了离线证明，省得你只听到我一句
   "感觉好了"。

**现在就想修：**

1. `python tools/verify_fix.py` → 最后一行是 `VERIFY: PASS`。
2. 用对应系统的安装脚本（见下文）。
3. 完全重启 Codex，新建对话，再试之前失败的 `/compact` 或长回合。

<br>

## 面向 AI 代理与编程助手

如果用户让你读这个仓库，请走固定路径，不要自由发挥：

1. **从头读完 [AGENTS.md](AGENTS.md)。** 它是唯一的规范手册：适用范围、安全规则、精确命令、
   预期输出、排障决策表、成功标准和回报模板。给消费机器索引的工具准备了 [llms.txt](llms.txt)；
   中文镜像在 [docs/fix-runbook.zh-CN.md](docs/fix-runbook.zh-CN.md)。
2. **碰配置之前先证明这个 checkout：** `python tools/verify_fix.py`。必须看到最后的
   `VERIFY: PASS` 且退出码 0；失败就停止并报告输出。
3. **先取得授权**再改配置或注册自启动（除非用户已经要求安装）。说明中继会把 Codex 已有的认证头
   转发到官方端点，安装保留内置 `openai` provider。
4. **用仓库自带安装器**。不要手写 `config.toml`、不要新建 `openai-retry` provider、不要在 8787
   被占用时杀进程。
5. **验证安装：** `python tools/verify_fix.py --installed` 必须显示配置的 `openai_base_url`，且
   监听可达。
6. **把重启步骤交回用户：** 配置只在启动时读取，用户必须完全退出并重开 Codex，然后新建对话、
   重试失败的 `/compact`。
7. **只报告你验证过的东西：** 范围是否匹配、证明输出、安装/备份/日志路径、撤销命令、以及诚实的
   局限。用户确认之前，不要说已经修复。

如果问题是 401、配额耗尽、上下文长度、网络故障或模型质量，停止：本仓库不解决。如果用户已经在用
上游中继且满意，不要为了替换而替换——这个构建只针对它没覆盖的静默断流。

<br>

## 实际效果，用文字说

上游 README 放的是截图。我不打算把别人的桌面搬过来，所以用文字写同样的前后对比：

| 之前 | 之后 |
| --- | --- |
| 多轮任务被 `Selected model is at capacity` 打断，回答重来或者直接死掉。 | 同样的任务跑完。日志里可能出现一次重试，然后正常输出。 |
| 长线程上的 `/compact` 在 `Reconnecting… /5` 里循环。 | `/compact` 完成；上游若拒绝，中继会在输出前重试，而不是把死流交给 Codex。 |
| 大线程每轮都更糟，因为每次都要重发约 724 KB。 | 新对话约 89 KB；加上中继，撞上悬崖的频率低得多。 |

<br>

## 这个报错是什么

它不是 5xx，也不是配额拒绝。拒绝是以一个裸 `error` 事件出现在一条成功的响应里的：

```json
{"type":"error","sequence_number":3,
 "error":{"type":"service_unavailable_error",
          "code":"server_is_overloaded",
          "message":"Our servers are currently overloaded. Please try again later."}}
```

HTTP 状态是 200，传输是 SSE，客户端读完一部分甚至整条流之后才判定这个回合失败。这就是为什么
"换个模型试试"会把人带偏，也是为什么"5xx 就重试"什么也改变不了。上游项目当时的观察还记录到，
同一次调用返回了 `x-codex-plan-type: plus`，用量百分比远低于上限。这些数据来自一台机器、一个
账号，但"200 之后的流内错误"这个形状，才是这里要处理的东西。

<br>

## 欠的账：NewBeeM4n 的中继

我不是从零发现这些的。地基是 [**NewBeeM4n/codex-overload-fix**](https://github.com/NewBeeM4n/codex-overload-fix)，
MIT 许可。这句话必须说清楚：没有它，我现在还在每两轮就重启一次 Codex。

它做对了什么，也是我原样保留的部分：

- **它看流内部，不看状态行。** 匹配 `server_is_overloaded`、`server_overloaded`、
  `service_unavailable_error`、`flex_unavailable`、`queue_full`，以及 HTTP 429/5xx。
- **它只在第一个输出 token 之前重试。** 一旦流被提交，后续事件原样透传，不再重试。输出永远
  不会重复。
- **你停它就停。** 它会探测客户端 socket；Codex 取消回合或退出后，重试被放弃，而不是空耗额度。
- **三个平台都装成隐藏的用户级服务。** Windows 是 `wscript` 启动器加 WMI 拉起的看门狗，不闪
  控制台；macOS 是带 `KeepAlive` 的 LaunchAgent；Linux 是带 `Restart=always` 的 systemd
  `--user` unit。都不需要管理员权限。
- **只改 `config.toml` 根部的两处。** `scripts/configure_codex.py` 按字符区间拼接，而不是用 TOML
  库重新序列化，所以注释、键顺序、CRLF 和 BOM 都能活下来。它先备份；遇到无法安全接管的形状会
  整体拒绝；卸载时逐字节还原。
- **本地用 HTTP 426 拒绝 WebSocket 升级**，让 Codex 回落到 HTTP/SSE，而不是把一条长连接升级
  硬塞给普通读取器。
- **保留内置 `openai` 身份**，设置官方支持的 `openai_base_url`。已有的 OpenAI 聊天能继续用，
  不需要把 provider 改名。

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

或者同样的开头，然后连接直接结束——没有结束事件，没有错误，什么都没有。从客户端看，这是一个
开始了又死掉的回答；从中继的角度看，这是响应本身——它无法把你不知道的事当作故障。

旧路径上坏了三件事，而这三件只要只看 HTTP 状态就都看不见：

1. **空 `Content-Type` 没有被当成 SSE 解析。** 整段身体被当作不可读的流转发，内嵌的 overload
   事件根本没被识别。Codex 收到一条死流，于是重连。
2. **占位事件被算成了输出。** `response.created`（output 为空）、空的 assistant 消息、reasoning
   item、content part——它们都不包含答案，却把响应"提交"了。提交之后，中继按规则不能再重试。
   于是错误赢了。
3. **内嵌提示写着 319 秒。** 一条提示就能吃掉整个 300 秒预算，就算重试逻辑是对的，等待也比
   客户端愿意待的时间更长。

这就是这个构建要补的洞。

<br>

## 上游 vs 本构建

左列没有一项是"错的"——对它能覆盖的场景，它是对的。差别在于那些在 200 已经发出去之后才到来的
故障形态。

| 故障形态 | 上游中继 | 本构建 | 为什么重要 |
| --- | --- | --- | --- |
| HTTP 429 / 5xx 拒绝 | 重试 | 重试 | 行为相同，都看得见状态行。 |
| 正常 `text/event-stream` 里的 `server_is_overloaded` | 重试 | 重试 | 行为相同。 |
| 空 `Content-Type` + 内嵌 overload | 当作不透明流转发，事件永远看不见 | 按 SSE 解析，识别并重试 | 就是产生 `Reconnecting… /5` 的静默断流。 |
| 只有占位事件的开头（`response.created` 空 output、空 assistant 消息、reasoning item、content part） | 视为已提交输出 | 延后，不提交 | 占位不是答案；在占位上提交会关掉重试窗口。 |
| 真实输出之前的静默 EOF | 视为流正常结束 | 重试 | 没回答就死掉的流，本来就不是有效回答。 |
| 内嵌 `Retry-After` 319–369 秒 | 原样等待，吃光预算 | `--retry-after-cap` 默认截到 30 秒 | 一条提示不该结束整个回合。HTTP 头 `Retry-After` 与 `retry-after-ms` 同样先采信、再截断。 |
| 首个真实输出之后的断流 | 不重放 | 不重放 | 提交语义就是安全保证；提交后的恢复属于客户端。 |
| 普通 JSON / 非 SSE 响应 | 透传 | 透传 | 不是流的东西没有理由去碰。 |
| WebSocket 升级 | 本地 426，客户端回落 HTTP/SSE | 相同 | 避免把长连接升级塞进错误的读取器。 |
| Provider 身份 | 内置 `openai` + 根部 `openai_base_url` | 相同 | 保留已有聊天，不新建 `openai-retry`。 |
| 配置编辑 | 区间拼接、备份、逐字节卸载 | 相同 | 安装器来自上游。 |
| 离线端到端证明 | 无 | `tools/verify_fix.py`，五个场景 | 不需要账号和网络就能验证修复。 |
| 确定性的 AI 手册 | 无 | `AGENTS.md` + 中文镜像 | 代理可以按精确步骤执行并核对成功标准。 |

<br>

## 2026 年 12 月 9 日更新：改了什么

`relay/relay.py` 仍然是一个文件（用上游的话说，一个 shim）、只用标准库、不需要碰的内容逐字节
透传。`--image-budget 0`（默认）时，请求体（含 zstd 压缩）、认证头、SSE 负载都不改动。区别在
这几处：

- **空 `Content-Type` 按 SSE 解析**，内嵌的 overload 事件不再被盲目转发。
- **占位事件不再提交。** 空 assistant 消息、reasoning item、content part，都不再结束重试窗口。
  它们和流头一起被缓冲；只有响应真正提交时才会回放给客户端。
- **输出前的提前 EOF 可重试**，而不是被当成一条完整结束的流。
- **`--retry-after-cap`**（默认 30 秒）限制内嵌 `Retry-After`；319 秒的建议吃不掉整个重试预算。
  HTTP 头同样先采信、再截断。
- **重试窗口本身有边界：** `--commit-deadline`（默认 120 秒）和 `--prelude-limit`（默认 1 MiB，
  超过就保守提交），坏掉的上游不能把回合无限期拖住。
- **停滞的流会被关闭**，且不重放 POST：`--stream-idle-timeout` 默认等于 `--timeout`（600 秒），
  也可以显式设置。
- **第一个真实输出 token 之后依然不可碰。** 中继只转发、不重放。这条保证正是这个方案能安全存在
  的原因。

修复本身留下的现场记录，如实写在这里：一个新会话在三次 overload 重试后返回了 `PONG`；一条
263 KB / 363 项的长线程在六次连接错误加一次 319 秒（被截到 30 秒）的提示之后正常回答。两组观察，
不是对你账号的承诺。

## 2026 年 12 月 10 日更新：更小的请求，更少的 404

重试修复不是终点。两天的中继日志显示：最容易撞上 `server_is_overloaded` 或静默 EOF 的请求，
往往也是最大的——27–55 MB 的请求体，主要是工具回显的图片和很长的工具输出。重试循环很有耐心，
但每次重试都把同一个巨型请求体重发一遍，恰好在上游最吃力的时候放大负载。

这个构建加了三个可选项：

- **`--image-budget BYTES`** 在请求离开本机前改写 `/responses` 请求体。早于当前用户回合的图片
  变成一段短文本标记；当前回合的图片重压成 JPEG，最长边 1280 px、质量 85。只处理简单的
  `data:image/png|jpeg|webp` URL。默认关闭（`0`）；实测配置用 `1048576`（1 MiB 图片字节）。
  没有图片的请求不做 JSON 往返，原样返回。
- **`/v1` 路径归一化**（仅 Codex 上游）。客户端在 `openai_base_url` 后追加 `/v1` 时，以前会拼出
  `/backend-api/codex/v1/responses` 并得到 404。现在只在上游以 `/backend-api/codex` 结尾时，
  剥掉开头的 `/v1` 和重复的 `/backend-api/codex`。
- **非对象 JSON 不再让分析器崩溃。** `[]`、`"x"`、`123` 是合法 JSON，但不是合法请求文档；现在
  原样透传，日志记为 `analyze-skipped(non-object-json)`，而不是直接断开连接。

实测（2026-12-10）：6 次 image-budget 事件，丢弃 186 张历史图片、压缩 8 张当前图片，图片字节
12,653,322 → 1,295,932；一次请求体 21,988,263 → 6,839,205 字节，第一次尝试就成功。
`/v1/models` 探针从 404 变成 401（路径已归一化，未带凭据），`[]` 发到 `/v1/responses` 从空连接
断开变成 401。

这些是体积与路由修复，不是容量。27 MB 的文本/工具输出仍然是 27 MB；中继不改写文本。丢弃历史
图片则是用上下文换传输：除非 Codex 重新附上，模型不会再看那些图片。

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
VERIFY scenario=codex-v1-path-normalized result=PASS calls=1 elapsed=...
VERIFY scenario=historical-image-replaced result=PASS calls=1 elapsed=...
VERIFY: PASS
```

五个场景各自证明了什么：

1. **隐藏的 overload 与静默 EOF 会被重试。** 上游被调用三次：一次带 319 秒提示的内嵌 overload
   （被截断），一次占位开头后静默关闭，一次正常流。客户端拿到正常流，耗时证明提示被截断，而不是
   真的睡过去。
2. **提交后的断流不会被重放。** 只调用一次；已产生的部分输出原样转发。中继不会背着客户端重连。
3. **普通 JSON 不被碰。** 一次调用，字节原样返回。
4. **`/v1` 客户端路径会被归一化。** `GET /v1/models` 到达 Codex 上游时是
   `/backend-api/codex/models`，不是 `/backend-api/codex/v1/models`。
5. **历史图片被替换，当前文本保留。** 旧用户消息里的大 data-URL 图片换成文本标记，本次请求文本
   仍在。

验证器把上限设成 0.2 秒，避免任何场景真的睡过提示；被测的机制和正常使用时把 319 秒截到 30 秒
是同一个。

不需要账号、不需要网络、不需要装 Codex。如果你的 checkout 没有打印 `VERIFY: PASS`（退出码 0），
就不要装。装好之后，`python tools/verify_fix.py --installed` 还会报告配置的 base URL 和监听是否
可达。安装器的就绪校验带签名 nonce，所以只是占着 8787 端口的进程不会被误认为中继。这防的是
端口冲突；同一用户下的恶意进程仍然读得到本地密钥。

<br>

## 数字，以及免费的那一半

上游的测量值得重复，因为它解释了故障的形状。同一台机器、同一个账号上的 71 次 `/responses`
调用，所需尝试次数不是渐变，是悬崖：

| 请求体 | n | 所需尝试（均值） | 最差 |
|---|---|---|---|
| < 100 KB | 20 | 1.95 | 5 |
| 100–200 KB | 24 | 1.96 | 9 |
| 200–500 KB | 23 | 1.74 | 4 |
| **> 500 KB** | **4** | **6.75** | **9** |

500 KB 以下，一次请求通常用不到两次尝试；过了这条线，均值跳到 6.75，最差 9 次。四个样本不是
定律，但这条悬崖和"小请求能过、大请求在同一分钟被拒"的直观吻合。

长线程每一轮都要重发整段历史。实测有一条线程压缩前约 724 KB，而一个新对话约 89 KB。`/compact`
恰好就是客户端重发大线程的时刻，所以故障经常落在这里。

所以修复的另一半是免费的，和这个仓库没有关系：

- **开一个新对话。** 在新线程里把任务做完，旧线程留着查阅。这是你手上效果最大的杠杆，而且不
  花钱。
- **去掉不用的 skills、plugins 和 memory。** 它们每一轮都在负载里，即使你这次对话根本不用。
- **留意大的工具回显。** 带参考图或粘贴大文件的回合一开始就很大；工具定义和回显还会继续加。
  中继能重试大请求，`--image-budget` 也能缩小图片部分，但改不了文本和工具输出。

如果上游确实在拒绝你这个账号的请求，这些做法都不会把概率降到零，只改变你撞上悬崖的频率。

<br>

## 安装

安装器是上游的，里面换成了这个构建的中继。Python 3.9+，只用标准库（Pillow 是压缩当前图片的可选
依赖），不需要管理员权限。在仓库根目录运行。

<details>
<summary><strong>Windows</strong></summary>

```powershell
git clone https://github.com/ezydong924/codex-at-capacity-fix.git
cd codex-at-capacity-fix
powershell -ExecutionPolicy Bypass -File scripts\install.ps1
```

参数：

| 参数 | 含义 |
| --- | --- |
| `-Port` | 本地端口，默认 8787；配置里的地址跟着它走。 |
| `-Proxy` | 上游 HTTP 代理，例如 `http://127.0.0.1:7897`；系统代理已覆盖 `chatgpt.com` 时不填。 |
| `-StateDir` | 启动器、identity key 与日志所在目录，默认 `%USERPROFILE%\.codex-overload-fix`。 |
| `-NoAutostart` | 只生成启动器，不注册登录自启动。 |
| `-NoConfig` | 不改 `config.toml`，只打印要粘贴的片段。 |
| `-MaxAttempts` | 每个请求的重试次数，默认 30；实测配置用 60。 |
| `-TotalBudget` | 每个请求的重试总秒数，默认 300；实测配置用 600。 |
| `-RetryAfterCap` | 上游 `Retry-After` 上限，默认 30 秒；实测配置用 15 秒。 |
| `-ImageBudget` | 图片输入的目标字节数，默认 0（关闭）；实测配置用 1048576。 |

实测配置（这台机器上实际运行的参数）：

```powershell
powershell -ExecutionPolicy Bypass -File scripts\install.ps1 `
  -Proxy http://127.0.0.1:7897 -MaxAttempts 60 -TotalBudget 600 `
  -RetryAfterCap 15 -ImageBudget 1048576
```

安装器会定位 Python；在创建任何状态之前预检 `config.toml`；注册隐藏的 `wscript` 启动器与
WMI 拉起的看门狗到 `HKCU\...\Run`；等待签名就绪校验；最后才改配置。看门狗走
`Win32_Process.Create`，因为 `Start-Process` 的子进程留在调用者的 Job Object 里，遇到
kill-on-close 宿主会一起死。卸载：`scripts\uninstall.ps1`。

</details>

<details>
<summary><strong>macOS</strong></summary>

```bash
git clone https://github.com/ezydong924/codex-at-capacity-fix.git
cd codex-at-capacity-fix
bash scripts/install-mac.sh
```

注册用户级 LaunchAgent（`~/Library/LaunchAgents/com.codex-overload-fix.relay.plist`），
`KeepAlive` 自动重启；不需要管理员权限，也没有看门狗脚本。选项：`--port`、`--proxy`、
`--python-path`、`--state-dir`、`--max-attempts`、`--total-budget`、`--retry-after-cap`、
`--image-budget`、`--no-autostart`、`--no-config`、`--dry-run`（只打印 plist，不改任何东西）。
实测配置：

```bash
bash scripts/install-mac.sh --proxy http://127.0.0.1:7897 \
  --max-attempts 60 --total-budget 600 --retry-after-cap 15 --image-budget 1048576
```

卸载：`scripts/uninstall-mac.sh`；加 `--purge` 同时删除日志。

</details>

<details>
<summary><strong>Linux</strong></summary>

```bash
git clone https://github.com/ezydong924/codex-at-capacity-fix.git
cd codex-at-capacity-fix
bash scripts/install-linux.sh
```

注册 systemd `--user` 服务（`~/.config/systemd/user/codex-overload-fix.service`），
`Restart=always`；不需要 root、不需要 sudo。选项与 macOS 一致，另加 `--linger`（或
`loginctl enable-linger $USER`），让通过 SSH 使用的机器在退出登录后仍然运行。同样的实测配置：

```bash
bash scripts/install-linux.sh --proxy http://127.0.0.1:7897 \
  --max-attempts 60 --total-budget 600 --retry-after-cap 15 --image-budget 1048576
```

没有 `logind` 的 WSL2/容器会写好 unit 并打印手动启动命令。卸载：`scripts/uninstall-linux.sh`。

</details>

**一次好的安装长这样：**

- 安装器打印 `127.0.0.1:8787` 上有通过验证的监听中继——是目标中继对签名挑战的应答，不只是端口
  开着。
- 配置旁存在安装前备份：`config.toml.overload-fix.<hex>.bak`。
- 配置里恰好有这两行根部条目：

```toml
model_provider = "openai"
openai_base_url = "http://127.0.0.1:8787"
```

然后**完全重启 Codex**。配置只在启动时读取，不重启等于没装。Windows 上中继本身能活过 Codex
重启，只有配置需要重启才会被读取。

**从旧版本升级：** 先运行卸载脚本，再安装。旧中继无法回答 identity 挑战，安装器会拒绝复用它的
端口。如果你自定义过 `-StateDir` / `--state-dir`，两条命令要用同一个值。

<br>

## 配置与卸载

安装器只改 `~/.codex/config.toml`（Windows `%USERPROFILE%\.codex\config.toml`；设置了
`CODEX_HOME` 则为 `$CODEX_HOME/config.toml`）里的上述两个根部条目。编辑器按字符区间定位、只替换
这两处，并在写入前重新解析结果，所以注释、顺序、换行和 BOM 都会保留。文件里有它无法安全接管的
东西——嵌套或重复的中继表、被手改过的块、读不了的文件——它一个字都不写并说明原因。安装→卸载
逐字节一致，包括安装前根本没有 `config.toml` 的情况。

卸载脚本会**先**从备份恢复配置，**再**停止中继；若文件已不再匹配写入内容，它不会停止任何东西——
一个死掉的端口配上一个活着的 Codex，比中继多跑一会儿更糟。除非你确定，不要清除日志或备份。
之后重启 Codex。

使用 `--no-config` / `-NoConfig` 时，安装器只打印片段，不改配置。Unix 的 `--no-autostart` 会写好
unit/plist 但不启动；手动启动中继后重跑安装器，或者自己写入那两行。

<br>

## 手动启动

任意支持 Python 3.9+ 的系统——不装脚本、不注册自启动：

```bash
python3 relay/relay.py --port 8787 --log relay.log \
  --max-attempts 60 --backoff-base 1 --backoff-max 8 \
  --total-budget 600 --retry-after-cap 15 --image-budget 1048576
```

然后写入同样的两行配置并重启 Codex。中继自己的参数与默认值：

| 参数 | 默认值 | 含义 |
| --- | --- | --- |
| `--port` | 8787 | 本地监听端口。 |
| `--upstream` | `chatgpt.com/backend-api/codex` | 上游主机、路径前缀，或 `http://host:port`（本地纯 HTTP 上游）。 |
| `--proxy` | 无 | 上游连接的 HTTP 代理；不修改系统级代理。 |
| `--max-attempts` | 30 | 尝试次数硬上限，回合不会无限重试；实测配置用 60。 |
| `--total-budget` | 300 秒 | 所有尝试的总时间；实测配置用 600 秒。 |
| `--backoff-base` / `--backoff-max` | 1 秒 / 8 秒 | 指数退避的上下界。 |
| `--retry-after-cap` | 30 秒 | 内嵌或 HTTP `Retry-After` 提示的上限；实测配置用 15 秒。 |
| `--commit-deadline` | 120 秒 | 决定是否重试时，流头最多被扣留多久。 |
| `--prelude-limit` | 1 MiB | 提交前最多缓冲多少流头；超过则保守提交。 |
| `--image-budget` | 0（关闭） | `/responses` 的图片字节预算；历史图片变文本标记，当前图片转 JPEG。实测配置用 1048576。 |
| `--image-max-edge` | 1280 | 重压当前图片时的最长边。 |
| `--image-quality` | 85 | 当前图片的 JPEG 质量。 |
| `--image-min-bytes` | 65536 | 小于此字节数的原图保持不动。 |
| `--timeout` | 600 秒 | socket / 响应超时。 |
| `--stream-idle-timeout` | 等于 `--timeout` | 关闭停滞的 SSE 流，不重放 POST。 |
| `--log` | 无 | 日志文件。记录事件类型与体积统计，不记录负载；旧版本日志可能含片段。 |
| `--identity-file` | 无 | 安装器签名就绪校验用的密钥。 |

<br>

## 可选的本地可视化面板

```bash
python dashboard/server.py                  # http://127.0.0.1:8899/
python dashboard/server.py --log "/path/to/relay.log" --minutes 120
```

只读当前日志，显示请求数、重试、已开始流、重试耗尽、取消与 HTTP 错误。不捕获回答或凭据，不
暴露原始日志，仅绑定回环并做 Host/Origin 校验，不允许跨域。"已开始流"只表示转发开始，不代表
回答完成。默认窗口 60 分钟；不包含轮转日志。Ctrl+C 停止；不随登录启动。

<br>

## 通过 Skill 调用

Skill 位于 `skills/codex-overload-fix/`。请保留完整仓库目录：Skill 会向上两级解析项目，后台
启动器引用绝对路径。

1. 用你的代理的本地 Skill 机制安装该目录。支持项目级 `.agents/skills` 的客户端可放到
   `.agents/skills/codex-overload-fix/`。
2. 提问："用 codex-overload-fix skill 诊断我反复出现的 Codex 容量错误。安装 relay 前先解释
   会改什么。"
3. 授权安装并验证："用 codex-overload-fix skill 在这台机器上安装并验证本地 relay。"
4. 完全重启 Codex。撤销："用 codex-overload-fix skill 移除 relay 并恢复我的配置。"

仅安装 Skill 不会启动服务、不会改配置。确定性流程与成功标准在 [AGENTS.md](AGENTS.md)；中文镜像
在 [docs/fix-runbook.zh-CN.md](docs/fix-runbook.zh-CN.md)；可安装的 Skill 见
[SKILL.md](skills/codex-overload-fix/SKILL.md)。

<br>

## 如果还是失败

| 现象 | 含义 | 处理 |
| --- | --- | --- |
| 安装器：identity 校验失败 / 端口占用 | 端口冲突，或中继启动慢 | 报告 8787 被占用；改用 `-Port`/`--port`，不要杀未知进程。 |
| 安装器：配置编辑被拒绝 | TOML 形态无法安全拼接 | 报告原文和打印的片段；不要手改。 |
| `--installed`：listener unreachable | 中继没在跑 | 重跑安装器；Unix 查 `launchctl print gui/$UID/com.codex-overload-fix.relay` 或 `systemctl --user status codex-overload-fix`。 |
| 完全重启后仍然循环 | 配置没加载，或上游仍在拒绝 | 确认 Codex 实际读取的配置含 `openai_base_url`；看日志里的 retry 行——偶尔一行正常，循环不正常。 |
| resume 报 provider mismatch | 推理前的客户端错误 | 加再多重试也没用。不要改会话文件或数据库里的 provider；旧 `openai-retry` 身份下创建的聊天仍然需要那个身份。 |
| 偶发一次错误后正常回答 | 中继干了它该干的事 | 无需处理。 |
| 客户端不认中继 | 没读 `openai_base_url`，或无法 WebSocket→HTTP/SSE 回落 | 如实报告限制；不要说已连接。 |
| 流停滞、没有新字节 | 上游不再发送 | `--stream-idle-timeout` 会关闭它且不重放 POST；是否开新回合由客户端决定。 |

<br>

## 这安全吗

- **它不碰你的凭据。** 请求带着 Codex 已经发过的头转发，包括 OAuth token。中继不存储、不记录、
  也不把它们发往别处。
- **只有你显式开启时它才改写请求体。** `--image-budget 0`（默认）时逐字节透传，包括 zstd 压缩
  体；预算为正时只改写 `/responses` 里的图片部分，认证头和其他 JSON 字段保持不变。日志只记
  事件类型与体积统计，不记事件负载；旧版本日志可能含片段，路径日志行包含查询字符串。
- **它不绕过限制。** 它重试的是一个服务器已经拒绝服务的请求，走的是官方内置 provider 的端点
  覆盖；不共享凭据、不使用账号池、中间没有第三方服务器。唯一的监听在回环上。
- **只在提交输出前重试。** 第一个真实 token 之后，后续事件与错误原样转发，由客户端决定恢复。
- **只改一个文件里的两处。** 配置拼接器来自上游；备份与逐字节卸载由
  `tests/test_configure_codex.py` 验证。
- **账号风险不为零。** 任何改变请求时序的客户端都超出默认行为。实测配置（60 次、600 秒、
  15 秒上限）比保守默认值（30/300/30）更耐心、会发更多重试。保守起见，保持默认，或把
  `--max-attempts` 降到 10 并拉长退避。
- **图片改写有上下文代价。** 历史图片是删除，不是摘要。模型若需要重看旧截图，请在当前回合重新
  附上。压缩需要 Pillow；没有 Pillow 时历史图片仍会丢弃，但当前图片不会重压。

<br>

## 它不解决什么

- **配额、登录、网络故障。** 是不同的错误，原样透传。
- **模型降智。** 如果模型本身变笨了，这里没有任何东西能改变它。中继把**完全用不了**变成
  **能用**，不会让模型变聪明。这个说法比"修好了"小，但它是诚实的。
- **服务端容量或账号级分配。** 这是本地软件重试一个服务器已经拒绝的请求；它造不出算力。
- **输出开始之后的任何事。** 提交后的失败属于客户端；中继不会重放已提交输出。
- **不认 `openai_base_url` 的客户端**，或无法从 WebSocket 回落到 HTTP/SSE 的客户端。那中继就
  不在链路上，我会直说，而不是假装连上了。
- **云执行器。** `codex exec-server --remote ...` 直连云端，不经过 `127.0.0.1:8787`；这条链路
  中继帮不上。
- **很大的文本与工具输出。** `--image-budget` 只动图片。27 MB 的 `custom_tool_call_output`
  仍是 27 MB，而且每次重试都会重发。上面的免费杠杆仍然需要。
- **所有图片格式与元数据。** 只处理简单的 `data:image/png|jpeg|webp` URL；GIF/SVG 和
  `http(s)` 图片 URL 不动；EXIF 方向、ICC 色彩、透明通道不保留；动画 WebP 可能被压平。历史
  图片被替换后，模型会丢失那部分视觉上下文。
- **所有路径形态。** 归一化只覆盖开头的 `/v1` 和重复的 `/backend-api/codex`，且仅限 Codex
  上游；不改写 Chat Completions 路径、结尾斜杠或 absolute-form 请求目标。

<br>

## 致谢

- **[NewBeeM4n/codex-overload-fix](https://github.com/NewBeeM4n/codex-overload-fix)** —— 中继
  核心、安装器、配置拼接、无控制台窗口启动器、WMI 看门狗、测量记录，以及这份 README 模仿的
  大部分文档语言。没有它，这个构建不存在。谢谢作者。
- 在上游提交复现和 fork 的人——Job Object 看门狗 bug、SSE 分帧边界、事件覆盖、大工具回显行为，
  这些代码能在这里是因为他们。
- OpenAI，提供了官方的 `openai_base_url` 覆盖，让本地中继这件事成立。

这个构建里的错误是我的，不是他们的。

<br>

## 开发

```
python -m unittest discover -s tests
python tools/verify_fix.py
```

测试只用标准库。部分机器上，Python 路径含非 ASCII 字符时会因 PowerShell 代码页导致一个 Windows
安装器测试失败；上游基线同样可复现，与中继无关。开发约定（TOML 拼接、卸载顺序、Windows 启动器
规则、发布包构建）见 [docs/contributing.md](docs/contributing.md)。`docs/` 中的
[findings](docs/findings.zh-CN.md)、
[silent-overload-streams](docs/silent-overload-streams.zh-CN.md)、
[large-thread-recovery](docs/large-thread-recovery.zh-CN.md)、
[large-tool-echoes](docs/large-tool-echoes.md) 是转自上游、仅作背景的材料。

<br>

## 许可证

MIT。原始版权声明保留在 [LICENSE](LICENSE)。与 OpenAI 无关。更新日志：
[CHANGELOG.md](CHANGELOG.md)。