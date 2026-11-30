"""Figure checks a project learns from what reviewers noted on the figures it delivered.

A check is the mechanical part of a figure rule: a function that reads a saved matplotlib Figure and
says, in a note the agent reads beside its other figure notes, what a reader of the figure could not
see or would read wrongly (figure_check.py holds the packaged ones). Runs of 2026-11-03 to 11-05 drew
figures against rules their agents had read, with the paper's original beside each preview, and
left the faults in; a note that named the panel when the figure was saved was acted on. So when the
owner, or a reviewer, notes a fault on a delivered figure (reviews.py, aspect ``figures``), the
meta-agent may write a check for it, with a test.

A check is admitted only when every gate passes: a static check (it reads the figure and changes
nothing), its test in the sandbox (it finds the fault in a figure built to show it and says nothing
of the same figure drawn right), silence on every correct figure kept so far (CORRECT_FIGURES and the
right figure of each check admitted before), its evidence (a note by a person, or notes on tasks of
MIN_QUESTIONS research questions) and an independent review. It then runs on trial for SHADOW_TASKS
tasks: its notes are logged, not shown. What keeps it is its use, counted from the figure-check logs
of finished tasks: it is retired when it has not fired in IDLE_TASKS tasks, or when the agents left
most of the faults it named in their figures. The owner can mark any check right (it stays, and its
trial ends) or wrong (it goes).

Layout under ``<project>/.oceanx/research/checks/``::

    checks.json    every check: status, code, test, evidence, counts, the owner's mark
    changes.jsonl  every change, with its reason
    learned/       the checks and their tests, exported for reading
"""
from __future__ import annotations

import ast
import hashlib
import json
import re
import shutil
import tempfile
import textwrap
from collections.abc import Callable
from datetime import UTC, datetime
from pathlib import Path

from oceanx import figure_check
from oceanx.research.llm import parse_json_object
from oceanx.research.memory import ResearchMemory
from oceanx.research.toolbook import _FILE_METHOD, _FILE_PATH, FORBIDDEN_CALLS
from oceanx.research.tree_store import atomic_write_text

SHADOW_TASKS = 5  # finished tasks a new check runs in before its notes reach the agents
IDLE_TASKS = 20  # tasks in a row in which a check ran without firing before it is retired
MIN_FIRED = 5  # figures a check named a fault in before the share the agents fixed decides
MIN_FIXED_SHARE = 0.5  # below it, a check whose faults the agents mostly left in is retired
MIN_QUESTIONS = 2  # research questions a check's notes must come from when no person wrote one
MAX_NEW_PER_REVIEW = 3
MAX_PROPOSALS = 5
MAX_CHECK_LINES = 60
MAX_NOTES_SHOWN = 24  # notes on figures shown to the meta-agent, the newest first
MAX_CODE_CHARS = 3000  # of the code that drew a noted figure
REPLY_KEPT = 2000
VERDICTS = ("right", "wrong")
LIVE = ("trial", "listed")
_NAME = re.compile(r"[a-z][a-z0-9_]{2,39}")
IMPORTS = frozenset({"math", "numpy", "matplotlib"})
# What figure_check.py always checks, so that nothing is learned twice.
PACKAGED = {
    "squashed": "a main curve flattened because a light background series sets the y axis",
    "colour_ranges": "a colour range much wider or much narrower than the field it colours",
    "log_bars": "bars on a log or symlog axis",
    "no_colour_bar": "a field coloured by its values that no colour bar explains",
    "small_text": "text smaller than 6.5 pt",
}
# Calls that change, draw or save a figure: a check only reads the figure it is given.
_CHANGES = re.compile(
    r"set_\w+|add_\w+|remove|cla|clf|close|draw\w*|show|pause|tight_layout|subplots_adjust"
    r"|colorbar|legend|text|annotate|plot\w*|imshow|pcolor\w*|contour\w*|tricontour\w*|scatter|bar|barh"
    r"|fill\w*|ax[hv]line|ax[hv]span|quiver\w*|streamplot|hist\w*|subplots?|figure|gca|gcf|sca"
    r"|autoscale\w*|relim|grid|tick_params|invert_\w+|twin[xy]|inset_axes|secondary_\w+")
# Figures drawn right, on which no check may fire. Each is a script whose figure() returns one.
CORRECT_FIGURES = (
    '''
import numpy as np
from matplotlib.figure import Figure

def figure():
    days = np.arange(2000)
    raw = 2 * np.sin(days / 300) + 4 * np.sin(days * 0.7)
    smooth = 2 * np.sin(days / 300)
    fig = Figure(figsize=(7, 3))
    ax = fig.add_subplot()
    ax.plot(days, raw, color="0.8", linewidth=0.5)
    ax.plot(days, smooth, color="black", linewidth=1.5, label="smoothed")
    ax.set_ylim(-2.4, 2.4)
    ax.set_xlabel("Day")
    ax.set_ylabel("Transport (Sv)")
    ax.legend(loc="upper right")
    ax.text(0.02, 0.9, "(a)", transform=ax.transAxes, fontweight="bold")
    other = ax.twinx()
    other.plot(days, np.cos(days / 300), color="tab:green", linewidth=1)
    other.set_ylabel("Index", color="tab:green")
    return fig
''',
    '''
import numpy as np
from matplotlib.figure import Figure

def figure():
    lon, lat = np.meshgrid(np.linspace(105, 122, 40), np.linspace(5, 23, 40))
    field = 3 * np.sin(lon / 3) * np.cos(lat / 4)
    land = np.where((lon < 108) & (lat > 18), 1.0, np.nan)
    fig = Figure(figsize=(7, 3))
    axes = fig.subplots(1, 2)
    for letter, ax, scale in zip("ab", axes, (1, 0.8)):
        mesh = ax.pcolormesh(lon, lat, scale * field, vmin=-3, vmax=3, cmap="RdBu_r")
        ax.contour(lon, lat, scale * field, levels=[-2, 0, 2], colors="k", linewidths=0.5)
        ax.pcolormesh(lon, lat, land, cmap="Greys", vmin=0, vmax=2)
        ax.set_xlabel("Longitude (°E)")
        ax.text(0.02, 0.9, f"({letter})", transform=ax.transAxes, fontweight="bold")
    axes[0].set_ylabel("Latitude (°N)")
    fig.colorbar(mesh, ax=list(axes), label="Streamfunction (Sv)")
    return fig
''',
    '''
import numpy as np
from matplotlib.figure import Figure

def figure():
    fig = Figure(figsize=(4, 3))
    ax = fig.add_subplot()
    terms, values, spread = ["adv", "cor", "pgf"], np.array([2.4, -2.8, 3.5]), np.array([0.3, 0.4, 0.5])
    ax.barh(terms, values, xerr=spread, color=["tab:olive", "tab:green", "tab:purple"], label="2011-2022")
    ax.axvline(0, color="k", linewidth=0.8)
    ax.set_xlim(-4.5, 4.5)
    ax.set_xlabel("Term (10$^{-11}$ m s$^{-2}$)")
    ax.legend(loc="lower right")
    return fig
''',
    '''
import numpy as np
from matplotlib.figure import Figure

def figure():
    lon, lat = np.meshgrid(np.linspace(105, 122, 40), np.linspace(5, 23, 40))
    field = 15 + 10 * np.cos(lat / 6) + np.sin(lon / 2)
    fig = Figure(figsize=(4, 3))
    ax = fig.add_subplot()
    filled = ax.contourf(lon, lat, field, levels=np.linspace(field.min(), field.max(), 11), cmap="viridis")
    fig.colorbar(filled, ax=ax, label="SST (°C)")
    ax.set_xlabel("Longitude (°E)")
    ax.set_ylabel("Latitude (°N)")
    return fig
''',
)

WRITING_INSTRUCTIONS = """\
You maintain the figure checks of OceanX, an ocean-science research system. Its agents draw figures with
matplotlib. Each time their code saves a figure, every check reads the Figure and returns short notes on
what a reader could not see or would read wrongly; the agent reads the notes and fixes its figure.
Below are notes that people or reviewers made on figures OceanX delivered, with the code that drew each.

Propose at most {max_new} new checks that would have caught such a fault mechanically, the most useful
first. A check is worth adding only when it would find the same fault in other figures, of other data,
and stay silent on figures drawn right. Prefer no check over one that would also fire on good figures.

Each check must:
- be one function `def <name>(figure):` that returns a list of notes, one string each: which panel, what
  is wrong and what to do, in one sentence. `_panel(ax, index)` gives a panel's name, such as
  "panel (b)", for the axes at that index in figure.axes; colour bar axes have `ax._colorbar` set;
- only read the figure: its axes, lines, collections, images, patches, texts, colour bars and limits. It
  never changes, draws, saves or closes the figure, prints or touches a file, and keeps no state;
- name no variable, region, dataset, file or value of one study: it is about how figures read;
- import only {imports}, inside the function, and never pyplot;
- be at most {max_lines} lines, with a docstring whose first sentence says what it finds.

Do not propose a check that the packaged checks or the learned ones already make (listed below).

Each check needs a test: two functions, `bad()` and `good()`, each building a small figure with made-up
data with `matplotlib.figure.Figure` and returning it. bad() shows the fault the notes describe; good() is
the same figure drawn right. The harness asserts that the check returns notes for bad() and none for
good(), and none for a set of other figures drawn right. The test may not save or print.

The "notes" line lists the ids (such as N03) of the notes the check answers.

Reply with one section per check in exactly this form and nothing else. The first code block of a
section is the check, the second is its test. Do not put code in JSON.

### check: <name>
notes: N01, N04
rationale: <one sentence>
```python
def <name>(figure):
    ...
```
```python
from matplotlib.figure import Figure

def bad():
    ...

def good():
    ...
```

If no check is worth adding, reply with the two words: no checks
"""

REVISION_INSTRUCTIONS = """\

# Refused
The checks below were refused, each for the reason given. Return a corrected version of those that can
be corrected, under the same name and in the same form, and leave the others out. Do not return a check
that was accepted, and do not add a new one. If none can be corrected, reply with the two words: no checks
"""

REVIEW_INSTRUCTIONS = """\
You review one figure check before it runs on every figure that ocean scientists' code saves. You did not
write it. Its test has been run and passes: it finds the fault in its bad() figure and nothing in its
good() figure, nor in other figures drawn right. Reject it only for a defect that you name: it would also
fire on figures drawn right (a false alarm on a common, correct way of drawing), it does not find the
fault the notes describe, it changes the figure, its note does not say what to do, or it is tied to one
study (a variable, region, file or value). A missing feature or a point of style is not a defect.

Reply with JSON only: {{"verdict": "accept" | "reject", "reason": "<one sentence>"}}

The notes it answers:
{notes}

Check:
{code}

Its test:
{test}
"""

_SECTION = re.compile(r"^[ \t]*(?:#{2,6}[ \t]*|\*\*)check(?:[ \t]*\d+)?[ \t]*:\W{0,3}([A-Za-z_]\w*).*$",
                      re.MULTILINE | re.IGNORECASE)
_BLOCK = re.compile(r"^[ \t]*```[^\n`]*\n(.*?)^[ \t]*```[ \t]*$", re.MULTILINE | re.DOTALL)
_FIELD = re.compile(r"^[ \t>*-]*(notes|rationale)\**[ \t]*:\**[ \t]*(.*)$", re.MULTILINE | re.IGNORECASE)

HARNESS = '''
import json
import matplotlib

matplotlib.use("Agg")
import candidate

NAME, TEST, CORRECT = json.loads({payload!r})
check = getattr(candidate, NAME)
space = {{}}
exec(TEST, space)
found = check(space["bad"]())
assert isinstance(found, list) and found and all(isinstance(note, str) and note.strip() for note in found), (
    f"it found nothing in bad(): {{found!r}}")
quiet = check(space["good"]())
assert quiet == [], f"it found {{quiet!r}} in good()"
for number, source in enumerate(CORRECT, 1):
    space = {{}}
    exec(source, space)
    quiet = check(space["figure"]())
    assert quiet == [], f"it found {{quiet!r}} in correct figure {{number}}"
'''


def read_proposals(reply: str) -> list[dict]:
    """The checks one reply proposes: per check a heading, the notes it answers, and two fenced code
    blocks, the check and then its test. A section that is incomplete is still returned, so that it
    is refused by itself."""
    reply = reply.replace("\r\n", "\n")
    marks = list(_SECTION.finditer(reply))
    if not marks:
        if re.search(r"\bno checks\b", reply, re.IGNORECASE):
            return []
        raise ValueError("it has no section that starts with '### check: <name>'.")
    proposals = []
    for mark, following in zip(marks, [*marks[1:], None], strict=True):
        body = reply[mark.end():following.start() if following else len(reply)]
        blocks = [textwrap.dedent(block).strip("\n") for block in _BLOCK.findall(body)]
        fields = {key.lower(): value.strip() for key, value in _FIELD.findall(body.split("```", 1)[0])}
        proposals.append({"name": mark.group(1), "code": blocks[0] if blocks else "",
                          "test": blocks[1] if len(blocks) > 1 else "",
                          "notes": re.findall(r"N\d+", fields.get("notes", "")),
                          "rationale": fields.get("rationale", "")})
    return proposals


def _statements(tree: ast.AST, *, reads_only: bool) -> None:
    """Refuse imports beyond IMPORTS, file access, calls that escape the checks and, when
    ``reads_only``, calls that change, draw or save a figure."""
    forbidden = FORBIDDEN_CALLS - {"getattr"} if reads_only else FORBIDDEN_CALLS
    for node in ast.walk(tree):
        if isinstance(node, (ast.Import, ast.ImportFrom)):
            modules = ([alias.name for alias in node.names] if isinstance(node, ast.Import)
                       else [node.module or ""])
            for module in modules:
                if module.split(".")[0] not in IMPORTS:
                    raise ValueError(f"Only {', '.join(sorted(IMPORTS))} may be imported; not {module}.")
                if reads_only and module.startswith("matplotlib.pyplot"):
                    raise ValueError("A check reads the figure it is given; it may not use pyplot.")
            if isinstance(node, ast.ImportFrom) and any(
                    _FILE_METHOD.fullmatch(alias.name) or alias.name == "*" for alias in node.names):
                raise ValueError("That import can bypass the file-access checks.")
        elif isinstance(node, ast.Call) and isinstance(node.func, ast.Name) and node.func.id in forbidden:
            raise ValueError(f"{node.func.id}() is not allowed.")
        elif isinstance(node, ast.Call) and isinstance(node.func, ast.Attribute):
            if _FILE_METHOD.fullmatch(node.func.attr):
                raise ValueError(f"{node.func.attr}() reads or writes a file, which a check may not do.")
            if reads_only and _CHANGES.fullmatch(node.func.attr):
                raise ValueError(f"{node.func.attr}() changes or draws the figure; a check only reads it.")
        elif isinstance(node, (ast.Global, ast.Nonlocal)):
            raise ValueError("No state outside the function may be changed.")
        elif isinstance(node, ast.Attribute) and node.attr.startswith("__"):
            raise ValueError("Double-underscore attributes are not allowed.")
        elif isinstance(node, ast.Constant) and isinstance(node.value, str) and _FILE_PATH.search(node.value):
            raise ValueError("A check or its test may not contain a file path.")


def check_check_code(code: str, *, name: str) -> None:
    """Refuse a check that does more than read the figure it is given."""
    try:
        tree = ast.parse(code)
    except SyntaxError as exc:
        raise ValueError(f"The check does not parse: {exc.msg}.") from exc
    if len(tree.body) != 1 or not isinstance(tree.body[0], ast.FunctionDef) or tree.body[0].name != name:
        raise ValueError(f"The code must be exactly one function named {name}.")
    function = tree.body[0]
    if ([arg.arg for arg in function.args.args] != ["figure"] or function.args.vararg or function.args.kwarg
            or function.args.kwonlyargs or function.args.posonlyargs or function.args.defaults
            or function.decorator_list or function.returns):
        raise ValueError("A check takes one argument, the figure, with no default, annotation or decorator.")
    if not ast.get_docstring(function):
        raise ValueError("The check needs a docstring that says what it finds.")
    if len(code.strip().splitlines()) > MAX_CHECK_LINES:
        raise ValueError(f"A check has at most {MAX_CHECK_LINES} lines.")
    _statements(ast.Module(body=function.body[1:], type_ignores=[]), reads_only=True)


def check_test_code(test: str) -> None:
    """A test builds two small figures, bad() and good(), from made-up data."""
    try:
        tree = ast.parse(test)
    except SyntaxError as exc:
        raise ValueError(f"The test does not parse: {exc.msg}.") from exc
    defined = {node.name for node in tree.body if isinstance(node, ast.FunctionDef)}
    if not {"bad", "good"} <= defined:
        raise ValueError("The test defines bad() and good(), each returning a figure.")
    _statements(tree, reads_only=False)


def run_check_test(name: str, code: str, test: str, correct: list[str], *, timeout: int = 180) -> str | None:
    """Run a check in the sandbox on its test's two figures and on every correct figure, beside the
    packaged checks it would run with. None when it passes, otherwise why it failed."""
    import asyncio

    from oceanx.sandbox.execution import (
        ResourceLimits,
        SandboxExecutionPolicy,
        SandboxUnavailableError,
        current_python_runtime,
        run_sandboxed_command,
    )
    with tempfile.TemporaryDirectory(prefix="oceanx-check-test-") as directory:
        root = Path(directory).resolve()
        (root / "tmp").mkdir()
        packaged = Path(figure_check.__file__).read_text(encoding="utf-8")
        (root / "candidate.py").write_text(packaged.rstrip() + "\n\n\n" + code + "\n", encoding="utf-8")
        (root / "check_test.py").write_text(HARNESS.format(payload=json.dumps([name, test, correct])),
                                            encoding="utf-8")
        try:
            runtime = current_python_runtime()
            policy = SandboxExecutionPolicy(
                read_only_roots=(), runtime_read_roots=runtime.read_roots, writable_roots=(root,),
                output_root=root, temporary_root=root / "tmp",
                limits=ResourceLimits(wall_time_seconds=timeout, cpu_time_seconds=timeout))
            result = asyncio.run(run_sandboxed_command(
                (str(runtime.executable), "check_test.py"), policy=policy, cwd=root,
                environment={"PYTHONPATH": str(root), "PYTHONNOUSERSITE": "1", "MPLBACKEND": "Agg",
                             "MPLCONFIGDIR": str(root / "tmp")}))
        except SandboxUnavailableError as exc:  # an untried check never runs on agents' figures
            return f"The sandbox is not available: {exc}"[:300]
    if result.status.value != "succeeded":
        lines = result.stderr.decode("utf-8", errors="replace").strip().splitlines()
        return (lines[-1] if lines else f"The test ended as {result.status.value}.")[:300]
    return None


def _correct_figure(test: str) -> str:
    """A check's test as a correct figure for the checks that come after it."""
    return f"{test.rstrip()}\n\n\ndef figure():\n    return good()\n"


def _task_use(root: Path) -> dict[str, dict]:
    """What each learned check did in one task, from its agents' figure-check logs: on how many
    delivered figures it named a fault while shown or on trial, and on how many of those the fault
    was gone, or still there, at the figure's last save."""
    saves: dict[str, list[dict]] = {}
    for log in sorted(Path(root).glob("agents/*/.runtime/figure-check.jsonl")):
        try:
            lines = log.read_text(encoding="utf-8", errors="replace").splitlines()
        except OSError:
            continue
        for line in lines:
            try:
                record = json.loads(line)
                path = str(record["path"])
            except (ValueError, KeyError, TypeError):
                continue
            if "/outputs/" in path.replace("\\", "/"):  # a delivered figure, not a draft
                saves.setdefault(path, []).append(record)
    use: dict[str, dict] = {}
    for records in saves.values():
        ran = {name for record in records for name in record.get("ran") or ()}
        for name in ran:
            seen = use.setdefault(name, {"fired": 0, "fixed": 0, "trial_fired": 0, "kept": 0})
            # What it said at each save it ran at; the last of them is the figure as delivered.
            said = [[note for note in record.get("learned") or () if note.get("check") == name]
                    for record in records if name in (record.get("ran") or ())]
            if any(note.get("shown") for found in said for note in found):
                seen["fired"] += 1
                seen["fixed"] += not said[-1]
            elif any(said):
                seen["trial_fired"] += 1
                seen["kept"] += bool(said[-1])
    return use


class CheckBook:
    def __init__(self, memory: ResearchMemory):
        self.memory = memory
        self.root = memory.root / "checks"

    # --- state -------------------------------------------------------------------
    def _path(self) -> Path:
        return self.root / "checks.json"

    def _load(self) -> dict:
        path = self._path()
        data = json.loads(path.read_text(encoding="utf-8")) if path.is_file() else {}
        return {"checks": data.get("checks", {}), "counted": data.get("counted", []),
                "noted": data.get("noted", [])}

    def _save(self, data: dict) -> None:
        atomic_write_text(self._path(), json.dumps(data, ensure_ascii=False, indent=2))
        folder = self.root / "learned"  # readable copies; tasks do not load these files
        shutil.rmtree(folder, ignore_errors=True)
        for name, check in data["checks"].items():
            if check.get("status") in LIVE:
                atomic_write_text(folder / f"{name}.py", check["code"].rstrip() + "\n")
                atomic_write_text(folder / f"test_{name}.py", check["test"].rstrip() + "\n")

    def _log(self, change: dict) -> None:
        self.root.mkdir(parents=True, exist_ok=True)
        with (self.root / "changes.jsonl").open("a", encoding="utf-8") as stream:
            stream.write(json.dumps({"at": datetime.now(UTC).isoformat(), **change}, ensure_ascii=False) + "\n")

    def changes(self, limit: int = 30) -> list[dict]:
        path = self.root / "changes.jsonl"
        lines = path.read_text(encoding="utf-8").splitlines() if path.is_file() else []
        return [json.loads(line) for line in lines[-limit:]]

    def checks(self) -> dict[str, dict]:
        return self._load()["checks"]

    def module_text(self) -> str:
        """The learned checks a task's figure check runs, after figure_check.py in the sitecustomize:
        each check's code, then the list it reads. Empty while the project has none."""
        live = [(name, check) for name, check in sorted(self.checks().items()) if check.get("status") in LIVE]
        if not live:
            return ""
        listing = "".join(f"\n    ({name!r}, {name}, {check['status'] == 'listed'})," for name, check in live)
        return ("\n\n\n".join(check["code"].strip() for _, check in live)
                + f"\n\n\nLEARNED_CHECKS = ({listing}\n)\n")

    def version(self) -> str | None:
        """Names the learned checks a task runs. None while none is on trial or listed, so that such
        a task runs exactly the packaged checks."""
        text = self.module_text()
        return "checks@" + hashlib.sha256(text.encode()).hexdigest()[:12] if text else None

    def overview(self) -> list[dict]:
        order = {"listed": 0, "trial": 1, "retired": 2}
        return [{"name": name, **check} for name, check in
                sorted(self.checks().items(), key=lambda item: (order.get(item[1].get("status"), 3), item[0]))]

    # --- use ---------------------------------------------------------------------
    def record_usage(self, tasks: list[dict]) -> dict:
        """Count each finished task once, from its figure-check logs; end trials, retire checks."""
        data = self._load()
        counted, new = set(data["counted"]), 0
        for task in sorted(tasks, key=lambda t: t.get("started_at") or ""):
            if not task.get("finished") or task["task_key"] in counted:
                continue
            new += 1
            counted.add(task["task_key"])
            use = _task_use(Path(task["root"]))
            for name, check in data["checks"].items():
                seen = use.get(name)
                if check.get("status") not in LIVE or seen is None:
                    continue  # it drew no delivered figure, or the check did not run in it
                stats = check.setdefault("stats", _no_use())
                stats["tasks"] += 1
                for key in ("fired", "fixed", "trial_fired", "kept"):
                    stats[key] += seen[key]
                stats["idle"] = 0 if seen["fired"] or seen["trial_fired"] else stats["idle"] + 1
        changed = []
        for name, check in data["checks"].items():
            stats, status = check.setdefault("stats", _no_use()), check.get("status")
            if status == "trial" and stats["tasks"] >= SHADOW_TASKS:
                check["status"] = "listed"
                changed.append((name, "trial over", f"ran in {stats['tasks']} tasks"))
            elif status == "listed" and check.get("human") != "right":
                if stats["idle"] >= IDLE_TASKS:
                    reason = f"did not fire in {stats['idle']} tasks"
                elif stats["fired"] >= MIN_FIRED and stats["fixed"] < MIN_FIXED_SHARE * stats["fired"]:
                    reason = f"the agents fixed {stats['fixed']} of the {stats['fired']} faults it named"
                else:
                    continue
                check.update(status="retired", reason=reason)
                changed.append((name, "retired", reason))
        for name, change, reason in changed:
            self._log({"check": name, "change": change, "by": "rule", "reason": reason})
        if new or changed:
            data["counted"] = sorted(counted)
            self._save(data)
        return {"tasks_counted": new, "changed": [name for name, _, _ in changed]}

    def mark(self, name: str, verdict: str, *, reviewer: str) -> dict:
        """The owner's view of one check: right keeps it and ends its trial, wrong retires it."""
        if verdict not in VERDICTS:
            raise ValueError("verdict must be right or wrong.")
        data = self._load()
        if name not in data["checks"]:
            raise ValueError("Unknown check.")
        check = data["checks"][name]
        check["human"] = verdict
        if verdict == "right":
            check["status"] = "listed"
            check.pop("reason", None)
        else:
            check.update(status="retired", reason="marked wrong by the owner")
        self._save(data)
        self._log({"check": name, "change": f"marked {verdict}", "by": reviewer.strip() or "owner"})
        return check

    # --- learning ----------------------------------------------------------------
    @staticmethod
    def notes(figure_notes: list[dict], tasks: list[dict]) -> list[dict]:
        """The notes on delivered figures of known tasks, newest first, with an id each."""
        by_key = {task["task_key"]: task for task in tasks}
        chosen = sorted((note for note in figure_notes if note["task_key"] in by_key),
                        key=lambda note: note.get("noted_at") or "", reverse=True)[:MAX_NOTES_SHOWN]
        return [{**note, "id": f"N{number:02d}", "question": by_key[note["task_key"]].get("question") or "",
                 "root": by_key[note["task_key"]]["root"]} for number, note in enumerate(chosen, 1)]

    @staticmethod
    def _drawn_by(root: Path, figure: str) -> str:
        """The newest script or code run of the task that names the figure's file."""
        name = Path(figure).name
        files = [*Path(root).glob("agents/*/scratch/**/*.py"),
                 *Path(root).glob("agents/*/.runtime/executions/*/code/analysis.py"),
                 *Path(root).glob("agents/*/.runtime/executions/*/code/command.sh")]
        for path in sorted(files, key=lambda p: p.stat().st_mtime if p.exists() else 0, reverse=True):
            try:
                text = path.read_text(encoding="utf-8", errors="replace")
            except OSError:
                continue
            if name and name in text:
                if len(text) <= MAX_CODE_CHARS:
                    return text
                half = MAX_CODE_CHARS // 2
                return text[:half] + "\n# ...\n" + text[-half:]
        return ""

    @staticmethod
    def _checked(root: Path, figure: str) -> list[str]:
        """What the checks said about the figure at its last save."""
        wanted, last = Path(figure).as_posix().lstrip("./"), None
        for log in sorted(Path(root).glob("agents/*/.runtime/figure-check.jsonl")):
            try:
                lines = log.read_text(encoding="utf-8", errors="replace").splitlines()
            except OSError:
                continue
            for line in lines:
                try:
                    record = json.loads(line)
                except ValueError:
                    continue
                if str(record.get("path", "")).replace("\\", "/").endswith(wanted):
                    last = record
        return [str(problem) for problem in (last or {}).get("problems") or ()]

    def writing_prompt(self, notes: list[dict]) -> str:
        learned = [f"- {name}: {(check.get('summary') or '').strip()}"
                   for name, check in sorted(self.checks().items()) if check.get("status") in LIVE]
        sections = []
        for note in notes:
            said = self._checked(note["root"], note["figure"])
            code = self._drawn_by(note["root"], note["figure"])
            sections.append(
                f"## {note['id']} on `{note['figure']}`, by {'a person' if note['by'] == 'person' else 'a model'},"
                f" in a task on \"{' '.join(note['question'].split())[:160]}\"\n{note['text']}\n"
                f"The checks said about this figure at its last save: {'; '.join(said) if said else 'nothing'}."
                + (f"\nThe code that drew it:\n```python\n{code}\n```" if code else ""))
        return (WRITING_INSTRUCTIONS.format(max_new=MAX_PROPOSALS, imports=", ".join(sorted(IMPORTS)),
                                            max_lines=MAX_CHECK_LINES)
                + "\n# Packaged checks\n" + "\n".join(f"- {name}: {text}" for name, text in PACKAGED.items())
                + "\n\n# Learned checks\n" + ("\n".join(learned) if learned else "none yet")
                + "\n\n# Notes on delivered figures\n\n" + "\n\n".join(sections)
                + "\n\n# Your reply\nOne `### check: <name>` section per check in the form given above, or "
                "the two words: no checks\n")

    def correct_figures(self) -> list[str]:
        """Every figure drawn right that a new check must stay silent on."""
        return [*CORRECT_FIGURES, *(_correct_figure(check["test"]) for check in self.checks().values()
                                    if check.get("status") in LIVE)]

    def admit(self, raw: dict, notes: list[dict], *, reviewer: Callable[[str], str] | None = None,
              run_test: Callable[[str, str, str, list[str]], str | None] | None = None) -> dict:
        """Put one proposed check on trial, or say why not. Every gate must pass. ``run_test``
        replaces the sandboxed run (``run_check_test``)."""
        name, code, test = (str(raw.get(key) or "").strip() for key in ("name", "code", "test"))
        if not _NAME.fullmatch(name):
            raise ValueError("A check needs a lower-case name of 3 to 40 letters, digits or underscores.")
        if not code or not test:
            raise ValueError("A proposal needs its check and its test, each in a code block of its own.")
        data = self._load()
        if name in PACKAGED or name in data["checks"] or hasattr(figure_check, name):
            raise ValueError(f"The figure checks already have, or once had, {name}.")
        check_check_code(code, name=name)
        check_test_code(test)
        cited = [note for note in notes if note["id"] in set(raw.get("notes") or [])]
        if not cited:
            raise ValueError("A check names the notes it answers, by their ids.")
        by_person = any(note["by"] == "person" for note in cited)
        questions = {" ".join(note["question"].lower().split()) for note in cited}
        if not by_person and len(questions) < MIN_QUESTIONS:
            raise ValueError(f"Notes by a model must come from {MIN_QUESTIONS} or more research questions; "
                             f"these come from {len(questions)}.")
        failure = (run_test or run_check_test)(name, code, test, self.correct_figures())
        if failure:
            raise ValueError(f"Its test failed: {failure}")
        if reviewer is not None:
            review = _verdict(reviewer, REVIEW_INSTRUCTIONS.format(
                notes="\n".join(f"- {note['text']}" for note in cited), code=code, test=test))
            if review.get("verdict") != "accept":
                raise ValueError(f"The reviewer refused it: {str(review.get('reason') or '')[:300]}")
        tree = ast.parse(code).body[0]
        check = {"status": "trial", "human": None, "code": code, "test": test,
                 "summary": (ast.get_docstring(tree) or "").split("\n\n")[0].replace("\n", " ").strip()[:300],
                 "created_at": datetime.now(UTC).isoformat(),
                 "evidence": {"notes": [note["text"][:300] for note in cited],
                              "figures": sorted({note["figure"] for note in cited}),
                              "tasks": sorted({note["task_key"] for note in cited}),
                              "questions": len(questions), "by_person": by_person},
                 "stats": _no_use()}
        data["checks"][name] = check
        self._save(data)
        self._log({"check": name, "change": "added", "by": "meta-agent",
                   "reason": str(raw.get("rationale") or "")[:600]})
        return {"name": name, **check}

    def learn(self, llm: Callable[[str], str], tasks: list[dict], figure_notes: list[dict], *,
              reviewer: Callable[[str], str] | None = None,
              run_test: Callable[[str, str, str, list[str]], str | None] | None = None,
              force: bool = False) -> dict:
        """Ask the meta-agent for checks that answer the notes on delivered figures; put on trial
        those that pass. A refused check goes back once with the reason. The step runs when a note
        was made since the last one (or with ``force``); notes whose reply could not be read wait
        for the next update."""
        notes = self.notes(figure_notes, tasks)
        data = self._load()
        current = sorted({f"{note['task_key']}@{note.get('noted_at')}" for note in notes})
        result = {"created": [], "rejected": [], "notes": len(notes), "new_notes": len(set(current) - set(data["noted"]))}
        if not notes or (not result["new_notes"] and not force):
            return result
        created, rejected, refused, read = [], result["rejected"], [], True
        for attempt in (1, 2):
            prompt = self.writing_prompt(notes) + _refused_section(refused)
            proposals = _proposals(llm, prompt, rejected, attempt)
            if proposals is None:
                read = attempt > 1
                break
            made, refused = {check["name"] for check in created}, []
            for raw in [raw for raw in proposals if raw["name"] not in made][:MAX_PROPOSALS]:
                if len(created) >= MAX_NEW_PER_REVIEW:
                    break
                try:
                    created.append(self.admit(raw, notes, reviewer=reviewer, run_test=run_test))
                except ValueError as exc:
                    refused.append(_refusal(raw, str(exc), attempt))
            rejected += refused
            if not refused or len(created) >= MAX_NEW_PER_REVIEW:
                break
        if read:
            data = self._load()
            data["noted"] = current
            self._save(data)
        result["created"] = [check["name"] for check in created]
        return result


def _no_use() -> dict:
    return {"tasks": 0, "fired": 0, "fixed": 0, "trial_fired": 0, "kept": 0, "idle": 0}


def _verdict(reviewer: Callable[[str], str], prompt: str) -> dict:
    """The reviewer's verdict. A reply that is not the JSON asked for is asked for once more."""
    for _ in range(2):
        try:
            return parse_json_object(reviewer(prompt))
        except ValueError:
            continue
    raise ValueError("The reviewer's reply could not be read, so the check was not reviewed.")


def _refusal(raw: dict, reason: str, attempt: int) -> dict:
    """One refused proposal as the owner can read it: what was proposed, and why not."""
    return {"name": raw["name"][:60], "reason": reason, "round": attempt, "code": raw["code"][:4000],
            "test": raw["test"][:4000], "notes": [item[:10] for item in raw["notes"]][:40]}


def _refused_section(refused: list[dict]) -> str:
    """What the meta-agent is told about the checks a gate refused, to correct them once."""
    if not refused:
        return ""
    return REVISION_INSTRUCTIONS + "".join(
        f"\n### check: {r['name']}\nrefused: {r['reason']}\nnotes: {', '.join(r['notes'])}\n"
        f"```python\n{r['code']}\n```\n```python\n{r['test']}\n```\n" for r in refused)


def _proposals(llm: Callable[[str], str], prompt: str, rejected: list[dict], attempt: int) -> list[dict] | None:
    """What one round proposes; None when the reply could not be read. Such a reply is asked for
    once more, and the start of each is kept so that the owner can see what came back."""
    for _ in range(2):
        reply = llm(prompt)
        try:
            return read_proposals(reply)
        except ValueError as exc:
            rejected.append({"name": "", "reason": f"The meta-agent's reply could not be read: {exc}",
                             "round": attempt, "reply": reply[:REPLY_KEPT]})
    return None


__all__ = ["CORRECT_FIGURES", "IDLE_TASKS", "PACKAGED", "SHADOW_TASKS", "CheckBook", "check_check_code",
           "check_test_code", "read_proposals", "run_check_test"]
