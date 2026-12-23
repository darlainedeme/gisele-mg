"""The code each step of a run computes with, hashed, against the versions in its cache key: a
change to a step's code, or to anything it reads, that leaves its cache key alone fails the build,
because a run would then be served answers the old code computed.

A step's code is read from the source, never run:

- its function in `gisele.api` and, function by function, every function, class and constant
  of `gisele.api` it names, through the module's own names and its imports;
- every module of `gisele.core` and `gisele.data` those name, whole, with every module of
  `gisele.core` and `gisele.data` it imports in turn (a package's `__init__` with it);
- the layers it reads of the run's data (`data.get("roads")`): the fetching class's plumbing
  and each layer's fetcher in `gisele.api.sitedata.SiteData`, so the adapter behind each
  layer is in (every layer when a step names one by a variable).

Each module or function is hashed on its syntax tree without docstrings, so a comment, a
docstring or a line wrapped differently changes nothing. A step's cache key moves when its
own version or a helper's in `uses` moves, when the code version every key carries moves
(`gisele.core.version.CODE_VERSION`), or when a step it is keyed on moves (a step keyed on its
output, `content_key`, hands its output downstream, not its versions).

`tests/test_code_versions.py` fails while `code_versions.lock.json` beside it is out of date:

- a step whose code changed while its key did not: bump its version (or a helper's it uses,
  or the code version for a change to code every step shares);
- a lock that names old versions or hashes: run this script to write it again.

    uv run python scripts/code_versions.py           # write the lock
    uv run python scripts/code_versions.py --accept block6,block8
                                                     # a change that moves no number

The script refuses to write a lock in which a step's code changed and its key did not, unless
`--accept` names the step: a change shown to move no number (a refactor), named in the lock's
diff for review.
"""

from __future__ import annotations

import ast
import hashlib
import json
import sys
from collections.abc import Iterable
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[1]
LOCK = ROOT / "tests" / "code_versions.lock.json"
PACKAGES = {
    "gisele.core": ROOT / "packages" / "core" / "src" / "gisele" / "core",
    "gisele.data": ROOT / "packages" / "data" / "src" / "gisele" / "data",
    "gisele.api": ROOT / "packages" / "api" / "src" / "gisele" / "api",
}
# read whole: the computing packages. `gisele.api` is read function by function, since one of
# its modules (the runner) holds every step's function
WHOLE = ("gisele.core", "gisele.data")
# what keys are made of, not what a step computes: the graph declares each step's key and the
# version module holds the code version every key carries, so a change to either moves keys
# by itself. `gisele.data.scope` salts a preview's keys and paths with its app's name and
# leaves production's as they are: steps read it, and none computes with it
NOT_CODE = {"gisele.core.graph", "gisele.core.version", "gisele.data.scope"}
# the run's data: the class that fetches it, the method that lists its fetchers by layer, and
# the methods every layer goes through
DATA_CLASS = ("gisele.api.sitedata", "SiteData")
FETCHERS = "_fetchers"
PLUMBING = ("__init__", "_submit", "get", "lat", "lon")


def module_file(name: str) -> Path | None:
    for pkg, path in PACKAGES.items():
        if name == pkg or name.startswith(pkg + "."):
            rel = name[len(pkg) :].lstrip(".").replace(".", "/")
            base = path / rel if rel else path
            for f in (base.with_suffix(".py") if rel else None, base / "__init__.py"):
                if f is not None and f.is_file():
                    return f
    return None


def is_package(name: str) -> bool:
    f = module_file(name)
    return f is not None and f.name == "__init__.py"


def _strip(tree: ast.AST) -> ast.AST:
    """The tree without docstrings, so only code is hashed."""
    for node in ast.walk(tree):
        body = getattr(node, "body", None)
        if (
            isinstance(node, ast.Module | ast.ClassDef | ast.FunctionDef | ast.AsyncFunctionDef)
            and body
            and isinstance(body[0], ast.Expr)
            and isinstance(body[0].value, ast.Constant)
            and isinstance(body[0].value.value, str)
        ):
            node.body = body[1:] or [ast.Pass()]
    return tree


def walk_code(node: ast.AST) -> Iterable[ast.AST]:
    """Every node under `node` but type annotations, which compute nothing."""
    todo = [node]
    while todo:
        n = todo.pop()
        yield n
        for name, value in ast.iter_fields(n):
            if name in ("annotation", "returns"):
                continue
            if isinstance(value, ast.AST):
                todo.append(value)
            elif isinstance(value, list):
                todo.extend(v for v in value if isinstance(v, ast.AST))


def _digest(node: ast.AST) -> str:
    return hashlib.sha256(ast.dump(_strip(node), include_attributes=False).encode()).hexdigest()[
        :16
    ]


@dataclass
class Module:
    name: str
    tree: ast.Module
    # top-level definitions and assignments by name
    defs: dict[str, ast.AST] = field(default_factory=dict)
    # names bound by imports anywhere in the module: name -> (module, attribute or None)
    imports: dict[str, tuple[str, str | None]] = field(default_factory=dict)


_modules: dict[str, Module] = {}


def _resolve(mod: str, level: int, here: str) -> str:
    if level == 0:
        return mod
    parts = here.split(".")
    base = parts if is_package(here) else parts[:-1]
    base = base[: len(base) - (level - 1)]
    return ".".join([*base, mod] if mod else base)


def _imports_of(node: ast.AST, here: str) -> dict[str, tuple[str, str | None]]:
    out: dict[str, tuple[str, str | None]] = {}
    for n in ast.walk(node):
        if isinstance(n, ast.Import):
            for a in n.names:
                if a.asname:
                    out[a.asname] = (a.name, None)
                else:
                    out[a.name.split(".")[0]] = (a.name.split(".")[0], None)
                    out.setdefault(a.name, (a.name, None))
        elif isinstance(n, ast.ImportFrom):
            src = _resolve(n.module or "", n.level, here)
            for a in n.names:
                sub = f"{src}.{a.name}"
                target = (sub, None) if module_file(sub) else (src, a.name)
                out[a.asname or a.name] = target
    return out


def load(name: str) -> Module:
    if name not in _modules:
        f = module_file(name)
        assert f is not None, name
        tree = ast.parse(f.read_text(), filename=str(f))
        m = Module(name, tree)
        for node in tree.body:
            if isinstance(node, ast.FunctionDef | ast.AsyncFunctionDef | ast.ClassDef):
                m.defs[node.name] = node
            elif isinstance(node, ast.Assign | ast.AnnAssign):
                targets = node.targets if isinstance(node, ast.Assign) else [node.target]
                for t in targets:
                    for x in ast.walk(t):
                        if isinstance(x, ast.Name):
                            m.defs[x.id] = node
        m.imports = _imports_of(tree, name)
        _modules[name] = m
    return _modules[name]


def ours(name: str) -> bool:
    return any(name == p or name.startswith(p + ".") for p in PACKAGES) and name not in NOT_CODE


def whole(name: str) -> bool:
    return any(name == p or name.startswith(p + ".") for p in WHOLE)


def version_homes(versions: Iterable[str]) -> dict[str, str]:
    """The module that declares each of these versions (`CODE_VERSION = "block6/3"`)."""
    wanted = set(versions)
    out: dict[str, str] = {}
    for pkg in WHOLE:
        root = PACKAGES[pkg]
        for f in sorted(root.rglob("*.py")):
            rel = f.relative_to(root).with_suffix("")
            parts = [p for p in rel.parts if p != "__init__"]
            name = ".".join([pkg, *parts])
            for node in ast.parse(f.read_text()).body:
                if (
                    isinstance(node, ast.Assign)
                    and isinstance(node.value, ast.Constant)
                    and node.value.value in wanted
                    and any(
                        isinstance(t, ast.Name) and t.id.endswith("VERSION") for t in node.targets
                    )
                ):
                    out[node.value.value] = name
    return out


def _data_class() -> tuple[ast.ClassDef, dict[str, ast.AST], dict[str, ast.AST]]:
    """The class that fetches the run's data: its methods, and its fetchers by layer."""
    m = load(DATA_CLASS[0])
    cls = m.defs[DATA_CLASS[1]]
    assert isinstance(cls, ast.ClassDef)
    methods: dict[str, ast.AST] = {
        n.name: n for n in cls.body if isinstance(n, ast.FunctionDef | ast.AsyncFunctionDef)
    }
    fetchers: dict[str, ast.AST] = {}
    for n in ast.walk(methods[FETCHERS]):
        if isinstance(n, ast.Return) and isinstance(n.value, ast.Dict):
            for k, v in zip(n.value.keys, n.value.values, strict=True):
                if isinstance(k, ast.Constant) and isinstance(k.value, str):
                    fetchers[k.value] = v
    return cls, methods, fetchers


def _layer(n: ast.AST) -> str | None:
    """The layer a call reads from the run's data, `data.get("roads")` or
    `state.data.get(...)`: its name, "*" when the name is not written out, else None."""
    if not (
        isinstance(n, ast.Call)
        and isinstance(n.func, ast.Attribute)
        and n.func.attr == "get"
        and (
            (isinstance(n.func.value, ast.Name) and n.func.value.id == "data")
            or (isinstance(n.func.value, ast.Attribute) and n.func.value.attr == "data")
        )
    ):
        return None
    if n.args and isinstance(n.args[0], ast.Constant) and isinstance(n.args[0].value, str):
        return n.args[0].value
    return "*"


@dataclass
class Closure:
    """The modules read whole and the parts of `gisele.api` read one by one: a function, a
    method (`Class.method`) or one of the data class's fetchers (`SiteData[roads]`). A module
    that declares another step's version (`homes`) is that step's code: it is not read in,
    and the version is noted in `reads_versions` instead."""

    homes: dict[str, str] = field(default_factory=dict)  # module -> version
    own: set[str] = field(default_factory=set)
    modules: set[str] = field(default_factory=set)
    parts: dict[tuple[str, str], ast.AST] = field(default_factory=dict)
    reads_versions: set[str] = field(default_factory=set)
    layers: set[str] = field(default_factory=set)

    def add_module(self, name: str) -> None:
        if not ours(name) or name in self.modules or module_file(name) is None:
            return
        v = self.homes.get(name)
        if v is not None and v not in self.own:
            self.reads_versions.add(v)
            return
        if not whole(name):
            # a module of `gisele.api` named whole: its top-level code, part by part
            for d in load(name).defs:
                self.add_function(name, d)
            return
        self.modules.add(name)
        parts = name.split(".")
        for i in range(2, len(parts)):
            self.add_module(".".join(parts[:i]))
        for mod, attr in load(name).imports.values():
            self.add_module(mod)
            if attr is not None and module_file(f"{mod}.{attr}"):
                self.add_module(f"{mod}.{attr}")

    def add_target(self, mod: str, attr: str | None) -> None:
        if not ours(mod):
            return
        if whole(mod) or attr is None:
            self.add_module(mod)
        else:
            self.add_function(mod, attr)

    def add_function(self, mod: str, name: str) -> None:
        if (mod, name) in self.parts:
            return
        m = load(mod)
        node = m.defs.get(name)
        if node is None:
            # a name the module imports and passes on
            if name in m.imports:
                self.add_target(*m.imports[name])
            return
        if (mod, name) == DATA_CLASS:
            # the data class is read through the layers asked of it (`data_layers`)
            self.layers.add("*")
            return
        self.parts[(mod, name)] = node
        self.scan(mod, node, skip=name)

    def scan(
        self, mod: str, node: ast.AST, skip: str = "", cls: ast.ClassDef | None = None
    ) -> None:
        """Every name `node` reads, followed: a function or constant of its module, an
        import, a module's attribute, a method of its own class through `self`."""
        m = load(mod)
        local = _imports_of(node, mod)
        methods = {n.name: n for n in (cls.body if cls else []) if isinstance(n, ast.FunctionDef)}
        for n in walk_code(node):
            layer = _layer(n)
            if layer is not None:
                self.layers.add(layer)
            if isinstance(n, ast.Name):
                ident = n.id
                bound = local.get(ident) or (None if ident in m.defs else m.imports.get(ident))
                if bound is not None:
                    # a module of `gisele.api` is read through its attributes (below)
                    if not (bound[1] is None and ours(bound[0]) and not whole(bound[0])):
                        self.add_target(*bound)
                elif ident in m.defs and ident != skip:
                    self.add_function(mod, ident)
            elif isinstance(n, ast.Attribute) and isinstance(n.value, ast.Name):
                if n.value.id == "self" and n.attr in methods and cls is not None:
                    if n.attr == FETCHERS:
                        continue  # each layer's fetcher is a part of its own (`data_layers`)
                    key = (mod, f"{cls.name}.{n.attr}")
                    if key not in self.parts:
                        self.parts[key] = methods[n.attr]
                        self.scan(mod, methods[n.attr], cls=cls)
                    continue
                # a module's attribute: `lp.solve`, `resource.source_of`
                bound = local.get(n.value.id) or m.imports.get(n.value.id)
                if bound and bound[1] is None and ours(bound[0]) and not whole(bound[0]):
                    self.add_function(bound[0], n.attr)

    def data_layers(self) -> None:
        """The data class's plumbing and the fetchers of the layers this step asks for,
        every fetcher when it asks for a layer by a name not written out."""
        if not self.layers:
            return
        mod = DATA_CLASS[0]
        cls, methods, fetchers = _data_class()
        for name in PLUMBING:
            key = (mod, f"{cls.name}.{name}")
            if name in methods and key not in self.parts:
                self.parts[key] = methods[name]
                self.scan(mod, methods[name], cls=cls)
        wanted = set(fetchers) if "*" in self.layers else self.layers & set(fetchers)
        for layer in sorted(wanted):
            key = (mod, f"{cls.name}[{layer}]")
            if key not in self.parts:
                self.parts[key] = fetchers[layer]
                self.scan(mod, fetchers[layer], cls=cls)


def part_digest(node: ast.AST) -> str:
    return _digest(node)


def module_digest(name: str) -> str:
    return _digest(load(name).tree)


def closure_of(fn: Any, homes: dict[str, str], own: set[str]) -> Closure:
    c = Closure(homes=homes, own=own)
    c.add_function(fn.__module__, fn.__name__)
    c.data_layers()
    return c


def build() -> dict[str, Any]:
    """The lock as the code stands: every step's versions, its key's versions and its code."""
    from gisele.api.runner import runners
    from gisele.core import graph
    from gisele.core.version import CODE_VERSION

    run = runners()
    nodes = {n.id: n for n in (*graph.nodes(True), *graph.nodes())}
    key_memo: dict[str, str] = {}

    def key_versions(nid: str) -> str:
        if nid not in key_memo:
            n = nodes[nid]
            ups = [
                "output" if nodes[u].content_key else key_versions(u)
                for u in (*n.keyed_upstream, *(n.soft if n.key_soft is None else n.key_soft))
                if u in nodes
            ]
            blob = json.dumps([CODE_VERSION, n.version, list(n.uses), ups])
            key_memo[nid] = hashlib.sha256(blob.encode()).hexdigest()[:16]
        return key_memo[nid]

    homes = {
        m: v
        for v, m in version_homes(
            {n.version for n in nodes.values()} | {u for n in nodes.values() for u in n.uses}
        ).items()
    }
    steps: dict[str, Any] = {}
    code: dict[str, str] = {}
    for nid, n in nodes.items():
        c = closure_of(run[nid], homes, {n.version, *n.uses})
        parts = sorted(c.modules) + sorted(f"{m}:{f}" for m, f in c.parts)
        for m in c.modules:
            code[m] = module_digest(m)
        for (m, f), node in c.parts.items():
            code[f"{m}:{f}"] = part_digest(node)
        steps[nid] = {
            "version": n.version,
            "uses": list(n.uses),
            "key": key_versions(nid),
            "code": hashlib.sha256(json.dumps([(p, code[p]) for p in parts]).encode()).hexdigest()[
                :16
            ],
            "reads": parts,
            "reads_versions": sorted(c.reads_versions),
        }
    return {"code_version": CODE_VERSION, "steps": steps, "code": dict(sorted(code.items()))}


def problems(lock: dict[str, Any], now: dict[str, Any]) -> tuple[list[str], list[str]]:
    """Steps whose code changed while their key did not, and whether the lock is stale."""
    unbumped: list[str] = []
    stale: list[str] = []
    old_steps, new_steps = lock.get("steps", {}), now["steps"]
    old_code = lock.get("code", {})
    for nid, s in new_steps.items():
        o = old_steps.get(nid)
        if o is None:
            stale.append(f"{nid}: a new step")
            continue
        if s["code"] != o["code"]:
            changed = [
                p
                for p in s["reads"]
                if old_code.get(p) != now["code"][p] or p not in o.get("reads", [])
            ] + [p for p in o.get("reads", []) if p not in s["reads"]]
            if s["key"] == o["key"]:
                unbumped.append(
                    f"{nid} ({s['version']}): its code changed and its cache key did not: "
                    + ", ".join(changed[:8])
                    + (" and more" if len(changed) > 8 else "")
                )
            else:
                stale.append(f"{nid}: new code under a new key")
        elif s["key"] != o["key"] or s["version"] != o["version"]:
            stale.append(f"{nid}: a new key")
    for nid in old_steps:
        if nid not in new_steps:
            stale.append(f"{nid}: no longer a step")
    if lock.get("code_version") != now["code_version"]:
        stale.append("the code version")
    if lock.get("code") != now["code"] and not stale and not unbumped:
        stale.append("the hashes of code no step's key depends on")
    return unbumped, stale


def text(data: dict[str, Any]) -> str:
    return json.dumps(data, indent=1, sort_keys=True) + "\n"


def main(argv: Iterable[str]) -> int:
    args = list(argv)
    accept: set[str] = set()
    if "--accept" in args:
        accept = set(args[args.index("--accept") + 1].split(","))
    now = build()
    lock = json.loads(LOCK.read_text()) if LOCK.exists() else {}
    unbumped, _ = problems(lock, now) if lock else ([], [])
    refused = [u for u in unbumped if u.split(" ")[0] not in accept]
    if refused:
        print("refusing to write the lock: bump these steps' versions first, or name them in")
        print("--accept if the change moves no number:")
        for u in refused:
            print(f"  {u}")
        return 1
    LOCK.write_text(text(now))
    print(f"wrote {LOCK.relative_to(ROOT)}: {len(now['steps'])} steps, {len(now['code'])} parts")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
