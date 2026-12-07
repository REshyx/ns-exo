# 外排序输出缓冲候选

当前大P128 reader003继续使用冻结A37、原4500s sort上限；没有热修改或补认准入。
分区前缀的低吞吐只是观测，尚未独立证明I/O小写入是整段瓶颈。

`codex/ddconf-stream-bounded-io`只给`BinaryWriter`请求每stream 64KiB的固定输出
缓冲，并在open前调用`pubsetbuf`。缓冲由writer自身持有，声明在ofstream之前，
保证关闭/析构时生命周期有效。三个记录族最多192个partition writer，对应请求
12MiB；其余oracle/merge writer另计，不声称12MiB是全部进程内存或实际系统I/O。
没有改变记录格式、读入、逐记录校验/SHA/count、磁盘记账、排序/几何判据、checked
close或成功后的私有scratch清理政策。关闭失败仍不得产生通过结果。

[本地小验证](../experiments/ddconf/evidence/20261120/bounded-writer-candidate-small-validation.json)
使用WSL独立portable sorter，旧/新各自通过真实物理记录、体积/面积法向、重复实体、
坏标签/面/坐标、错误SHA、配额及external spill的既有回归。另一个独立物理fixture
含10,368tet，拆成128分片/384输入文件并交错E/I/L，强制64桶/192个输出；
23,131,928B全部规范字节、每桶SHA/计数、输入前后及原始期望记录一致，包含完整
和末尾不满buffer的关闭路径。命令保留在新verifier和原始result中，输出不覆盖。

```bash
python3 verify/check-stream-writer-buffer.py --baseline /absolute/old-sorter \
  --candidate /absolute/new-sorter --output /absolute/fresh-output
```

这里只证明有界小记录正确性，没有测得大I/O提速，也不是native EVP/NetCDF/MPI
完整backend gate。若需要在后续大尝试采用，先冻结新native源码/driver，重新做
完整小backend门槛，再以新sort/admit目录复用已闭合reader；保留当前尝试的结果、
原时限及所有部分文件，不必重跑已经通过的MPI load/emit或source conversion。
