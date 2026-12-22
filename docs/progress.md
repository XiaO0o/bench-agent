# 四层智能测试系统开发日志

## D01 · 2026-12-21 · 基线已核对，手动对照进行中

日程依据为 `Bench-21-Day-Plan.md` 的 D01，分工依据为 `Bench-Agent-Start.txt`。两个文件均已完整读取。今天 Bench Agent 预算 2 小时，原 SensorBench 聊天预算 6 小时，硬件侧对应原 Day 9。预算不代表实际耗时。

### Bench Agent 基线

- 在现有 `bench-agent` 目录核对了 `README.md`、`agent.py`、`lab.py`、`cases.json`、`test_lab.py` 和 `.gitignore`。运行 `git --no-optional-locks rev-parse --show-toplevel` 未找到 Git 根目录。保留原目录与代码，未初始化仓库。
- 使用 Python 3.14.5，在该目录执行 `python3 -B -m unittest -v test_lab`。4 项通过，0 失败，0 错误，退出码 0。覆盖案例对照、提前结束、双工具调用、非法或重复动作。测试使用预设动作或直接检查案例，没有验证 `choose()` 自动选工具的行为。
- 分别运行 `python3 -B agent.py A` 和 `python3 -B agent.py B`，各提供一次 `sequence` 输入后结束输入，未进入参考答案环节。两个合成案例的摘要相同，各有 7 条到达记录。C、D 为 Day 7 真机数据的教学快照。A–D 均属开发案例，与固件版本 A/B 的编号分开。

### SensorBench 只读核对

- 读取硬件仓库 `AGENTS.md`、`docs/progress.md`、`docs/experiment-plan.md`、`private/day8-handoff.md` 和以下摘要。用 `git --no-optional-locks status --short --branch --untracked-files=all`、`git --no-optional-locks log -1 --oneline` 复核。分支 `feat/uart-control`，HEAD 为 `af63792`，暂存 0，未暂存修改 9，未跟踪 7。Day 8 合并状态以交接记录和实际提交为准。
- `results/day7/first-attempt.json` 记录 0 字节、0 帧，`results/day7/summary.json` 记录 828 帧。仅核对摘要，未导入或重放。
- `results/day8/normal/summary.json` 记录 828 帧，`results/day8/stress/summary.json` 记录 416 帧，后者窗口内的 `missing_seq` 为 412。交接中开机累计的 1,161 次队列丢弃属于另一统计范围。
- 本次未操作硬件，未修改硬件仓库。原 Day 9 控制、排空与重连的实板验收尚待原聊天核实。正式 12 轮尚未见验收记录。

### 续接点

等待学习者按到达顺序比较 A、B，解释摘要能支持的结论和限制。之后由学习者亲手修改 `choose()`，再复核首次查询、重复查询保护及 C、D 手动入口。规则测试、数据字段草案和收尾交接均待完成。尚未接入或评测模型。

## 2026-12-21 · D01 晚间更新 · 向 Claude 移交后三层

用户已确认第一层 STM32 SensorBench 完成。后续只开发 Data Platform、Bench Agent 和 Evaluation Platform。此前的硬件分支状态、待采集事项和跨聊天工时安排仅作历史保留。交接入口见 [CLAUDE.md](../CLAUDE.md)，本机启动消息见 [Claude-Start.txt](../Claude-Start.txt)。

### 新核对的证据

- 在软件项目根目录用 Python 3.14.5 复跑 `python3 -B -m unittest -v test_lab`，4/4 通过。仍无 Git 根目录。未修改原有 Python 代码、测试、案例或 README。
- 硬件仓库只读核对 `git --no-optional-locks status -sb`、`git --no-optional-locks log -6 --oneline --decorate` 和 `git --no-optional-locks rev-parse HEAD`。本地 main 与 origin/main 的跟踪引用均为 `93958ff`，工作区干净。Day 9、10、11 分别已合并 PR #14、#16、#18。Day 11 的旧待提交说明已由 Git 记录与硬件侧 `private/day11-handoff.md` 更新。
- 使用 Python 标准库 `hashlib` 按硬件侧 `results/day9/a`、`results/day9/b`、`results/day10`、`results/day11` 的 `SHA256SUMS` 只读复算，分别为 6/6、6/6、60/60、15/15 匹配。用 `csv`、`gzip` 和 `json` 比对每轮元数据、摘要、压缩样本和统计表。Day 10 共 12 轮、39,686 个测量帧。Day 11 共 3 段、182,355 个测量帧。各轮样本启动标识、时间窗与行数检查通过。未重新采集或回放。
- 本次仅为交接和核查。硬件证据不计作软件开发或评测成果。三层软件尚未完成，数据平台和评测平台未实现，Bench Agent 仍是手动教学版本。

### 下一次从这里继续

尚未记录学习者对 A/B 对照题的回答或首条规则实现。先检查最新文件，再从 D01 未完成处接续，完成规则回归和英文数据字段草案。随后从 Day 7 两份摘要进入第二层数据导入。暂无模型调用、批量评分或留出结果。本次未推进开发日。

## 2026-12-21 · D01 续 · Claude 接手

仍在 D01。学习者已答对 A/B 对照题，并亲手写完 `choose()` 的首条规则。英文字段草案已写好，英文设计题已完成，本地 Git 仓库已建立。第一次提交后 D01 结束。本次未跨开发日。

### 学习者完成的部分

- 要过一次提示后独立作答，引用了到达位置。
- A：第 3 个到达的 45 造成跳号，第 5 个到达的 44 是迟到。`missing_seq = 1` 证明发生过跳号，不证明丢帧。
- B：第 5 个到达的又是 43，窗口内没有出现 44。只能确认窗口内未见，不能证明永久丢失，也不能归因硬件。
- 亲手写了 `choose()` 的首条规则：有跳号且本次还没查过序号时返回 `sequence`，其余情况交给人选择。一次通过，未经代写。
- 判断了空采集 `sync-a` 的两个字段。`boot_id` 写 `null`，因为没有收到帧，填 0 会误表示已知标识为 0。`raw_sha256` 写 `null`，因为归档里没有原始文件和哈希，现算空文件的哈希等于凭空制造证据。
- 用英文回答了 D01 设计题，说明空采集的 `boot_id` 为什么写 `null`，以及读取时必须先检查。技术上正确。固件取 32 位硬件随机数且不排除 0，印证了 0 可能是合法标识。补充的例子：两条启动未知的记录不能当成同一次启动。
- 点评 A/B 时补充两点。A 的 42 到 47 全部到齐，可以进一步确认这段没有缺帧。B 要追查原因，还缺发送端的发送和丢弃计数，以及采集窗口的边界。

### 命令与结果

环境为 macOS、Anaconda 自带的 Python 3.14.6。开始时项目目录没有 Git 仓库，收尾时由学习者运行 `git init -b main` 建立，没有远程仓库。

- 修改前运行 `python3 -B -m unittest -v test_lab`，4/4 通过。
- 各运行一次 `python3 -B agent.py A` 和 `python3 -B agent.py B`，查询 `sequence` 后结束输入，手动入口正常。
- SB 的 `main` 与 `origin/main` 同为 `93958ff`。核对前后工作区均干净，未写入文件。
- 规则写完后，学习者在内置终端运行 `python3 -B -m unittest -v test_choose`，5/5 通过。
- 复核时运行 `python3 -B -m unittest test_lab test_choose`，11/11 通过。不给键盘输入分别启动 A–D：A、B 先自动展示到达顺序再询问，C、D 直接询问。

### 新核对的数据事实

用临时脚本只读 SB 得到。脚本未留在项目内，D03 和 D06 会用正式代码重做这些核对。

- 用 SB 的 `host/decoder.py` 和 `host/timing.py` 重放 Day 7、Day 8 正常组和压力组的 `raw.bin`。计数与三份摘要一致。6 个不在档的 CSV 重建后与各自 `SHA256SUMS` 一致。
- 23 份真机采集来自 9 次启动，其中 `sync-a` 的启动标识未知。Day 10 的 12 轮来自 2 次启动，Day 11 的 3 段来自同一次启动。
- Day 9 的 4 段连接、Day 10 的 12 轮、Day 11 的 3 段，在已核对窗口内没有跳号、重复或迟到。
- 按解码器规则计算 A、B 的序列，得到的 `missing_seq`、帧数和字节数与各自摘要一致。两段第 5 个到达的事件标签都是 `late`，只看标签分不出 A 和 B。
- Day 6 和 Day 8 压力组的 `errors.csv` 哈希相同，内容都只有表头。
- Day 7/8 的 4 份摘要文件不在各自的 `SHA256SUMS` 里。Day 9–11 的摘要都在。

### 改动

- `agent.py`：`investigate()` 改为向策略传递证据的完整副本，决策上限成为可选参数 `max_decisions`，默认 3。`choose()` 的规则由学习者写。
- `test_lab.py`：增加证据不被改写、决策上限 2 项。修复前两项都不通过，修复后 6/6 通过。
- `test_choose.py`：新增 5 项首条规则的验收。规则写入前 3 项不通过，写入后全部通过。在临时副本中试了 1 种正确写法和 6 种错误写法，正确的全部通过，错误的都被拦下。
- `docs/data-contract.md`：新增英文字段草案，覆盖运行、计数和文件三类记录。其中的数字和示例已用临时脚本从归档复算，全部一致。
- `.gitignore` 增加 `.DS_Store`、`CLAUDE.md` 和 `Claude-Start.txt`。后两个文件含本机文件夹路径，默认不进仓库。
- `CLAUDE.md` 增加第 7 节设计修订，`README.md` 更新测试说明。修订里原写文件状态分三种，核对真实文件后放不下上述 4 份摘要，已更正为四种。

### 未完成与未测

- 数据平台：只有字段草案，没有导入器、SQLite 和数据清单。
- Bench Agent：只有首条查询规则，结论仍由人写。没有结构化输出，模型未接入、未测。
- 评测平台：没有答案表、数据划分和评分器。
- 没有远程仓库。是否公开、何时公开由学习者决定。

### 下一步

1. 学习者在终端完成第一次提交，D01 结束。
2. 学习者对字段草案有异议时再改，D02 写导入器时一并检验。
3. 学习者确认继续后进入 D02，从 Day 7 两份摘要的导入器开始。

## D02 · 2026-12-21 · 已完成

D01 于提交 `66b628f` 结束，学习者确认继续后进入 D02。目标是导入 Day 7 两份摘要，分清空采集、有帧采集和缺文件。

### 学习者完成的部分

- 亲手写了 `capture_state()`：任一计数未知时先返回 `unknown`，再依次判断 0 字节、0 帧和有帧。用 `is None` 区分未知和 0。一次通过，未经代写。
- 用英文回答了 D02 设计题：空采集是测到的结果，摘要缺失则没有证据可评。技术上正确。点评时补充了报告写法：缺失的测试应写成“未评估”，不算通过也不算失败。

### 命令与结果

- 学习者在内置终端运行 `python3 -B -m unittest -v test_importer`，11/11 通过。
- `python3 -B importer.py` 读取示例，`sync-a` 为 `empty`，`sync-a-v2` 为 `framed`，两者的 `complete` 都是 True。
- 加 `--root` 改读完整 SB 目录，输出与示例逐字节相同。SB 工作区保持干净。
- 指向没有摘要的目录时，两条都报告 `missing`，不含任何计数，退出码为 1。

### 改动

- `importer.py`：读取摘要、检查类型和计数自洽、报告缺失或无法使用的文件。
- `samples/`：Day 7 两份摘要的逐字节副本，路径与 SB 相同，不含原始串口字节。没有 SB 目录也能运行。`.gitattributes` 防止换行转换改变哈希。
- `test_importer.py`：11 项测试，覆盖四种状态、缺失的计数、缺文件，以及类型错误或自相矛盾的摘要。
- 在临时副本中试了 1 种正确写法和 11 种错误写法，正确的通过，错误的都被拦下。第一次试时有一种没被拦下（布尔值当成计数），已改测试补上。
- `docs/data-contract.md` 和 `README.md` 补充导入器的用法和现状。

### 未完成与未测

- 原始文件只列出路径，还没有核对大小和哈希。这是 D03 的内容。
- 结果只打印，没有写入 SQLite。这是 D04 的内容。
- `boot_id` 仍为未知，因为它写在帧里，导入摘要时不读取帧。

### 下一步

1. 学习者提交 D02。
2. 学习者确认继续后进入 D03：导入 Day 8 两份摘要，登记文件的大小、哈希和状态，并定下来源组的开发或留出归属。
