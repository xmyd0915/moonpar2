# 接入分块存储

`create_stream`、`verify_stream`、`repair_stream` 将 PAR2 运算与文件系统分开。调用方可以接入本地磁盘或支持按偏移读取的对象存储。CLI 的适配见 `cmd/main/stream_io.mbt`；不依赖磁盘的可运行示例见 [examples/streaming](../examples/streaming/main.mbt)：

```sh
moon run examples/streaming --target js
```

## 回调契约

| 回调 | 约定 |
| --- | --- |
| `reader(name, offset, length)` | 返回指定位置的恰好 `length` 字节；`offset` 是 UInt64；短读或存储错误应抛出异常 |
| `size(name)` | 返回当前 UInt64 文件长度；不存在返回 `None`，权限或 I/O 错误抛出异常 |
| `writer(name, offset, bytes)` | 将该块写入暂存对象；异常向外传播。空文件也会收到一次偏移为零的空写入 |

`FileInfo` 提供名称、UInt64 长度和 `recoverable` 角色。仅校验成员参与整文件 MD5 校验，不参与恢复矩阵，也不会交给修复写入回调。`files()` 可用于读取集合的名称、长度和角色。

创建会先读取源数据生成文件校验与块校验，再次读取参与恢复的数据计算恢复块；两次之间改变的源块会使创建失败。校验按块读取并返回各文件状态。修复先定位坏块，再消去完好数据并求解缺失块，最后分块写入全部恢复成员。

修复可能在部分暂存写入后发现整文件校验失败或 I/O 错误。只有 `repair_stream` 成功返回，调用方才能将暂存对象交付给用户；失败时清理暂存内容。CLI 实现了这一流程及写盘中断清理。同步回调可以通过抛出异常中止操作。

## 对象改名后按内容查找

调用 `set.find_replacements(wanted, candidates, reader)`，其中 `wanted` 是卷中记录的原名，`candidates` 是按优先顺序排列的 `(存储键, UInt64 长度)`。返回的映射将匹配的原名指向第一个完整副本的存储键。对每一次读取，`reader` 接收候选存储键、偏移和长度。长度不符的对象直接跳过，首段相符后按最多 1 MiB 分块验证整文件 MD5。

调用 `repair_stream` 时，用映射选择 `size` 和 `reader` 的输入对象。没有匹配的成员继续使用原路径。`writer` 接收的始终是卷中成员原名，可直接用于恢复原目录结构。候选在匹配后发生内容变化时，修复仍会进行块校验和最终整文件校验。

## 找回错位的块

对仍可按原名读取的受损对象，调用 `set.verify_stream(size, reader, resync=true)`，再将结果交给 `set.plan_repair`。`healthy` 仍表示原文件完整，`damaged_slices` 列出搜索之后仍需重建的块。执行 `set.repair_stream(size, reader, writer, resync=true)` 时，读取回调会收到匹配到的实际偏移，写入回调收到恢复文件的原始偏移。

单次插入或删除通常会改变文件长度，扫描器先按与文件末尾的距离试读，再逐字节扫描仍缺失的块。总长度相同的多处编辑也会触发逐字节搜索。完整块和短尾块分别匹配，相同内容可复用于多个位置。默认使用固定偏移检查。开启搜索时，对仍有缺块的文件最多按两种窗口长度额外扫描，适合先用 `plan` 比较结果。

## 从其他对象中找回块

对于分散在其他对象中的残片，先传入各候选的存储键和实际字节数，确认可恢复后再写入暂存对象：

```moonbit
let status = set.verify_stream(size, reader, resync=true)
let candidates = [("found/first.tmp", 8199UL), ("found/second.tmp", 7245UL)]
let plan = set.plan_with_fragments(status, candidates, reader)
if plan.state is Repairable {
  set.repair_stream(size, reader, writer, resync=true, candidates~)
}
```

`size` 只接收卷中原名。`reader` 需要同时识别原名和候选键，`writer` 按卷中原名和原始偏移写入。扫描器保留每个块首次匹配的候选键和偏移，可以跨成员复用相同内容。预评估保留传入的文件状态，`plan.missing_slices` 表示搜索后仍需恢复方程的块数。修复时会重新检查实际输入。

候选中既能容纳完整块，也能容纳未补零的短尾块。不同成员的尾块长度越多，扫描候选的遍数可能越多。可以按可能性排列候选，所需位置全部找到时会提前结束。

## 内存与尺寸

按原位置读取的粒度最多为集合块宽。开启错位扫描时，单次读取最多为块宽与 256 KiB 两者中的较大值。源文件本身不整体留在内存。恢复卷和块校验元数据仍在内存中，运算工作区随恢复块数量、块宽变化。磁盘适配必须保留 UInt64 偏移语义。Node 的精确整数范围覆盖本库的 512 GiB 地址预算。

默认块宽按总长度选择；显式设置块宽时，应同时考虑源块数量和冗余量。[符合性矩阵](CONFORMANCE.md)列出资源预算；[大文件验收脚本](../tests/streaming.py)使用真实数据、256 MiB Node 堆限制和完整 SHA-256 验证恢复结果。
