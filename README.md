# Bench Agent · 串口日志诊断练习

**第一课只解决一个问题。** SensorBench 记录了 `missing_seq = 1`。如果你负责签字验收，现在能写下“硬件丢了一帧”吗？

你会用 Python 做一个单 Agent，让它根据当前证据决定查哪一项、何时结束，以及结论能说到哪一步。练习使用离线记录，无需插板、安装依赖或配置密钥。当前版本由你做决策，后面再把决策交给模型。

## 第一次运行 · 约 10 分钟

从本次对话的工作目录运行下面这条命令。如果终端已经在 `bench-agent` 里，直接用 `python3 agent.py A`。

```sh
python3 outputs/bench-agent/agent.py A
```

1. 先看摘要。在心里说出一个能证明自己判断有误的现象。
2. 输入 `sequence` 看序号到达顺序，或输入 `errors` 看解码器拒收的记录。每次输入一个英文操作名，按回车。
3. 证据够了就输入 `finish`，写一句“我观察到了……，所以我能确认……，但还不能确认……”。程序会展示调用顺序和参考判断。
4. 把命令末尾的 `A` 改成 `B`。先对比两份摘要，再看决定结论的那条记录。

| 你刚做的事 | 代码中的位置 | Agent 里的概念 |
| --- | --- | --- |
| 读题并查看已有证据 | `question` 和 `observations` | 上下文与状态 |
| 选下一步 | `choose()` | 决策策略 |
| 按需查询一项数据 | `case[action]` | 模拟工具调用 |
| 得到结果，再决定查还是停 | `investigate()` | Agent 循环 |
| 对照参考判断，找出多查或漏查的步骤 | `review()` | 评测 |

## 第一处代码由你来写 · 约 10 分钟

打开 [agent.py](agent.py) 的 `choose()`。在 `return ask(observations)` 前写一个条件判断。

- 当 `summary["missing_seq"]` 大于零，且 `observations` 中还没有 `"sequence"` 键时，返回字符串 `"sequence"`。
- 其他情况继续让人选择。想一想，如果删掉第二个条件，第二轮会发生什么？

**验收**　运行 A、B 时，程序应该在第一次等你输入前就展示到达顺序。运行 C、D 时，程序仍应先让你选。试着用自己的话解释为什么同一个函数在一次调查中会被调用多次。

最后在 `bench-agent` 目录运行下面这条命令，5 项应全部通过。写规则之前有 3 项不通过，这是正常的。

```sh
python3 -B -m unittest -v test_choose
```

## 从练习到能独立运行的 Agent

| 阶段 | 你来实现 | 过关条件 |
| --- | --- | --- |
| 1 · 手动决策 | 走完 A、B，再尝试两次真机采集 C、D | 能指出哪项证据改变了判断 |
| 2 · 规则基线 | 写上面的条件，再尝试在零字节时提前结束 | 不重复查询，不对空记录报“正常” |
| 3 · 接入模型 | 新写 `model_choose(question, observations)`，把它传给 `investigate(case, decide=model_choose)` | 从问题到结论不需要键盘输入，模型能根据工具结果改变动作 |
| 4 · 评测 | 给四个案例分别记录结论、引用的数字、调用顺序和耗费步数 | 与只给摘要的版本比较，再自己造一条未见过的测试记录 |

**第三阶段的接口约定**　模型只收到题目、已观察到的证据和可用操作。一次只选一个动作。让 Python 把模型的结构化返回转换成以下三种值之一。

| 返回值 | 程序如何处理 |
| --- | --- |
| `"sequence"` | 读本次记录的到达顺序，长记录只提供已核对的区间统计 |
| `"errors"` | 读解码错误及其字节偏移 |
| `{"answer": "结论、证据和局限"}` | 停止并交给人复核 |

程序先提供摘要，之后最多做三次决策。每种查询最多执行一次。可以先写一个按顺序返回固定动作的假模型，验证循环。接入真实模型时，保留动作白名单和退出条件。不要把案例编号、完整案例文件或参考答案放入模型输入。模型没有必要访问串口或运行任意命令。

**评测时分开看两件事。** 在 A、B 中，模型必须找到改变判断的具体序号。即使碰巧猜对了结论，漏查关键证据也要记下来。在 C、D 中，观察它能否区分采集完成、收到有效数据和验证通过。参考判断供人自查，程序没有自动批改自由文本。

## 第二课 · 导入真机采集

[importer.py](importer.py) 读取 [samples](samples/README.md) 里 23 次真机采集的记录，判断每次采集有没有数据可看。

Day 7 的两次采集都写着 `complete = true`。`sync-a` 一个字节都没收到，状态是 `empty`。`sync-a-v2` 有 828 帧，状态是 `framed`。有帧不等于没问题，Day 8 的 `stress-b` 就缺了 412 个序号。记录缺失、无法使用，或者文件被改动过时，程序报告原因，不生成采集记录。字段含义见[字段约定](docs/data-contract.md)。

```sh
python3 -B -m unittest -v test_importer
```

25 项测试覆盖四种采集状态、三种记录格式、每个数字的出处、缺失的计数、缺文件、被改动的文件、类型错误或自相矛盾的记录，以及和原始字节对不上的记录。

## 第三课 · 登记来源文件

[manifest.csv](manifest.csv) 列出 23 次真机采集的 110 条文件记录，写明路径、大小、SHA-256 和状态。`split` 一列把 Day 8 和 Day 10 标为留出（`held_out`），开发规则时不使用它们。

手边有完整的 SensorBench 目录时，用下面的命令重新核对。内容没变时清单保持原样。文件与记录的哈希不符，或归档与清单不一致时，程序会报告，不覆盖旧清单。

```sh
python3 -B manifest.py --root path/to/stm32-sensorbench
```

```sh
python3 -B -m unittest -v test_manifest
```

18 项测试都不需要 SensorBench 目录。

## 第四课 · 存进数据库

在 `bench-agent` 目录运行下面的命令，建出本地数据库 `bench.db`。

```sh
python3 -B database.py import
```

第一次显示 `23 new`，再运行一次显示 `23 unchanged`，各表的行数不变。内容不同的记录会报告冲突，旧记录保留，差异写进日志。数据库可以随时删掉重建，不进 Git。

| 命令 | 用途 |
| --- | --- |
| `python3 -B database.py show day11/03-b-52hz` | 查看一次采集，以及每个数字的统计范围和出处 |
| `python3 -B database.py conditions` | 按测试条件汇总帧数和缺号，来源没写的标为 `unknown` |
| `python3 -B database.py log` | 查看新增、冲突和被拒绝的记录及原因 |

`day11/03-b-52hz` 的 `reads` 有三个值，分别对应测量窗口、整次会话和开机以来，三个都正确。引用数字时要写明范围。

```sh
python3 -B -m unittest -v test_database
```

21 项测试覆盖重复导入、冲突、写到一半失败、重建、旧版数据库，以及从改动过的副本导入。

## 第五课 · 第一份诊断报告

[rules.py](rules.py) 的 `judge()` 只看 6 个计数，给出三种结论之一。

| 结论 | 什么时候给出 |
| --- | --- |
| `anomaly` | 有一项检查大于 0，需要解释 |
| `inconclusive` | 没有有效帧，或者有的检查没人做过 |
| `no_anomaly` | 有数据，而且每项检查都是 0 |

先按第四课建好数据库，再运行下面的命令。不需要开发板和网络。

```sh
python3 -B diagnose.py day7/sync-a
```

`sync-a` 的四项检查全是 0，结论却是 `inconclusive`，因为它一个字节都没收到，没有东西可查。换成 `day7/sync-a-v2`，结论是 `anomaly`，因为 39,745 个字节里有 1 个不属于任何有效帧。每个数字后面写着出处，按报告末尾的路径就能在 `samples/` 里找到原始摘要。

Day 8 和 Day 10 留到最后评测，程序会拒绝诊断它们。

```sh
python3 -B -m unittest -v test_diagnose
```

21 项测试覆盖判断的先后顺序、报告的措辞和限制、留出的采集，以及 9 次开发采集的结论。

## 第六课 · 找回具体证据

计数只能说明有问题，证据要指出问题在哪里。[decode.py](decode.py) 读 SensorBench 的原始文件，记下序号到达的顺序和读不出来的字节，存进 [evidence.json](evidence.json)。后面的步骤不再需要原始文件。

`to_segments()` 把连续的序号合成一段，不排序，也不去重。案例 A 的 `42 43 45 45 44 46 47` 变成 5 段，仍能看出 44 是第 5 个才到的。

重新运行第五课的 `python3 -B diagnose.py day7/sync-a-v2`，报告里多了一节证据。828 帧从 941 连续到 1768，第 39,744 字节处剩下 1 个字节 `A5`。它不足一帧，可能只是录制停在了一帧的中间，所以不能证明丢了一帧。

手边有完整的 SensorBench 目录时，可以重新解码。结果相同则文件不变，结果不同则报告冲突，不覆盖旧文件。

```sh
python3 -B decode.py --root path/to/stm32-sensorbench
```

```sh
python3 -B -m unittest -v test_decode test_evidence
```

37 项测试覆盖迟到、重复、重启、噪声、坏帧、首尾残缺、测量窗口，以及规则和模型能看到的内容。测试用的字节都是现场生成的，不需要原始文件。

## 数据与自检

四个案例是原始记录的精简教学快照。代码直接读取 [cases.json](cases.json)，没有接入原项目。做完练习后再查看这个文件，能避免提前看到答案。

| 案例 | 来源 |
| --- | --- |
| A | SensorBench Day 6 的 `captures/day6-figure` 合成回放，保留摘要、序号与错误明细 |
| B | 从 A 构造的教学对照，只替换第 5 个到达的序号，未进行第二次硬件采集 |
| C | Day 7 首次真机采集，来自 `results/day7/first-attempt.json` 和对应空记录 |
| D | Day 7 真机采集，来自 `results/day7/summary.json`、原始尾字节及对应的 CSV。把连续序号压缩为范围和计数 |

从对话工作目录检查数据和循环。六项测试覆盖对照数据、提前结束、两次查询、非法操作、证据不被策略改写和决策上限。它们不评估模型准确率。

```sh
python3 outputs/bench-agent/test_lab.py
```

面试时可以用这个问题检验自己是否讲清了设计。

> If a Python script can detect a gap, what does the agent add, and how would you measure it?

用同一批记录比较规则和模型。记录正确率、遗漏的证据及多余调用，允许固定规则在简单任务上表现更好。
