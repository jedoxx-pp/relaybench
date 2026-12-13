# RelayBench · 同版复核

**v0.1.0 · Python 3.9+ · standard library only · offline**

A reviewer approved a CSV, but someone changed a number before delivery.
RelayBench checks the actual bytes, not the filename. It ties one decision
to one handoff using SHA-256, whether the reviewer is a person or an agent.

同名文件不一定是同一版。编写者登记文件，复核者检查后写明结论，交付前再核对。
即使只改了一个数字，旧结论也不能通过。工具只核对版本与记录，不替人审核业务内容。

## Try it / 试用

Run in a fresh copy of this folder. The included inventory is fictional.
No installation, account or network is needed. Use a new output name on
each run. 在解压目录执行，无需安装依赖。示例是虚构的办公用品库存。

1. **Writer / 编写者** — Send the file and the resulting handoff together.
   生成交接单，连同原文件一起交给复核者。

   ```sh
   python3 relaybench.py prepare examples/inventory.csv --author Alice --out handoff.json
   ```

2. **Reviewer / 复核者** — Inspect the received file independently before
   recording a decision. Check all three rows: received minus dispatched
   equals remaining (82, 24, 30). Use `reject` instead of `pass` if incorrect.
   自行核实三行的入库量减出库量，确认余量后记录结论；有误时用 `reject`。

   ```sh
   python3 relaybench.py review examples/inventory.csv --handoff handoff.json --reviewer Bo --decision pass --note "All three balances match: 82, 24, 30" --out review.json
   ```

3. **Delivery / 交付者** — Verify the actual file about to be delivered.
   Only this command's exit code 0 means a matching pass. 交付前对最终文件执行，
   仅此步骤返回 0 且显示 `PASS` 才表示选定的通过记录与当前版本相符。

   ```sh
   python3 relaybench.py verify examples/inventory.csv --handoff handoff.json --review review.json
   ```

Try changing 82 to 83 in a **copy** and run step 3 on that copy: expect
`BLOCKED` (exit 1). Renaming without changing bytes is fine. To revise,
prepare a **new** handoff and review; keep both earlier records for reference.
将副本中的 82 改成 83，再对副本执行第 3 步，会拦截交付。换名不改内容则无影响。
修订后请另用新文件名重新生成交接单和复核记录，旧文件不会被覆盖。

## Exit codes / 返回码

| Code | Meaning | 含义 |
|---|---|---|
| 0 | Record saved (even a rejection), or verified pass | 写入成功（含驳回），或最终复核通过 |
| 1 | Stale, rejected, or same author and reviewer label | 版本不符、驳回或复核人与编写者同名 |
| 2 | Invalid input, damaged record, file exists, or I/O error | 参数不合法、记录损坏、文件已存在或读写失败 |

## Limits / 边界

- One stable regular file at a time. No symlink inputs. For a folder, review
  the final archive itself. Preserve the handoff exactly: even whitespace edits
  after review invalidate the match. A fresh handoff gets a fresh random ID.
- Supply **one trusted review**. RelayBench does not search for newer decisions,
  enforce a quorum, lock files, or validate facts. Names are labels, not verified
  identities. Checksums detect accidental changes; they are **not signatures**.
  Anyone able to rewrite records could forge new checksums. Keep records under
  independent access control and avoid secrets in notes.
- 仅支持稳定的普通文件。交接单请原样传递，改动空格也会让旧复核失效。
  只核验指定的一条记录，不会自动选择最新记录或汇总多份意见。
  姓名是自填标签，校验和不能代替数字签名；记录需独立保管，请勿在备注中填写敏感信息。

## Regression tests / 回归测试

```sh
python3 -B -m unittest discover -s tests -v
```
