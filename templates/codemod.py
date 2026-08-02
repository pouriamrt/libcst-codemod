"""Module-rename codemod template. Keep-alias strategy.

Copy this file, change OLD/NEW, extend as needed.

    import requests        ->  import httpx        + rewrite `requests.x` -> `httpx.x`
    import requests as r   ->  import httpx as r   + call sites untouched (still `r.x`)

Run:
    uv run --with libcst python -m libcst.tool codemod -x \
        --unified-diff=3 codemod.RenameModule src/     # dry-run
    uv run --with libcst python -m libcst.tool codemod -x \
        codemod.RenameModule src/                      # apply
"""

import libcst as cst
import libcst.matchers as m
from libcst.codemod import VisitorBasedCodemodCommand
from libcst.metadata import QualifiedNameProvider

OLD = "requests"
NEW = "httpx"


class RenameModule(VisitorBasedCodemodCommand):
    DESCRIPTION = f"Rename module {OLD} -> {NEW}"
    METADATA_DEPENDENCIES = (QualifiedNameProvider,)

    def visit_Module(self, node: cst.Module) -> None:
        # Call sites are only rewritten when the *binding name* changes, which
        # happens solely for an unaliased `import OLD`. With `import OLD as r`
        # the binding stays `r`, so touching call sites would unbind them.
        #
        # findall (not a manual walk over node.body) so imports nested in
        # `try:` blocks or function bodies are seen too.
        self._rewrite_calls = any(
            isinstance(alias.name, cst.Name)
            and alias.name.value == OLD
            and alias.asname is None
            for imp in m.findall(node, m.Import())
            for alias in imp.names
        )

    def leave_ImportAlias(
        self, orig: cst.ImportAlias, updated: cst.ImportAlias
    ) -> cst.ImportAlias:
        if isinstance(orig.name, cst.Name) and orig.name.value == OLD:
            return updated.with_changes(name=cst.Name(NEW))
        return updated

    def leave_Attribute(
        self, orig: cst.Attribute, updated: cst.Attribute
    ) -> cst.BaseExpression:
        if not self._rewrite_calls:
            return updated
        # Never compare the raw string: that matches shadowed locals and misses
        # aliases. QualifiedNameProvider resolves both.
        names = {n.name for n in self.get_metadata(QualifiedNameProvider, orig)}
        if any(n.startswith(f"{OLD}.") for n in names):
            return updated.with_changes(value=cst.Name(NEW))
        return updated
