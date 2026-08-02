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

### 1. Write the failing fixtures first

Copy `templates/test_codemod.py`. Every codemod ships **all five** of these
cases before the transformer exists:

| Case | Why it exists |
|---|---|
| plain | the happy path |
| aliased (`import x as y`) | naive matchers rewrite the wrong binding |
| shadowed local (`x = Fake()`) | the name is not your module here |
| comment / formatting nearby | proves the CST is preserved |
| unrelated module | proves the blast radius is bounded |

Add a sixth for `from x import y` whenever the target could be imported that way.

Run them. They must fail for the right reason before you write any transformer.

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

### 4. Dry-run the whole repo

```bash
uv run --with libcst python -m libcst.tool codemod -x --unified-diff=3 mymod.MyCommand src/
```

Nothing is written. Read the diff. Check the failure counters in the summary -
`Failed to codemod N files` is not a warning you skim past.

Note the `=` is required: `-u 3` and bare `-u` both crash argparse.

### 5. Apply, then prove it

Drop `--unified-diff` to write. Then run the target repo's own test suite and
paste the real output. "Should work" is not a result.

```bash
uv run --with libcst python -m libcst.tool codemod -x mymod.MyCommand src/
```

## Before reporting done

- [ ] All five fixture cases green
- [ ] No bare string name comparisons anywhere in the transformer
- [ ] One import strategy, applied consistently
- [ ] Dry-run diff read in full; zero unexplained failures
- [ ] Target repo's tests run, output pasted
- [ ] `try:/except ImportError:` fallbacks around target imports flagged for a
      human (see gotchas - these get half-migrated silently)

## Files here

- `templates/codemod.py` - working module-rename command, keep-alias strategy
- `templates/test_codemod.py` - the five mandatory fixtures
- `references/gotchas.md` - read when something behaves oddly; every entry was
  reproduced, not assumed
