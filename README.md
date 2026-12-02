# MoonPar2

用 MoonBit 创建、校验和修复 PAR2 恢复卷。支持中文目录和大文件流式处理，保护文档、照片和归档；文件误删或局部损坏后，将原始内容重建到新目录。恢复卷自身有局部损坏时，工具会报告并跳过坏包，继续使用其余有效数据。

## 先运行一次完整演示

从源码运行需要 [MoonBit 1.0 RC1 或更新版本](https://www.moonbitlang.com/download/)、Node.js 24 和 Python 3。在仓库根目录执行：

```sh
git clone https://github.com/xmyd0915/moonpar2.git
cd moonpar2
moon build cmd/main --target js
python examples/repair_demo.py
```

演示创建一个多级目录备份，然后删除文本和空文件、改坏照片数据，并损坏恢复卷中的一个包。工具修复三份文件，脚本逐一验证 SHA-256。输入、预期输出和自己的目录用法见[演示指南](docs/WALKTHROUGH.md)。

## 日常使用

安装 Node.js 24，从 [GitHub Releases](https://github.com/xmyd0915/moonpar2/releases) 下载对应版本的 `.cjs` 并保存为 `moonpar2.cjs`。从源码构建后运行 `python tools/package_cli.py moonpar2.cjs` 可得到包含许可声明的同款命令行。在数据根目录执行：

```sh
node /path/to/moonpar2.cjs create --recovery-blocks 8 backup.par2 documents photos
node /path/to/moonpar2.cjs inspect backup.par2
node /path/to/moonpar2.cjs verify backup.par2
node /path/to/moonpar2.cjs plan backup.par2
node /path/to/moonpar2.cjs repair restored backup.par2
```

- `create` 接受文件或目录，递归收集普通文件。默认生成 4 个恢复块，可选 1–32 个；`--slice-size` 指定块宽，省略则自动选择。`--volume-blocks N` 每 N 个恢复块写一个分卷，另生成索引；省略则保持单卷输出。目标文件必须不存在。
- `inspect` 列出创建工具、文件角色、可用恢复块和坏包诊断，无需读取源文件。
- `verify` 检查源文件。退出码 0 为全部正常，1 为文件缺失或损坏，2 为参数、格式或文件操作错误。坏包告警与源文件状态分别报告。
- `plan` 读取源数据，列出当前缺块数和可用恢复方程的秩。`healthy` 表示受保护文件完好，`repairable` 表示现有方程足够，两者退出码均为 0。`insufficient` 表示还需更多独立恢复数据，退出码为 1。仅校验成员的问题单列。此命令只读，适合在写出恢复目录前检查手头的分卷。
- `repair` 分块读取和写入暂存目录，整文件校验通过后交付到新的输出目录，自动建立子目录，保留原件。恢复块不足时返回 2，不创建输出目录；交付时写盘中断后请使用另一个新目录重试。
- 文件改名或搬走后，可给 `plan` 和 `repair` 加上 `--search 文件或目录`，也可重复指定。目录会递归搜索，相对路径从数据根目录解析。每个找到的完整副本会显示为 `matched 原路径 <- 副本路径`，这些文件无需消耗恢复块。
- 文件内容发生插入或删除时，给 `plan` 和 `repair` 加上 `--resync`。它在受损文件内寻找偏移已改变的完整数据块。与 `--search` 合用时，还会从给定的其他文件中寻找缺块，几份不完整的副本可以共同恢复原件。
- `--base-dir ROOT` 显式指定数据根目录。读取默认以第一个卷所在目录为根；从索引或任意恢复分卷自动发现同目录的同名分卷组。`--no-discovery` 仅使用显式列出的卷，适合精确选择剩余恢复数据。
- `create --check-only FILE` 将文件记入仅校验列表；修复输出只包含参与恢复的文件。已通过 MultiPar 校验和修复验证；par2cmdline 1.4.0 对这一标准功能有[已定位的实现缺陷](docs/CONFORMANCE.md)。

例如，一张照片被移到 `../相册`，另一份文档坏了一个块。先查看剩余恢复块是否足够，再按卷中记录的名称写入新目录：

```sh
node /path/to/moonpar2.cjs plan --search ../相册 backup.par2
node /path/to/moonpar2.cjs repair --search ../相册 restored backup.par2
node /path/to/moonpar2.cjs verify --base-dir restored backup.par2
```

如果原路径上的文件仍在，但普通 `plan` 报告缺块过多，可以先评估错位扫描能找回多少数据，再用同一选项修复：

```sh
node /path/to/moonpar2.cjs plan --resync backup.par2
node /path/to/moonpar2.cjs repair --resync restored backup.par2
```

如果原件已经丢失，手头只剩两份改过名的残片，可将它们放在 `../parts` 再运行：

```sh
node /path/to/moonpar2.cjs plan --resync --search ../parts backup.par2
node /path/to/moonpar2.cjs repair --resync --search ../parts restored backup.par2
```

例如，原件有 17 个块，两份残片分别保留前 8 块和后 8 块。即使残片带有额外的文件头，`plan` 也会报告 `slices from fragments 16` 和 `missing slices 1`。再有 1 个独立恢复块即可修复。若第 17 块也在残片中，只用索引即可恢复。修复结果按卷中原路径写入 `restored`，两份残片均保留。

## 作为 MoonBit 库

```sh
moon add xmyd0915/moonpar2@0.8.0
```

在包配置导入 `"xmyd0915/moonpar2" @par`，通过 `create`、`read_set`、`verify`、`repair` 处理内存数据。大文件应用使用 `create_stream`、`verify_stream`、`repair_stream`，通过回调提供分块读写；长度及偏移采用 UInt64。核心库不访问磁盘、不调用外部 PAR2 程序。完整[调用示例](examples/library/main.mbt)可以通过 `moon run examples/library --target js` 运行。

接入磁盘或对象存储时，参阅[流式接口指南](docs/STREAMING.md)及可运行的 [Unicode 恢复示例](examples/streaming/main.mbt)。将同一集合最新的 `verify` 或 `verify_stream` 结果传入 `set.plan_repair(statuses)`，即可在应用内判断所需恢复数据。文件或卷发生变化后应重新校验，最终输出由 `repair` 的整文件校验确认。

## 支持范围

| 项目 | 0.8.0 |
| --- | --- |
| 文件与目录 | 最多 4096 个普通文件，含空文件；中文、日文、emoji 和多级相对路径 |
| 改名与移动 | 按文件长度、前 16 KiB MD5 和整文件 MD5 匹配完整副本，CLI 每次最多搜索 4096 个候选文件 |
| 源数据错位 | 按 IFSC 的 CRC32 和 MD5 匹配同一文件中仍完整的块，包括末尾短块和内容重复的块 |
| 残片恢复 | 跨候选文件搜索完整块，可合用原文件残存内容和恢复分卷，按原目录和块序重建 |
| 大文件 | 命令行默认流式处理；64 位长度与偏移，内存不随源文件总量线性增长 |
| 源块 | 最多 32768 个，块宽为 4 的倍数，自动选择或手动指定 |
| 恢复数据 | 最多 32 个不同恢复块，输入卷总计 64 MiB |
| 容错 | 坏包跳过、错位重同步、重复元数据、多卷合并、未知包忽略 |
| 分卷 | 索引与恢复分卷写出、同组自动发现、各恢复分卷自带两份元数据 |
| 路径保护 | 拒绝越界、绝对路径、设备名、冲突布局、符号链接与目录联接 |

修复能力取决于损失块数和剩余恢复方程的独立性。例如 8 个 256 KiB 恢复块约占 2 MiB 加元数据，可修复至多 8 个丢失块。空目录及 Packed 扩展尚未实现。

大文件验收可运行 `python tests/streaming.py --mib 4096 --par2 /path/to/par2`：脚本使用超过 4 GiB 的真实文件，在 256 MiB Node 堆限制下创建、校验和修复，检查完整 SHA-256 和进程峰值内存。

## 分开存放恢复数据

```sh
node moonpar2.cjs create --recovery-blocks 8 --volume-blocks 2 backup.par2 documents photos
node moonpar2.cjs repair restored backup.par2
```

这会生成 `backup.par2` 索引及 `backup.vol000+002.par2`、`backup.vol002+002.par2`、`backup.vol004+002.par2`、`backup.vol006+002.par2`。每个分卷有 2 个恢复块；索引不含恢复块。将需要使用的剩余分卷放回同一目录，再从索引或任意分卷启动修复。索引丢失不妨碍读取分卷，实际修复能力由剩余有效块决定。命名、发现规则和故障案例见[分卷指南](docs/VOLUMES.md)。

## 验证与维护

[PAR2 2.0 覆盖矩阵](docs/CONFORMANCE.md)逐项说明核心包、路径、资源预算和未实现扩展。[GitHub Actions](https://github.com/xmyd0915/moonpar2/actions)在 Ubuntu 和 Windows 运行同一组测试，并保存覆盖结果。

```sh
moon fmt --check
moon check --target all --deny-warn
moon test --target js --deny-warn
moon test --target wasm-gc --deny-warn
moon build cmd/main --target js --deny-warn
python tests/conformance.py --par2 /path/to/par2 --report _build/conformance.json
python tests/capacity.py --mib 256 --par2 /path/to/par2 --report _build/capacity.json
python tests/streaming.py --mib 1024 --par2 /path/to/par2 --report _build/streaming.json
python tests/unicode_interop.py --par2 /path/to/par2
python tests/volumes.py --par2 /path/to/par2 --report _build/volumes.json
python tests/relocated.py --par2 /path/to/par2 --report _build/relocated.json
python tests/shifted.py --par2 /path/to/par2 --report _build/shifted.json
python tests/fragments.py --par2 /path/to/par2 --report _build/fragments.json
```

参考工具固定为 [par2cmdline 1.4.0](https://github.com/Parchive/par2cmdline/releases/tag/v1.4.0) 和 [MultiPar 1.3.3.6](https://github.com/Yutaka-Sawada/MultiPar/releases/tag/v1.3.3.6) 官方包。双方分别写入、读取和修复目录备份，修复结果以 SHA-256 比对；四类核心数据包还做逐字节对照。中文目录通过两款工具双向修复；MultiPar 还验证仅校验列表及相关恢复。Windows CI 下载固定 SHA-256 的 MultiPar 归档完成验证。

MoonPar2 源码采用 [MIT 许可证](LICENSE)。独立命令行内嵌所用 MoonBit 标准库的 Apache 2.0 许可证和上游 NOTICE。par2cmdline 与 MultiPar 作为单独运行的互操作测试工具。维护说明和版本变化见[开发指南](docs/DEVELOPMENT.md)及[变更记录](CHANGELOG.md)。
