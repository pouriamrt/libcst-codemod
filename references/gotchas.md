# LibCST gotchas

Every entry here was reproduced against libcst 1.9.0, not inferred from docs.
Read this when output looks wrong or a test fails for a reason you cannot place.

## 1. `-u 3` and bare `-u` crash argparse

```
$ ... codemod -x -u 3 mymod.MyCommand src/
3 is not a valid codemod command

$ ... codemod -x -u mymod.MyCommand src/
argument -u/--unified-diff: invalid int value: 'mymod.MyCommand'
```

`--unified-diff` takes an optional int, so argparse eats the next positional.
Use the equals form: `--unified-diff=3`.

## 2. `remove_unused_import` silently no-ops on aliased imports

```python
RemoveImportsVisitor.remove_unused_import(self.context, "requests")
```

Against `import requests as r` this removes nothing and reports nothing. Pair it
with an `AddImportsVisitor.add_needed_import` and the file ends up with **both**
the old aliased import and a new one - broken, with `0 warnings were generated`.

Pass the alias, or work from the node:

```python
RemoveImportsVisitor.remove_unused_import(self.context, "requests", asname="r")
RemoveImportsVisitor.remove_unused_import_by_node(self.context, import_node)
```

Signature: `remove_unused_import(context, module, obj=None, asname=None)`.

Better still: for a pure module rename, skip both visitors and rewrite the
`ImportAlias` name in place, as `templates/codemod.py` does. No add, no remove,
no bookkeeping.

## 3. `AddImportsVisitor` inserts a blank line after the import block

Fixtures fail on a one-character diff:

```
AssertionError: 'import httpx\nhttpx.get(u)\n' != 'import httpx\n\nhttpx.get(u)\n'
```

The expected string needs `\n\n` after the import section. Not a bug; just
budget for it when hand-writing expected output.

## 4. Conditional imports get half-migrated

```python
try:
    import requests
except ImportError:
    requests = None
```

A module rename rewrites the `import` line and every resolved call site, but the
fallback assignment `requests = None` is an ordinary local binding the rename
cannot see. Result: `import httpx`, fallback still binding `requests`, call sites
on `httpx` - and a `NameError` on the exact path the fallback existed to protect.

Detect before running:

```bash
rg -n -B2 -A4 'except ImportError' --glob '*.py' src/
```

Flag every hit for a human. Do not paper over it inside the codemod.

## 5. Metadata forces a full-repo pass

`METADATA_DEPENDENCIES` triggers `Calculating full-repo metadata...` before any
file is transformed. Correct, but it dominates runtime on large trees. It is not
hung - give it time, and scope `PATH` to the narrowest subtree that could contain
matches rather than always passing the repo root.

## 6. `node.body` is not always a list

```python
for stmt in module.body:
    for inner in stmt.body:   # TypeError: 'IndentedBlock' object is not iterable
```

`SimpleStatementLine.body` is a sequence; `FunctionDef.body` is an
`IndentedBlock`. Hand-rolled walks break the moment an import sits inside a
function or a `try:`. Use matchers instead, which also reach nested imports:

```python
import libcst.matchers as m
for imp in m.findall(node, m.Import()):
    ...
```

## 7. `assertCodemod` does resolve metadata

Worth stating because it is easy to assume otherwise: `CodemodTest` builds the
metadata wrapper for you, so `QualifiedNameProvider` works inside fixtures.
Alias and shadowing cases are testable without touching a real repo.

## 8. `--no-format` when there is no formatter configured

The runner may try to shell out to a formatter after transforming. Pass
`--no-format` for a clean signal while iterating, and let the repo's own
formatter run as a separate, reviewable step.
