---
name: libcst-codemod
description: Use when refactoring Python across many files - API migrations, import or package renames, replacing deprecated calls, bulk typing changes. Writes scope-aware LibCST codemods with tests that survive aliases and shadowing. Not for single-file edits (use Edit) or non-Python languages.
---

# LibCST Codemods

Regex and `ast` both lose. Regex has no idea what a name means; `ast` discards
comments and formatting, so a three-line migration returns a whole-file diff
nobody can review. LibCST parses to a concrete syntax tree, so untouched code
stays byte-identical and the diff shows only the change.

## When this fires

Use it when the job is **3+ files**, or **any rename where an alias or a shadowed
local could exist**. Below that bar, plain `Edit` is faster and this is ceremony.

Do not use it for: renaming a local inside one function, non-Python files, or
changes that need type inference LibCST does not have (LibCST resolves names,
not types).

## Setup

No install needed:

```bash
uv run --with libcst --with pytest python -m pytest test_mymod.py -q
uv run --with libcst python -m libcst.tool codemod -x --unified-diff=3 mymod.MyCommand src/
```

`-x` means "read the command straight from this module path" and skips the
`.libcst.codemod.yaml` registry entirely. You never need that config file.

## The workflow — do these in order

Skipping step 1 is how a cleanup becomes an incident report.

### 0. Pre-flight: find what a codemod cannot see

Run this before writing anything. Conditional imports with fallback bindings
are the one case a name-based rewrite half-migrates silently:

```bash
rg -n -B2 -A4 'except ImportError' --glob '*.py' src/
```

Every hit that touches the target module goes to a human. A codemod renames the
`import` and the call sites but cannot see `except ImportError: requests = None`,
so it produces a `NameError` on exactly the path the fallback existed to protect.
Do not try to fix these inside the codemod. See `references/gotchas.md` #4.

### 1. Write the failing fixtures first

Copy `templates/test_codemod.py`. Every codemod ships **all six** of these
cases before the transformer exists:

| Case | Why it exists |
|---|---|
| plain | the happy path |
| aliased (`import x as y`) | naive matchers rewrite the wrong binding |
| shadowed local (`x = Fake()`) | the name is not your module here |
| comment / formatting nearby | proves the CST is preserved |
| unrelated module | proves the blast radius is bounded |
| `from x import y` | the module hides in `ImportFrom.module`, which `leave_ImportAlias` never sees |

`templates/test_codemod.py` ships these six plus two more: a dotted
`from x.sub import y` variant, and `test_conditional_import_is_half_migrated`,
which pins the step-0 limitation as behaviour so it cannot regress unnoticed.
Run the unmodified pair first: all eight should pass.

Then change the fixtures to your own migration and run them again. The cases
your migration changes must fail for the right reason before you edit the
transformer.

### 2. Resolve names with metadata, never by string

**Banned:** `node.value.value == "requests"`. That matches a shadowed local and
misses `import requests as r`.

**Required:**

```python
from libcst.metadata import QualifiedNameProvider

class MyCommand(VisitorBasedCodemodCommand):
    METADATA_DEPENDENCIES = (QualifiedNameProvider,)

    def leave_Attribute(self, orig, updated):
        names = {n.name for n in self.get_metadata(QualifiedNameProvider, orig)}
        if any(n.startswith("requests.") for n in names):
            return updated.with_changes(value=cst.Name("httpx"))
        return updated
```

`QualifiedNameProvider` collapses aliases to the canonical dotted path and
reports shadowed locals as `LOCAL`, so both hard cases fall out for free.

### 3. Pick ONE import strategy and hold it

This is where working codemods produce broken code. Rewriting the import and
rewriting the call sites are **coupled**. Mixing the two strategies emits code
that imports one name and calls another, with zero warnings.

| Strategy | Import becomes | Call sites |
|---|---|---|
| **keep-alias** (default) | `import requests as r` -> `import httpx as r` | untouched, still `r.get` |
| **normalize** | drop aliased import, add `import httpx` | rewrite every one to `httpx.get` |

Keep-alias is the smaller diff and the safer default. Under it, only rewrite
call sites when the binding name itself changed - that is, only for an
unaliased `import requests`. `templates/codemod.py` implements this correctly.

**Renaming a module needs neither import visitor.** Rewrite `ImportAlias.name`
and `ImportFrom.module` in place: no add, no remove, no bookkeeping. Reach for
`AddImportsVisitor` only when the migration introduces an import that was not
there before - a deprecated call replaced by one from a different package, or a
logging upgrade that pulls in a new module:

```python
from libcst.codemod.visitors import AddImportsVisitor, RemoveImportsVisitor

# inside a leave_* method, having confirmed the node via QualifiedNameProvider:
AddImportsVisitor.add_needed_import(self.context, "structlog")            # import structlog
AddImportsVisitor.add_needed_import(self.context, "typing", "Sequence")   # from typing import Sequence
RemoveImportsVisitor.remove_unused_import(self.context, "logging", asname=None)
```

`add_needed_import` is idempotent and skips imports already present. The
`asname=` argument on the remove side is **not** optional in practice: without
it the call silently no-ops on aliased imports and you ship both the old and the
new one. That failure mode is `references/gotchas.md` #2 - read it before using
either visitor.

### 4. Dry-run the whole repo

```bash
uv run --with libcst python -m libcst.tool codemod -x --unified-diff=3 mymod.MyCommand src/
```

Nothing is written. Read the diff.

**Attach every option value.** `--unified-diff=3` and `--jobs=1` (or `-j1`)
work; the space-separated `-u 3` and `-j 1` do not - argparse hands the value to
the `COMMAND` positional and you get `3 is not a valid codemod command`. This
bites every value-taking flag, not just these two.

The runner forks across all cores by default and prints a per-run summary:

```
 - Transformed 2 files successfully.
 - Skipped 0 files.
 - Failed to codemod 0 files.
 - 0 warnings were generated.
```

`Failed` and `Skipped` are not lines to skim past - a non-zero `Failed` means
those files were left untouched, so the migration is partial and the repo is now
in a mixed state. Re-run the failures alone with `--jobs=1` to get a readable
traceback instead of interleaved parallel output:

```bash
uv run --with libcst python -m libcst.tool codemod -x --jobs=1 mymod.MyCommand path/to/failing.py
```

`--include-generated` and `--include-stubs` are off by default, so generated
files and `.pyi` stubs are skipped silently. If the migration needs them, pass
the flags; if it does not, say so when reporting coverage.

### 5. Apply, then prove it

Drop `--unified-diff` to write. Then run the target repo's own test suite and
paste the real output. "Should work" is not a result.

```bash
uv run --with libcst python -m libcst.tool codemod -x mymod.MyCommand src/
```

## Before reporting done

- [ ] Step 0 pre-flight run; every `except ImportError` hit flagged for a human
- [ ] All six fixture cases green
- [ ] No bare string name comparisons anywhere in the transformer
- [ ] One import strategy, applied consistently
- [ ] Dry-run diff read in full; `Failed` and `Skipped` both zero, or each one
      explained
- [ ] Target repo's tests run, output pasted
- [ ] Said explicitly whether generated files and `.pyi` stubs were in scope

## Files here

- `templates/codemod.py` - working module-rename command, keep-alias strategy
- `templates/test_codemod.py` - the five mandatory fixtures
- `references/gotchas.md` - read when something behaves oddly; every entry was
  reproduced, not assumed
