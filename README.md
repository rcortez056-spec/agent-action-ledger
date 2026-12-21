# agent-action-ledger

![tests](https://github.com/rcortez056-spec/agent-action-ledger/actions/workflows/tests.yml/badge.svg)

A tamper-evident log of what your AI agents did. Each action is written as one line, and each line carries the hash of the line before it. Change, delete, add or reorder anything, and `verify` points at the first line that no longer fits.

Python 3.11+, standard library only. One plain text file, no database, no network.

## Use it

```python
from actionledger import Ledger, verify_file

ledger = Ledger("agent-actions.jsonl")
ledger.append("billing-agent", "issue_refund", {"invoice": "INV-1042", "amount_usd": 20})

result = verify_file("agent-actions.jsonl")
print(result.ok, result.entries)
```

Or from the command line:

```bash
python -m actionledger append agent-actions.jsonl --agent billing-agent --action issue_refund --data '{"amount_usd": 20}'
python -m actionledger verify agent-actions.jsonl
python -m actionledger replay agent-actions.jsonl --agent billing-agent
```

`append` writes the line and flushes it to disk before it returns.

## What an entry looks like

```json
{"action":"issue_refund","agent":"billing-agent","data":{"amount_usd":20},"hash":"6198e4...","prev":"0000...","seq":1,"ts":"2026-12-16T12:00:01.123456Z"}
```

The hash covers every other field, including `prev`, the hash of the entry before. The first entry points at 64 zeros.

## What verify catches

| Change to the file | Caught as |
|--------------------|-----------|
| An entry edited (data, agent, action, time) | `bad_hash`, at that line |
| An edited entry with its own hash recomputed | `bad_prev`, at the next line |
| An entry deleted, inserted, copied or moved | `bad_seq` or `bad_prev` |
| Everything after a deletion renumbered | `bad_prev` |
| Blank line, garbage, a cut-off last line, extra fields | `blank_line`, `bad_json`, `partial_line`, `bad_shape` |
| Entries cut off the end | `count_mismatch` or `head_mismatch`, but only against values you saved (below) |

```bash
python examples/demo.py
```

runs a simulated ledger through an edit and a cut-off end, and prints what `verify` says. The actions in the demo are made up.

## Catching a cut-off end

A chain can't show that its last entries were removed, because what remains is still a valid chain. Save the head somewhere else (another machine, a ticket, an email) and check against it later:

```bash
python -m actionledger head agent-actions.jsonl
#   count 4
#   head  6198e43a...

python -m actionledger verify agent-actions.jsonl --expect-count 4 --expect-head 6198e43a...
```

## Secret key

Without a key, anyone who can write to the file can rewrite the whole chain with correct hashes. Set `AGENT_LEDGER_KEY` (or pass `key=b"..."` in Python) and hashes become HMAC-SHA-256, so rebuilding a chain takes the key. The same key is needed to verify.

```bash
export AGENT_LEDGER_KEY="a long random string"
```

## Replay

`replay` prints the timeline and a count per action. It checks the chain first and refuses to show a broken ledger unless you pass `--no-verify`. Filters: `--agent`, `--action`, `--since N`, `--until N`, and `--json` for scripts.

```
#1    2026-12-16T12:00:01.123456Z  billing-agent  issue_refund  {"amount_usd": 20, "invoice": "INV-1042"}
-- 1 entries, 1 agent(s)
   issue_refund: 1
```

Exit codes: 0 fine, 1 the ledger is broken, 2 a bad argument or unreadable file.

## Tests

```bash
python -m unittest discover -s tests -t .
```

45 tests. I also broke the code on purpose in 19 ways (dropped each check in turn, ignored the key, stopped syncing the file, and so on) and confirmed a test fails for each one.

## Honest limits

- **Tamper-evident, not tamper-proof.** It shows that a file was changed. It does not stop anyone deleting the whole file.
- **Without a secret key, the chain can be rebuilt.** Someone who edits the file can recompute every hash after the edit, and `verify` will pass. A test in this repo does exactly that. The key makes this need the key, and anyone who has the key can still forge entries.
- **A cut-off end is only caught against a head you saved elsewhere.** If you never saved one, removed final entries are invisible.
- **It records what you tell it.** It does not watch your agent. An action that is never passed to `append` is not in the ledger.
- **It does not check what the agent logs.** It proves entries were not changed after they were written. It does not prove the agent logged the right thing, and inputs are not signed at the source.
- **Timestamps come from the writing machine's clock.** They are not checked for order or accuracy; the order of entries comes from the chain.
- **One writer at a time.** There is no file locking. Two processes appending at the same instant can write two entries with the same number, and `verify` will then report the ledger as broken.
- **Whole-file reads.** `verify` and the first `append` read the entire file. Very large ledgers will be slow to open.
- **Plain text.** Data is stored as written. Do not log passwords, keys or personal data you would not want in a file.
- **Hashes are over Python's JSON output** (sorted keys, no spaces, UTF-8). Another language has to produce the same bytes to verify a file.
- **Early version.** The file format and API may change before 1.0.

## License

MIT
