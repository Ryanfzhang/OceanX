"""Figure checks a project learns from notes on the figures it delivered (research/checks.py): what a
check may do, the gates it passes, its trial and its use, and how it reaches an agent's Python. Runs of
2026-11-03 to 11-05 left faults in figures whose rules their agents had read, the paper's original beside
each preview; a note that named the panel when the figure was saved was acted on."""
import json
import os
import subprocess
import sys
from pathlib import Path

import matplotlib

matplotlib.use("Agg")
import pytest

from oceanx.figure_check import LOG_ENV, problems, sitecustomize
from oceanx.research.checks import (
    CORRECT_FIGURES,
    IDLE_TASKS,
    MIN_FIRED,
    SHADOW_TASKS,
    CheckBook,
    check_check_code,
    check_test_code,
    read_proposals,
    run_check_test,
)
from oceanx.research.memory import (
    TASK_RECORD,
    ResearchMemory,
    find_task_records,
    task_key,
    write_task_record,
)
from oceanx.research.reviews import Reviews

NO_LABELS = '''def no_axis_labels(figure):
    """Panels with data whose x and y axes both lack a label, so a reader cannot tell what is plotted."""
    notes = []
    for index, ax in enumerate(figure.axes):
        if getattr(ax, "_colorbar", None) is not None or not (ax.lines or ax.collections or ax.images):
            continue
        if not ax.get_xlabel().strip() and not ax.get_ylabel().strip():
            notes.append(f"{_panel(ax, index)}: neither axis has a label; label each with its variable and units")
    return notes'''

NO_LABELS_TEST = '''from matplotlib.figure import Figure

def bad():
    fig = Figure()
    fig.add_subplot().plot([0, 1, 2], [1, 3, 2])
    return fig

def good():
    fig = Figure()
    ax = fig.add_subplot()
    ax.plot([0, 1, 2], [1, 3, 2])
    ax.set_xlabel("Day")
    ax.set_ylabel("Transport (Sv)")
    return fig'''

# Fires whenever a y axis has no label: the right panel of a pair of maps sharing latitude has none.
NO_Y_LABEL = NO_LABELS.replace("def no_axis_labels", "def no_y_label").replace(
    "if not ax.get_xlabel().strip() and not ax.get_ylabel().strip():", "if not ax.get_ylabel().strip():")


def _sandbox():
    from oceanx.sandbox import get_sandbox_execution_capabilities
    capabilities = get_sandbox_execution_capabilities()
    if not capabilities.available:
        pytest.skip(capabilities.reason or "sandbox backend is unavailable")


# --- what a check may do -------------------------------------------------------------------------

def test_a_check_only_reads_the_figure_and_its_test_only_builds_figures():
    check_check_code(NO_LABELS, name="no_axis_labels")
    check_test_code(NO_LABELS_TEST)
    for refused, reason in (("figure.savefig('x')", "file"), ("figure.axes[0].set_ylabel('y')", "changes or draws"),
                            ("figure.colorbar(None)", "changes or draws"), ("open('notes.txt')", "open"),
                            ("import matplotlib.pyplot as plt", "pyplot"), ("print(notes)", "print")):
        with pytest.raises(ValueError, match=reason):
            check_check_code(NO_LABELS.replace("return notes", f"{refused}\n    return notes"), name="no_axis_labels")
    with pytest.raises(ValueError, match="file path"):
        check_check_code(NO_LABELS.replace("return notes", "return notes or ['/tmp/x']"), name="no_axis_labels")
    with pytest.raises(ValueError, match="exactly one function"):
        check_check_code(NO_LABELS + "\n\ndef other(figure):\n    return []", name="no_axis_labels")
    for signature in ("(figure, ax):", "(figure=open('x')):", "(figure) -> list:"):
        with pytest.raises(ValueError, match="one argument"):
            check_check_code(NO_LABELS.replace("(figure):", signature, 1), name="no_axis_labels")
    with pytest.raises(ValueError, match="docstring"):
        check_check_code("def no_axis_labels(figure):\n    return []", name="no_axis_labels")
    with pytest.raises(ValueError, match="bad\\(\\) and good\\(\\)"):
        check_test_code(NO_LABELS_TEST.split("def good")[0])
    with pytest.raises(ValueError, match="file"):
        check_test_code(NO_LABELS_TEST.replace("    return fig\n\ndef good", "    fig.savefig('bad')\n    return fig\n\ndef good"))


def test_a_reply_gives_each_check_its_code_its_test_and_its_notes():
    reply = (f"### check: no_axis_labels\nnotes: N01, N03\nrationale: two figures had bare axes\n"
             f"```python\n{NO_LABELS}\n```\n```python\n{NO_LABELS_TEST}\n```\n")
    [proposal] = read_proposals(reply)
    assert (proposal["name"], proposal["notes"], proposal["rationale"]) == (
        "no_axis_labels", ["N01", "N03"], "two figures had bare axes")
    assert proposal["code"] == NO_LABELS and proposal["test"] == NO_LABELS_TEST
    assert read_proposals("no checks") == []
    with pytest.raises(ValueError):
        read_proposals("I would add a check for labels.")


def test_the_correct_figures_draw_and_pass_the_packaged_checks():
    for source in CORRECT_FIGURES:
        space = {}
        exec(source, space)  # noqa: S102 - the product's own figures
        assert problems(space["figure"]()) == []


def test_a_check_runs_in_the_sandbox_on_its_figures_and_every_correct_figure():
    _sandbox()
    assert run_check_test("no_axis_labels", NO_LABELS, NO_LABELS_TEST, list(CORRECT_FIGURES)) is None
    failure = run_check_test("no_y_label", NO_Y_LABEL, NO_LABELS_TEST, list(CORRECT_FIGURES))
    assert failure and "correct figure 2" in failure
    blind = NO_LABELS.replace(
        'notes.append(f"{_panel(ax, index)}: neither axis has a label; label each with its variable and units")', "pass")
    assert "found nothing in bad()" in run_check_test("no_axis_labels", blind, NO_LABELS_TEST, [])


# --- admission, trial and use ------------------------------------------------------------------------

def _book(tmp_path) -> CheckBook:
    return CheckBook(ResearchMemory(tmp_path / "research"))


def _note(number: int, task: str, question: str, by: str = "person") -> dict:
    return {"id": f"N{number:02d}", "task_key": task, "question": question, "by": by, "figure": "outputs/fig4.pdf",
            "text": "The maps have no axis labels at all.", "root": Path("/nowhere"), "noted_at": "2026-11-10"}


def _proposal(name: str = "no_axis_labels", notes=("N01",)) -> dict:
    return {"name": name, "code": NO_LABELS.replace("no_axis_labels", name), "test": NO_LABELS_TEST,
            "notes": list(notes), "rationale": "bare axes"}


def test_a_check_is_admitted_on_a_persons_note_or_on_models_notes_from_two_questions(tmp_path):
    book, passed = _book(tmp_path), lambda *args: None
    def accept(prompt: str) -> str:
        return '{"verdict": "accept", "reason": "fine"}'
    one_question = [_note(1, "t1", "q one", "model"), _note(2, "t2", "q one", "model")]
    with pytest.raises(ValueError, match="2 or more research questions"):
        book.admit(_proposal(notes=("N01", "N02")), one_question, reviewer=accept, run_test=passed)
    with pytest.raises(ValueError, match="names the notes"):
        book.admit(_proposal(notes=("N09",)), one_question, reviewer=accept, run_test=passed)
    with pytest.raises(ValueError, match="already have"):
        book.admit(_proposal(name="no_colour_bar"), [_note(1, "t1", "q")], run_test=passed)
    with pytest.raises(ValueError, match="already have"):
        book.admit(_proposal(name="problems"), [_note(1, "t1", "q")], run_test=passed)
    with pytest.raises(ValueError, match="test failed: it found"):
        book.admit(_proposal(), [_note(1, "t1", "q")], run_test=lambda *args: "it found ['x'] in good()")
    with pytest.raises(ValueError, match="reviewer refused it: too broad"):
        book.admit(_proposal(), [_note(1, "t1", "q")], run_test=passed,
                   reviewer=lambda prompt: '{"verdict": "reject", "reason": "too broad"}')
    admitted = book.admit(_proposal(), [_note(1, "t1", "q")], reviewer=accept, run_test=passed)
    assert admitted["status"] == "trial" and admitted["evidence"]["by_person"] is True
    two = [_note(1, "t1", "q one", "model"), _note(2, "t3", "q two", "model")]
    assert book.admit(_proposal("bare_axes", ("N01", "N02")), two, run_test=passed)["evidence"]["questions"] == 2
    # A check on trial runs but is not shown; its own good() joins the figures the next check must pass.
    text = book.module_text()
    assert "('no_axis_labels', no_axis_labels, False)," in text and text.count("def ") == 2
    assert len(book.correct_figures()) == len(CORRECT_FIGURES) + 2
    assert book.version().startswith("checks@")
    assert [change["change"] for change in book.changes()] == ["added", "added"]


def _save(root: Path, agent: str, figure: str, *, ran=("no_axis_labels",), fault: str | None = None,
          shown: bool = False) -> None:
    """One save of a figure as the figure check logs it: the learned checks that ran, and ``fault``'s note."""
    log = root / "agents" / agent / ".runtime" / "figure-check.jsonl"
    log.parent.mkdir(parents=True, exist_ok=True)
    found = [{"check": fault, "problem": "axes 1: neither axis has a label", "shown": shown}] if fault else []
    with log.open("a") as stream:
        stream.write(json.dumps({"path": str(root / "agents" / agent / figure), "problems": [],
                                 "ran": list(ran), "learned": found}) + "\n")


def _tasks(tmp_path, count: int, start: int = 0) -> list[dict]:
    return [{"task_key": f"task{number:03d}", "root": tmp_path / f"task{number:03d}", "finished": True,
             "started_at": f"2026-11-{10 + number // 100:02d}T{number % 100:02d}"} for number in range(start, start + count)]


def test_a_check_on_trial_is_listed_after_it_ran_in_enough_tasks(tmp_path):
    book = _book(tmp_path)
    book.admit(_proposal(), [_note(1, "t1", "q")], run_test=lambda *args: None)
    tasks = _tasks(tmp_path, SHADOW_TASKS)
    for task in tasks[:-1]:
        _save(task["root"], "single-agent", "outputs/fig1.pdf")
    _save(tasks[-1]["root"], "single-agent", "scratch/draft.png")  # a draft is not a delivered figure
    assert book.record_usage(tasks) == {"tasks_counted": SHADOW_TASKS, "changed": []}
    _save(tasks[-1]["root"], "expert", "outputs/fig2.pdf", fault="no_axis_labels")
    assert book.record_usage(tasks) == {"tasks_counted": 0, "changed": []}  # each task is counted once
    more = _tasks(tmp_path, 1, start=SHADOW_TASKS)
    _save(more[0]["root"], "expert", "outputs/fig2.pdf", fault="no_axis_labels")
    assert book.record_usage(more)["changed"] == ["no_axis_labels"]
    check = book.checks()["no_axis_labels"]
    assert check["status"] == "listed" and check["stats"]["tasks"] == SHADOW_TASKS
    assert (check["stats"]["trial_fired"], check["stats"]["kept"]) == (1, 1)
    assert "('no_axis_labels', no_axis_labels, True)," in book.module_text()


def test_a_listed_check_is_retired_when_its_faults_stay_or_it_never_fires(tmp_path):
    book = _book(tmp_path)
    book.admit(_proposal(), [_note(1, "t1", "q")], run_test=lambda *args: None)
    book.mark("no_axis_labels", "right", reviewer="owner")  # its trial ends at once
    book.mark("no_axis_labels", "wrong", reviewer="owner")
    assert book.checks()["no_axis_labels"]["status"] == "retired"
    book.admit(_proposal("left_in"), [_note(1, "t1", "q")], run_test=lambda *args: None)
    book.admit(_proposal("fixed_well"), [_note(1, "t1", "q")], run_test=lambda *args: None)
    data = json.loads((tmp_path / "research" / "checks" / "checks.json").read_text())
    for check in data["checks"].values():
        check["status"] = "listed" if check["status"] == "trial" else check["status"]
    (tmp_path / "research" / "checks" / "checks.json").write_text(json.dumps(data))
    tasks = _tasks(tmp_path, MIN_FIRED)
    for task in tasks:
        # left_in: named and still there at the last save; fixed_well: named, then gone.
        _save(task["root"], "a", "outputs/f.pdf", ran=("left_in",), fault="left_in", shown=True)
        _save(task["root"], "b", "outputs/g.pdf", ran=("fixed_well",), fault="fixed_well", shown=True)
        _save(task["root"], "b", "outputs/g.pdf", ran=("fixed_well",))
    assert book.record_usage(tasks)["changed"] == ["left_in"]
    checks = book.checks()
    assert checks["left_in"]["reason"] == f"the agents fixed 0 of the {MIN_FIRED} faults it named"
    assert checks["fixed_well"]["status"] == "listed" and checks["fixed_well"]["stats"]["fixed"] == MIN_FIRED
    quiet = _tasks(tmp_path, IDLE_TASKS, start=100)
    for task in quiet:
        _save(task["root"], "b", "outputs/h.pdf", ran=("fixed_well",))
    assert book.record_usage(quiet)["changed"] == ["fixed_well"]
    assert book.checks()["fixed_well"]["reason"] == f"did not fire in {IDLE_TASKS} tasks"
    with pytest.raises(ValueError, match="Unknown check"):
        book.mark("nothing", "right", reviewer="owner")


# --- the notes it learns from ------------------------------------------------------------------------

def test_a_figure_note_names_its_figure_and_stays_out_of_the_lesson_review(tmp_path):
    memory = ResearchMemory(tmp_path / "research")
    record = tmp_path / "task" / "agents" / "coordinator" / TASK_RECORD
    record.parent.mkdir(parents=True)
    assert write_task_record(record, question="Draw the layers", answer="Done.", finished=True,
                             started_at="2026-11-10T01", finished_at="2026-11-10T02", requests=1)
    assert not write_task_record(record, question="Draw the layers", answer="Done.", finished=True,
                                 started_at="2026-11-10T01", finished_at="2026-11-10T02", requests=1)
    assert find_task_records([tmp_path]) == [record]
    assert memory.record_requests([record]) == {"digested": 1} and memory.record_requests([record]) == {"digested": 0}
    [digest] = memory.load_request_digests()
    assert (digest["task_key"], digest["question"], digest["finished"]) == (task_key(record), "Draw the layers", True)
    assert memory.load_digests() == []  # the lesson review reads these only
    reviews = Reviews(memory)
    with pytest.raises(ValueError, match="names the figure's file"):
        reviews.record(digest["task_key"], [{"aspect": "figures", "text": "No colour bar.", "general": True}],
                       reviewer="owner")
    reviews.record(digest["task_key"], [
        {"aspect": "figures", "text": "Eight coloured maps and no colour bar.", "general": True,
         "figure": "outputs/fig4.pdf"},
        {"aspect": "depth", "text": "The mechanism is not tested.", "general": True}], reviewer="owner")
    assert [note["aspect"] for note in reviews.all()[digest["task_key"]]["notes"]] == ["depth"]
    [note] = reviews.figure_notes()
    assert (note["figure"], note["by"], note["task_key"]) == ("outputs/fig4.pdf", "person", digest["task_key"])
    reviews.record(digest["task_key"], [{"aspect": "figures", "text": "No colour bar.", "general": True,
                                         "figure": "fig4.pdf"}], reviewer="a model", by="model")
    assert reviews.all() == {} and reviews.figure_notes()[0]["by"] == "model"


def test_the_meta_agent_reads_new_figure_notes_once_with_the_code_that_drew_them(tmp_path):
    from oceanx.research.review import ProjectResearch
    from oceanx.storage import OceanPaths
    research = ProjectResearch(OceanPaths.for_project(tmp_path / "project"))
    root = tmp_path / "project" / "tasks" / "maps"
    record = root / "agents" / "coordinator" / TASK_RECORD
    record.parent.mkdir(parents=True)
    write_task_record(record, question="Map the layers", answer="Done.", finished=True,
                      started_at="2026-11-10T01", finished_at="2026-11-10T02", requests=1)
    script = root / "agents" / "coordinator" / "scratch" / "maps.py"
    script.parent.mkdir(parents=True)
    script.write_text("fig.savefig(out / 'fig4.pdf')\n")
    _save(root, "coordinator", "outputs/fig4.pdf", ran=())
    research.update([], records=[record])
    research.reviews.record(task_key(record), [{"aspect": "figures", "text": "The axes carry no labels.",
                                                "general": True, "figure": "outputs/fig4.pdf"}], reviewer="owner")
    prompts = []

    def meta(prompt: str) -> str:
        prompts.append(prompt)
        if prompt.startswith("You review"):
            return '{"verdict": "accept", "reason": "it finds bare axes only"}'
        return f"### check: no_axis_labels\nnotes: N01\nrationale: bare axes\n```python\n{NO_LABELS}\n```\n" \
               f"```python\n{NO_LABELS_TEST}\n```\n"

    from oceanx.research import checks
    original = checks.run_check_test
    checks.run_check_test = lambda *args, **kwargs: None
    try:
        learned = research.update([], records=[record], llm=meta, reviewer=meta)
    finally:
        checks.run_check_test = original
    assert learned["checks"]["created"] == ["no_axis_labels"]
    writing = next(prompt for prompt in prompts if prompt.startswith("You maintain the figure checks"))
    assert "The axes carry no labels." in writing and "fig.savefig(out / 'fig4.pdf')" in writing
    assert "by a person" in writing and "no_colour_bar" in writing
    assert research.overview()["checks"][0]["name"] == "no_axis_labels"
    assert "checks@" in research.version()
    # Nothing new was noted: the meta-agent is not asked again.
    prompts.clear()
    assert research.update([], records=[record], llm=meta, reviewer=meta)["checks"]["created"] == []
    assert not any(prompt.startswith("You maintain the figure checks") for prompt in prompts)
    research.mark("check", "no_axis_labels", "wrong")
    assert research.checks.checks()["no_axis_labels"]["status"] == "retired"


# --- how a check reaches an agent's Python ---------------------------------------------------------

def test_a_saved_figure_meets_the_learned_checks_listed_ones_shown(tmp_path):
    book = _book(tmp_path)
    book.admit(_proposal(), [_note(1, "t1", "q")], run_test=lambda *args: None)
    book.admit(_proposal("bare_axes"), [_note(1, "t1", "q")], run_test=lambda *args: None)
    book.mark("bare_axes", "right", reviewer="owner")
    (tmp_path / "check").mkdir()
    (tmp_path / "check" / "sitecustomize.py").write_text(sitecustomize(book.module_text()), encoding="utf-8")
    code = ("import matplotlib.pyplot as plt\nfig, ax = plt.subplots()\nax.plot([0, 1], [0, 1])\n"
            f"fig.savefig({str(tmp_path / 'outputs' / 'fig.png')!r})\n")
    (tmp_path / "outputs").mkdir()
    env = {**os.environ, "PYTHONPATH": str(tmp_path / "check"), LOG_ENV: str(tmp_path / "check.jsonl"),
           "MPLBACKEND": "Agg"}
    subprocess.run([sys.executable, "-c", code], check=True, env=env, cwd=tmp_path)
    (record,) = [json.loads(line) for line in (tmp_path / "check.jsonl").read_text().splitlines()]
    assert sorted(record["ran"]) == ["bare_axes", "no_axis_labels"]
    assert {(note["check"], note["shown"]) for note in record["learned"]} == {
        ("bare_axes", True), ("no_axis_labels", False)}
    assert record["problems"] == ["axes 1: neither axis has a label; label each with its variable and units"]


@pytest.mark.asyncio
async def test_an_agents_run_reads_only_the_listed_checks_notes(tmp_path: Path, monkeypatch):
    """Through the real sandbox: the checks written beside the agent's sitecustomize run in its kernel."""
    from oceanx.backend.host import OceanBackendHost
    from oceanx.figure_check import LEARNED_FILE
    from tests.test_oceanx.test_research_library_router import _open_project

    _sandbox()
    monkeypatch.setenv("OCEAN_SANDBOX_PYTHON", sys.executable)
    book = _book(tmp_path)
    book.admit(_proposal(), [_note(1, "t1", "q")], run_test=lambda *args: None)
    book.admit(_proposal("bare_axes"), [_note(1, "t1", "q")], run_test=lambda *args: None)
    book.mark("bare_axes", "right", reviewer="owner")
    host = OceanBackendHost(tmp_path / "state", write_frame=lambda _frame: None)
    try:
        client, recorder, context = await _open_project(host, tmp_path, "ws_learned")
        await host.router.handle_payload(client, {
            "protocol_version": 2, "request_id": "req_task", "type": "task.create",
            "payload": {"title": "figures"}, "context": context})
        task_id = recorder.result("req_task")["task"]["task_id"]
        agent = host.task_workspace_projector.expert_session_root(task_id, "single-agent-x")
        learned = agent / ".runtime" / "figure-check" / LEARNED_FILE  # as graphs.build writes it
        learned.parent.mkdir(parents=True, exist_ok=True)
        learned.write_text(book.module_text(), encoding="utf-8")
        run = {"workspace_id": "ws_learned", "task_id": task_id, "agent_thread_id": "single-agent-x",
               "server_run_id": "run"}
        code = ("import os\nimport matplotlib.pyplot as plt\nfig, ax = plt.subplots()\n"
                "ax.plot([0, 1], [0, 1])\nfig.savefig(os.path.join(os.environ['OCEAN_OUTPUT_DIR'], 'fig.png'))\n")
        kernel = await host.expert_code_execution.run_python(**run, purpose="Draw", code=code)
        assert kernel.state == "succeeded", kernel.as_payload()
        assert kernel.figure_notes == (
            "outputs/fig.png: axes 1: neither axis has a label; label each with its variable and units",)
    finally:
        await host.close()


@pytest.mark.asyncio
async def test_the_backend_records_a_task_the_single_agent_answered(tmp_path: Path):
    """The learning step finds tasks by their research tree, which only the team keeps, so a task the
    single agent answered gets a short record of its own after each request."""
    from oceanx.backend.host import OceanBackendHost
    from tests.test_oceanx.test_research_library_router import _open_project

    host = OceanBackendHost(tmp_path / "state", write_frame=lambda _frame: None)
    try:
        client, recorder, context = await _open_project(host, tmp_path, "ws_records")
        for request_id in ("req_one", "req_two"):
            await host.router.handle_payload(client, {
                "protocol_version": 2, "request_id": request_id, "type": "task.create",
                "payload": {"title": request_id}, "context": context})
        answered, asked = (recorder.result(request)["task"]["task_id"] for request in ("req_one", "req_two"))
        for task_id, items in ((answered, (("user", "Redraw Fig. 4 from my data"), ("assistant", "Here it is."))),
                               (asked, (("user", "Still thinking"),))):
            for number, (role, text) in enumerate(items):
                host.store.append_task_transcript_item(task_id=task_id, item_id=f"{task_id}-{number}", role=role,
                                                       text=text, request_id=f"req_{task_id}")
        records = host.router._task_records("ws_records")
        written = {json.loads(path.read_text())["question"]: json.loads(path.read_text()) for path in records}
        assert written["Redraw Fig. 4 from my data"]["answer"] == "Here it is."
        assert written["Redraw Fig. 4 from my data"]["finished"] is True
        assert written["Still thinking"]["finished"] is False
        # A task with a research tree has its digest already.
        tree = records[0].parent / "research_tree.sqlite3"
        tree.write_bytes(b"")
        assert len(host.router._task_records("ws_records")) == 1
    finally:
        await host.close()


@pytest.mark.asyncio
async def test_building_an_agent_puts_the_projects_checks_beside_its_figure_check(tmp_path, monkeypatch):
    from types import SimpleNamespace

    from langchain_core.callbacks import BaseCallbackHandler

    from oceanx.backend.host import OceanBackendHost
    from oceanx.figure_check import LEARNED_FILE
    from oceanx.research import graphs
    from oceanx.research.routing import SINGLE_AGENT
    from tests.test_oceanx.test_deep_agent_runtime import _BoundFakeModel
    from tests.test_oceanx.test_research_library_router import _open_project

    monkeypatch.setenv("OCEAN_SANDBOX_PYTHON", sys.executable)
    host = OceanBackendHost(tmp_path / "state", write_frame=lambda _frame: None)
    try:
        client, recorder, context = await _open_project(host, tmp_path, "ws_build")
        await host.router.handle_payload(client, {
            "protocol_version": 2, "request_id": "req_task", "type": "task.create",
            "payload": {"title": "figures"}, "context": context})
        task_id = recorder.result("req_task")["task"]["task_id"]
        monkeypatch.setattr(graphs, "host", lambda: host)
        monkeypatch.setattr(graphs, "load_model_profile", lambda _: SimpleNamespace(provider="openai", base_url=None))
        monkeypatch.setattr("oceanx.research.metering.CallMeter", lambda *args, **kwargs: BaseCallbackHandler())
        monkeypatch.setattr("oceanx.deep_runtime.create_chat_model", lambda _: _BoundFakeModel(responses=[]))
        config = {"configurable": {"workspace_id": "ws_build", "workspace_path": str(tmp_path / "project"),
                                   "task_id": task_id, "thread_id": "build", "request_id": "req_build"}}
        learned = (host.task_workspace_projector.ensure_task_root(task_id) / "agents" / "coordinator"
                   / ".runtime" / "figure-check" / LEARNED_FILE)
        await graphs.build(config, SINGLE_AGENT)
        assert not learned.exists()  # a project that learned nothing runs the packaged checks only
        book = CheckBook(ResearchMemory(Path(host.paths.root) / "research"))
        book.admit(_proposal(), [_note(1, "t1", "q")], run_test=lambda *args: None)
        await graphs.build(config, SINGLE_AGENT)
        assert learned.read_text(encoding="utf-8") == book.module_text()
    finally:
        await host.close()
