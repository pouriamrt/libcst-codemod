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
        # `try:` blocks or function bodies are seen too. It returns CSTNode,
        # so narrow with isinstance or `imp.names` fails mypy --strict.
        imports = [n for n in m.findall(node, m.Import()) if isinstance(n, cst.Import)]
        self._rewrite_calls = any(
            isinstance(alias.name, cst.Name)
            and alias.name.value == OLD
            and alias.asname is None
            for imp in imports
            for alias in imp.names
        )

    def leave_ImportAlias(
        self, orig: cst.ImportAlias, updated: cst.ImportAlias
    ) -> cst.ImportAlias:
        if isinstance(orig.name, cst.Name) and orig.name.value == OLD:
            return updated.with_changes(name=cst.Name(NEW))
        return updated

    def leave_ImportFrom(
        self, orig: cst.ImportFrom, updated: cst.ImportFrom
    ) -> cst.ImportFrom:
        # `from OLD import x` and `from OLD.sub import x`. The module lives in
        # ImportFrom.module, NOT in an ImportAlias, so leave_ImportAlias above
        # never sees it. Miss this and from-imports silently keep pointing at
        # the old package - a half-migration that still imports.
        module = updated.module
        if isinstance(module, cst.Name) and module.value == OLD:
            return updated.with_changes(module=cst.Name(NEW))
        if isinstance(module, cst.Attribute):
            # dotted: rewrite only the leftmost Name (`OLD.sub.x` -> `NEW.sub.x`)
            root = module
            while isinstance(root.value, cst.Attribute):
                root = root.value
            if isinstance(root.value, cst.Name) and root.value.value == OLD:
                return updated.with_changes(
                    module=module.deep_replace(root.value, cst.Name(NEW))
                )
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
