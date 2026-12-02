# PAR2 2.0 符合性与兼容范围

MoonPar2 的符合性目标是实现 PAR2 2.0 核心格式的五类包、文件分组、块排序、校验与恢复，并在损坏卷中继续使用有效包。0.8.0 支持 Unicode Filename、64 位分块 I/O、分卷读写、按 File Description 找回改名文件，以及按 IFSC 从原文件和外部残片中找回完整源块。[PAR2 2.0 格式规范](https://parchive.sourceforge.net/docs/specifications/parity-volume-spec/article-spec.html)

## 核心覆盖矩阵

| 规范部分 | 0.8.0 行为 | 可运行证据 |
| --- | --- | --- |
| Packet Header | 识别魔数、小端长度、4 字节倍数及包 MD5；扫描按字节推进，不依赖损坏后仍然对齐 | `conformance_wbtest.mbt`；`tests/conformance.py` |
| 坏包与截断 | 丢弃校验失败的包；错误长度、插入字节和截断尾部不遮蔽后面的有效包；报告跳过字节数 | 两种写入器 × 两种修复器的 7 类卷样本 |
| 未知包、重复包、乱序 | 忽略未知类型；接受相同元数据及恢复块的重复副本；按 Main 中次序重组文件 | 独立构造的未知包和倒序包；重复元数据样本 |
| 冲突、不同集合 | 拒绝校验有效但内容冲突的重复关键元数据或恢复块；拒绝混合的已识别数据集合 | `volume.mbt` 与核心回归测试 |
| Main | 写入时按 128 位小端数值分别排序恢复及非恢复文件 ID；读取时保留两组角色和源块次序；只读校验集合允许零个恢复文件 | 与 par2cmdline 的核心包逐字节相等；空集合语义单测 |
| File Description | 整文件 MD5、前 16 KiB MD5、长度、名称和 ID；支持多级相对路径及空文件 | 嵌套同名文件、零字节文件、4096 文件恢复 |
| 完整文件匹配 | 按长度和前 16 KiB 的 MD5 筛选候选文件，通过整文件 MD5 后才计入可用数据。可恢复互换名称的文件，也可用剩余分卷修复其他坏块 | `locate_wbtest.mbt`、`tests/relocated.py`，两种工具分别创建和修复，输出逐文件核对 SHA-256 |
| IFSC | 按源块顺序计算 CRC32 和 MD5，尾块补零；恢复文件缺失必要分块校验时拒绝加载 | 尾块损坏测试；标准包逐字节对照 |
| 源块错位 | 在同一受损成员的任意字节位置匹配完整块。用滚动 CRC32 筛选后验 MD5，短尾块按规范补零。所得位置用于解码和输出，最后核对整文件 MD5 | `resync_wbtest.mbt`、`tests/shifted.py`，含插入、删除、总长度不变的编辑、CRC 相同但内容不同，以及两种工具交叉恢复 |
| 从其他文件找回源块 | 将尚缺的 IFSC 项按实际块长、CRC32 和 MD5 索引，在用户提供的候选文件中逐字节匹配。原路径可以缺失。同样的字节可提供给多个成员的相同块 | `fragments_wbtest.mbt`、`tests/fragments.py`，覆盖分散到两份改名残片、短尾块、相同 CRC 的不同内容、仅索引恢复及使用一个恢复块 |
| Recovery Slice | GF(2¹⁶)、生成多项式 0x1100B、标准源块常量和恢复指数；秩不足不产生结果 | 32768 个不同源块常量、32768 块实际文件、非零指数参考卷 |
| Creator | 写入版本和联系 URL；`inspect` 显示创建者；加载及修复失败附带已读取的创建者信息 | 演示输出及缺少 Main / 恢复块失败用例 |
| 单卷元数据冗余 | 写入两份 Main、FileDesc、IFSC；一份损坏可用另一份 | `bad-main-copy` 双向修复 |
| 多卷读写 | 索引和自带重复元数据的恢复分卷；自动发现同目录同名分卷组，可关闭发现；恢复块去重 | `split_wbtest.mbt`、`tests/volumes.py`：丢索引、损坏分卷、显式选择、两种工具分别写出与恢复 |
| 仅校验文件 | 读取、生成、整文件校验；不参与恢复方程，不写进修复输出 | 核心单测、`--check-only` 集成测试；跨工具限制见下文 |

## 路径和文件系统策略

卷中路径相对数据根目录，分隔符为 `/`。创建可递归遍历目录；读取默认使用第一个卷所在目录，也可以通过 `--base-dir` 明确指定。恢复自动建立目标子目录，并要求输出根目录尚不存在。

支持 Unicode 名称（含中文、日文、emoji）、空格、括号、隐藏文件及每级至多 255 个 UTF-16 单元的路径组件；路径总长不超过 4096 个 UTF-16 单元，最多 64 级。拒绝绝对路径、盘符、父目录穿越、空路径组件、Windows 保留设备名、不兼容字符、尾部点或空格、完整路径大小写冲突以及同路径既是文件又是目录的冲突。

命令行对每一级已有路径组件检查符号链接和 Windows 目录联接，并拒绝跟随。输入打开时再次检查普通文件及读取长度，输出采用排他创建。测试覆盖输入、输出祖先联接和校验和完全有效的恶意路径包。跨平台路径检查不能替代操作系统沙箱：不要允许其他进程在运行期间恶意替换目录。

文件改名或移动后，`--search` 在指定的候选中匹配完整副本，输出使用卷内原路径。`--resync` 在受损成员自身的数据中匹配完整块。同时指定两项时，扫描器还会搜索其他候选文件，将找到的块用于尚缺的原始位置。每一块的有效字节必须在某一个输入文件中连续存在。恢复卷自身插入或删除字节后，包解析器也会重新定位下一个有效包。备份内容覆盖普通文件的路径和数据，空目录、权限、时间戳及符号链接本身均未记录。

## 资源范围

| 维度 | 上限与验证 |
| --- | --- |
| 文件数 | 4096 个；4096 个文件分布于 64 个目录的恢复通过，4097 个被拒绝 |
| 搜索候选文件 | 命令行一次最多 4096 个普通文件。匹配完整副本时按长度和前缀筛选，按至多 1 MiB 分块验整文件。搜索残片时，候选只需容纳待匹配块的有效字节，每个候选对每种仍需匹配的实际块长最多扫描一遍 |
| 总输入 | 流式处理，64 位长度和偏移；内存接口保留 256 MiB 预算，大文件使用流式 API |
| 源块数 | 至多 32768；达到格式核心算法的源块数量上限。仅校验文件不占恢复方程的源块 |
| 块宽 | 4 的正整数倍，至多 16 MiB；创建可用 `--slice-size` 明确指定 |
| 恢复块 | 至多 32 个不同指数，指数范围 0–65535 |
| 输入卷 | 总计 64 MiB，命令行至多 256 个卷 |
| 扫描开销 | 每个卷的候选包哈希工作量限制为卷长的 4 倍；超限明确失败 |

创建、校验和修复通过回调逐块读写，使用 64 位长度及偏移。Node CLI 默认启用流式路径；修复先写暂存目录，全部文件校验通过后再交付。源文件总量地址预算为 512 GiB，仍受 32768 源块和块宽约束；这是地址能力，实测尺寸以验收报告为准。编码缓冲的有效恢复字节预算为 32 MiB。分卷输出的 64 MiB 总预算包含各卷重复元数据；库在分组前计算总量，过多元数据时可增大每卷恢复块数，减少重复。

## 可选扩展

Unicode Filename（UTF-16LE）已实现读写及覆盖名称语义，同时支持 par2cmdline / MultiPar 通行的 UTF-8 FileDesc 名称。覆盖名称与回退名称均执行路径校验。ASCII/Unicode Comment、Input File Slice、Recovery File Slice Checksum、Packed Main、Packed Recovery Slice 尚未实现；有效未知包会被忽略，缺少核心 Main 的 Packed 集合明确失败。

## 独立参考验证

参考程序固定为 par2cmdline 1.4.0，下载归档有 SHA-256 校验。Main、FileDesc、IFSC、RecvSlic 在同样输入及参数下逐字节相等。目录和受损卷测试将两个工具分别作为写入器，再分别由两个工具修复；每个修复器只拿到测试中的受损卷，不会悄悄使用完好的旁路分卷。

par2cmdline 1.4.0 创建时会忽略空输入文件，因此它生成的目录样本不证明空文件重建能力。MoonPar2 自己创建的集合则有删除空文件后重建的独立测试。

显式非恢复文件列表已通过 MultiPar 的独立校验和恢复验证。par2cmdline 1.4.0 对同一功能在 Windows 异常退出、Linux 段错误：其代码仅为恢复文件分配 SourceBlocks，后续非恢复文件匹配路径却会访问该存储，见上游 [AllocateSourceBlocks 与匹配逻辑](https://github.com/Parchive/par2cmdline/blob/v1.4.0/src/par2repairer.cpp)。测试保留这一诊断，不将该工具的异常计为通过。与此版本交换卷时使用默认的全部文件参与恢复模式；需要非恢复集合时可使用 MultiPar。

## 运行覆盖检查

```sh
moon test --target js --deny-warn
moon test --target wasm-gc --deny-warn
moon build cmd/main --target js --deny-warn
python tests/conformance.py --par2 /path/to/par2 --report _build/conformance.json
python tests/relocated.py --par2 /path/to/par2 --report _build/relocated.json
python tests/shifted.py --par2 /path/to/par2 --report _build/shifted.json
python tests/fragments.py --par2 /path/to/par2 --report _build/fragments.json
python tests/capacity.py --mib 256 --par2 /path/to/par2 --report _build/capacity.json
python tests/streaming.py --mib 1024 --par2 /path/to/par2 --report _build/streaming.json
python tests/unicode_interop.py --par2 /path/to/par2 --multipar /path/to/par2j64.exe
```

改名测试还会移动一个 64 MiB + 1 字节的真实文件，仅用参考工具生成的索引和移动后的文件恢复，核对完整 SHA-256，并记录搜索与恢复的进程峰值内存。给 `tests/relocated.py` 添加 `--large-mib 4096` 可对超过 4 GiB 的文件运行同一用例。

错位测试使用 64 个整块和一个短尾块。在第三块之前插入 5 字节，原偏移报告缺 63 块，错位扫描后只用索引即可恢复。在第三块内部删除 3 字节，还需 1 个恢复块。先插入 5 字节、再在另一块内删除 5 字节，文件总长度不变，缺块由 39 降至 1。MoonPar2 和 par2cmdline 分别写卷和修复，输出逐文件核对 SHA-256。`tests/shifted.py --large-mib N` 可调节另一个真实文件用例的尺寸，记录分块扫描的耗时和峰值内存。

残片测试将一份含 17 个块的中文路径文件拆到两个带额外文件头的候选中，再删除原文件。保留全部块时仅给索引，抽去一块时增加一个恢复块。两种工具各自写卷，也各自修复这两种输入，输出逐文件核对 SHA-256。另一个用例按奇偶位置分散不同的 1 MiB 块，保留 61 字节尾块并丢掉一个整块。使用 `tests/fragments.py --par2 /path/to/par2 --large-mib 4096` 可以在 256 MiB Node 堆限制下复现超过 4 GiB 的修复。

GitHub Actions 在 Ubuntu 和 Windows 使用相同入口，并上传结果 JSON，便于逐项核对通过与兼容限制。
