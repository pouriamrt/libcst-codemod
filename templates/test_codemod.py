"""The five mandatory fixtures. Write these BEFORE the transformer.

    uv run --with libcst --with pytest python -m pytest test_codemod.py -q

Each case exists because it has broken a real codemod. Do not delete one
because it looks redundant - the aliased and shadowed cases are the two that
turn a rename into an outage.
"""

from libcst.codemod import CodemodTest

from codemod import RenameModule


class TestRenameModule(CodemodTest):
    TRANSFORM = RenameModule

    def test_plain(self) -> None:
        self.assertCodemod(
            "import requests\nrequests.get(u)\n",
            "import httpx\nhttpx.get(u)\n",
        )

    def test_aliased_keeps_binding(self) -> None:
        # The binding is `r`, not `requests`. Rewriting the call site to
        # `httpx.get` would reference an unbound name.
        self.assertCodemod(
            "import requests as r\nr.get(u)\n",
            "import httpx as r\nr.get(u)\n",
        )

    def test_shadowed_local_untouched(self) -> None:
        # `requests` here is a local variable, not the module.
        self.assertCodemod(
            "import requests\n\n\ndef f(u):\n"
            "    requests = Fake()\n    return requests.get(u)\n",
            "import httpx\n\n\ndef f(u):\n"
            "    requests = Fake()\n    return requests.get(u)\n",
        )

    def test_comment_and_formatting_preserved(self) -> None:
        self.assertCodemod(
            "import requests\nrequests.get(u)  # keep me\n",
            "import httpx\nhttpx.get(u)  # keep me\n",
        )

    def test_unrelated_module_untouched(self) -> None:
        self.assertCodemod(
            "import os\nos.getcwd()\n",
            "import os\nos.getcwd()\n",
        )

    def test_from_import(self) -> None:
        # The module sits in ImportFrom.module, not an ImportAlias. Binding
        # (`get`) is unchanged, so call sites stay put.
        self.assertCodemod(
            "from requests import get\nget(u)\n",
            "from httpx import get\nget(u)\n",
        )

    def test_from_import_dotted(self) -> None:
        self.assertCodemod(
            "from requests.adapters import HTTPAdapter\nHTTPAdapter()\n",
            "from httpx.adapters import HTTPAdapter\nHTTPAdapter()\n",
        )

    def test_conditional_import_is_half_migrated(self) -> None:
        # ponytail: known ceiling - fallback bindings are not tracked. The
        # import is renamed but the `except ImportError` fallback binding is
        # not, so a failed import leaves `httpx` unbound. Upgrade path: resolve
        # the fallback assignment's binding too, or (cheaper, what step 0 does)
        # detect these files and hand them to a human. See gotchas.md #4.
        self.assertCodemod(
            "try:\n    import requests\nexcept ImportError:\n"
            "    requests = None\nrequests.get(u)\n",
            "try:\n    import httpx\nexcept ImportError:\n"
            "    requests = None\nhttpx.get(u)\n",
        )
