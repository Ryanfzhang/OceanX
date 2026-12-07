"""`ocean research ...`: labels, the learned library, cleanup and paired policy experiments.

Every command here is run by a human. Nothing in this module runs inside a research
task, and none of it is available to research agents as a tool.
"""
from __future__ import annotations

import json
from pathlib import Path

import typer

research_app = typer.Typer(help="Research-tree labels, lessons, tools and policy experiments.",
                           no_args_is_help=True)


def _echo(value) -> None:
    typer.echo(json.dumps(value, ensure_ascii=False, indent=2, default=str))


def _tree(path: Path):
    from oceanx.research.tree import ResearchTree
    path = path.expanduser().with_suffix(".json")
    if not path.with_suffix(".sqlite3").exists() and not path.exists():
        raise typer.BadParameter(f"No research tree at {path}.")
    return ResearchTree(path)


def _project(project: Path):
    from oceanx.research.review import ProjectResearch
    from oceanx.storage import OceanPaths
    return ProjectResearch(OceanPaths.for_project(project.expanduser()))


@research_app.command("show")
def show(tree: Path = typer.Option(..., "--tree", help="research_tree.json or .sqlite3")) -> None:
    """Print the full tree with outcomes and labels."""
    from oceanx.research.tree_view import render_full
    handle = _tree(tree)
    typer.echo(render_full(handle.document(), include_history=True))
    _echo({"outcomes": handle.store.outcomes(), "labels": handle.store.labels()})


@research_app.command("label")
def label(
    tree: Path = typer.Option(..., "--tree"),
    node: str = typer.Option(..., "--node"),
    value: str = typer.Option(..., "--label", help="decision-changing | "
                              "informative-but-not-decisive | misleading-or-wasteful"),
    labeler: str = typer.Option(..., "--labeler"),
    note: str | None = typer.Option(None, "--note"),
) -> None:
    """Record a human label for one node (append-only)."""
    try:
        _tree(tree).label(node, value, labeler=labeler, note=note)
    except ValueError as exc:
        raise typer.BadParameter(str(exc)) from exc
    typer.echo(f"labelled {node}: {value}")


@research_app.command("judge-labels")
def judge(tree: Path = typer.Option(..., "--tree"),
          model_role: str = typer.Option("meta", "--model-role")) -> None:
    """Leave-one-out labels from the meta model for executed nodes without a human label."""
    from oceanx.research.labels import judge_labels
    from oceanx.research.llm import default_llm
    handle = _tree(tree)
    report = handle.path.with_name("report.md")
    _echo(judge_labels(handle, default_llm(model_role),
                       final_report=report.read_text(encoding="utf-8") if report.exists() else ""))


@research_app.command("judge-agreement")
def agreement(runs: list[Path] = typer.Option(..., "--runs")) -> None:
    """How often the model judge matches human labels (can it replace the owner?)."""
    from oceanx.research.labels import judge_agreement
    from oceanx.research.memory import find_stores
    _echo(judge_agreement(find_stores(runs)))


@research_app.command("freeze-acceptance")
def freeze_acceptance(owner: str = typer.Option(..., "--owner")) -> None:
    """Validate and hash-lock the acceptance criteria before paired runs."""
    from oceanx.research import acceptance
    try:
        _echo(acceptance.freeze(owner=owner))
    except ValueError as exc:
        raise typer.BadParameter(str(exc)) from exc


@research_app.command("pairs")
def paired_runs(
    queries: Path = typer.Option(..., "--queries", exists=True, dir_okay=False),
    output: Path = typer.Option(..., "--output"),
    policy_a: str = typer.Option(..., "--policy-a"),
    policy_b: str = typer.Option(..., "--policy-b"),
    seed: int = typer.Option(0, "--seed"),
) -> None:
    """Run held-out cases under two policies in randomised order (costs model usage)."""
    from oceanx.research.paired_runs import run_pairs_sync
    _echo(run_pairs_sync(queries, output, policy_a=policy_a, policy_b=policy_b, seed=seed))


@research_app.command("evaluate-pairs")
def evaluate_paired_runs(
    output: Path = typer.Option(..., "--output"),
    quality: Path = typer.Option(..., "--quality", exists=True,
                                 help="JSONL of {case, better: A|B|same}, one per case."),
) -> None:
    """Apply the frozen acceptance criteria to rated paired runs."""
    from oceanx.research.paired_runs import evaluate_pairs
    _echo(evaluate_pairs(output, quality_file=quality))


@research_app.command("consolidate")
def consolidate(
    project: Path = typer.Option(..., "--project", help="Project folder containing .oceanx/"),
    retention_days: int = typer.Option(30, "--retention-days", min=1),
    review: bool = typer.Option(False, "--review",
                                help="Also let the meta-agent review the lessons and learn tools."),
    force: bool = typer.Option(False, "--force", help="Review even if no task finished since the last one."),
    model_role: str = typer.Option("meta", "--model-role"),
) -> None:
    """Digest research trees and the records of tasks the single agent answered, archive raw
    records past retention and count tool calls and figure checks; with --review the final answers
    of newly finished tasks are read and the meta-agent updates the project's lessons, tools and
    figure checks (model calls)."""
    from oceanx.research.memory import find_stores, find_task_records
    llm = None
    if review:
        from oceanx.research.llm import default_llm
        llm = default_llm(model_role)
    _echo(_project(project).update(find_stores([project.expanduser()]),
                                   records=find_task_records([project.expanduser()]), llm=llm,
                                   reviewer=llm, force=force, retention_days=retention_days))


@research_app.command("library")
def library(project: Path = typer.Option(..., "--project")) -> None:
    """Show the project's lessons, tools and figure checks, with their evidence and counts."""
    _echo(_project(project).overview())


@research_app.command("tasks")
def tasks(project: Path = typer.Option(..., "--project")) -> None:
    """List the project's finished tasks, newest first, with the key `review` takes (run
    `consolidate` first to include the latest)."""
    finished = [task for task in _project(project).tasks() if task["finished"]]
    for task in sorted(finished, key=lambda t: t["started_at"] or "", reverse=True):
        typer.echo(f"{task['task_key']}  {task['started_at'] or '?'}  {' '.join(task['question'].split())[:100]}")


@research_app.command("mark")
def mark(
    project: Path = typer.Option(..., "--project"),
    kind: str = typer.Option(..., "--kind", help="lesson | tool | check"),
    item: str = typer.Option(..., "--id", help="A lesson id such as L003, or a tool or check name."),
    right: bool = typer.Option(..., "--right/--wrong"),
    reviewer: str = typer.Option(..., "--reviewer"),
) -> None:
    """The owner's view of one lesson, tool or figure check: right keeps it, wrong removes it."""
    try:
        _project(project).mark(kind, item, "right" if right else "wrong", reviewer=reviewer)
    except ValueError as exc:
        raise typer.BadParameter(str(exc)) from exc
    typer.echo(f"marked {kind} {item}: {'right' if right else 'wrong'}")


@research_app.command("review")
def review_answer(
    project: Path = typer.Option(..., "--project"),
    task: str = typer.Option(..., "--task", help="The task's key: the name of its digest file."),
    notes: Path | None = typer.Option(None, "--notes", exists=True, dir_okay=False,
                               help='JSON: {"notes": [{"aspect": "depth", "text": "...", "general": true}]}; '
                                    'a note on a delivered figure has the aspect "figures" and names it: '
                                    '"figure": "outputs/fig4.pdf"'),
    reviewer: str | None = typer.Option(None, "--reviewer"),
    show: bool = typer.Option(False, "--show", help="Print the saved review, including desktop feedback."),
    by_model: bool = typer.Option(False, "--by-model", help="The notes were written by a model, not a person."),
) -> None:
    """Record a reviewer's notes on one finished task: what its final answer lacks, gets wrong or
    overstates, and what reads wrongly in a figure it delivered. The next `consolidate --review`
    learns lessons from the first and figure checks from the second."""
    try:
        reviews = _project(project).reviews
        if show:
            if notes is not None or reviewer is not None or by_model:
                raise ValueError("Use --show on its own to read a review.")
            typer.echo(json.dumps(reviews.read(task), ensure_ascii=False, indent=2))
            return
        if notes is None or reviewer is None:
            raise ValueError("Writing a review requires --notes and --reviewer.")
        kept = reviews.record(task, json.loads(notes.read_text(encoding="utf-8")),
                                                reviewer=reviewer, by="model" if by_model else "person")
    except ValueError as exc:  # also a notes file that is not JSON
        raise typer.BadParameter(str(exc)) from exc
    typer.echo(f"kept {len(kept['notes'])} notes on {task}")


@research_app.command("critic-brief")
def critic_brief(
    project: Path = typer.Option(..., "--project"),
    task: str = typer.Option(..., "--task", help="The key of a finished task on the question."),
) -> None:
    """Print all a critic is given to write the outline for one research question: the same
    instruction for every question and every critic, and the question in full. Record what the
    critic writes with `outline`."""
    try:
        typer.echo(_project(project).reviews.critic_brief(task), nl=False)
    except ValueError as exc:
        raise typer.BadParameter(str(exc)) from exc


@research_app.command("outline")
def outline(
    project: Path = typer.Option(..., "--project"),
    task: str = typer.Option(..., "--task", help="The key of a finished task on the question."),
    text: Path = typer.Option(..., "--text", exists=True, dir_okay=False,
                              help="A text file: a few sentences of plain language, no results."),
    critic: str = typer.Option(..., "--critic", help="Who wrote it: a person or a stronger model."),
) -> None:
    """Record a critic's outline for one research question: what should be done for it and how
    to investigate it, briefly and in plain language (`critic-brief` prints what the critic is
    asked). The next `consolidate --review` compares every finished answer to the question with
    it and learns from what they did not do."""
    try:
        kept = _project(project).reviews.record_outline(
            task, text.read_text(encoding="utf-8", errors="replace"), critic=critic)
    except ValueError as exc:
        raise typer.BadParameter(str(exc)) from exc
    typer.echo(f"kept {kept['critic']}'s outline ({len(kept['text'])} characters) for the question of {task}")


@research_app.command("snapshot")
def snapshot(
    project: Path = typer.Option(..., "--project"),
    output: Path = typer.Option(..., "--output", help="New folder for the frozen lessons and tools."),
) -> None:
    """Freeze the project's lessons and tools as a folder an experiment arm can run with."""
    try:
        _echo(_project(project).snapshot(output.expanduser()))
    except ValueError as exc:
        raise typer.BadParameter(str(exc)) from exc


wiki_app = typer.Typer(help="The project wiki: add a source by hand, write waiting sources, search.",
                       no_args_is_help=True)
research_app.add_typer(wiki_app, name="wiki")


def _wiki(project: Path):
    from oceanx.storage import OceanPaths
    from oceanx.wiki import Wiki
    return Wiki.for_paths(OceanPaths.for_project(project.expanduser()))


@wiki_app.command("add")
def wiki_add(
    source: Path = typer.Argument(..., exists=True, dir_okay=False, help="A PDF, Markdown or text file."),
    project: Path = typer.Option(..., "--project"),
) -> None:
    """Put a source in the wiki's inbox; `ocean research wiki write` writes its pages."""
    wiki = _wiki(project)
    if source.suffix.lower() == ".pdf":
        queued = wiki.queue_pdf(source)
    else:
        queued = wiki.queue(kind="file", text=source.read_text(encoding="utf-8", errors="replace"),
                            title=source.stem, original=source)
    typer.echo(f"queued {source.name} as {queued}" if queued else
               f"{source.name} was not queued: it is already kept or waiting, or has too little text")


@wiki_app.command("write")
def wiki_write(
    project: Path = typer.Option(..., "--project"),
    model_role: str = typer.Option("expert", "--model-role", help="The model profile that writes the pages."),
    limit: int = typer.Option(5, "--limit", min=1, help="At most this many sources."),
) -> None:
    """Write explicitly added sources. Automatic captures wait for their request's backend upkeep."""
    from oceanx.research.llm import default_llm
    _echo(_wiki(project).ingest(default_llm(model_role), limit=limit))


@wiki_app.command("search")
def wiki_search(
    query: str = typer.Argument(...),
    project: Path = typer.Option(..., "--project"),
    limit: int = typer.Option(8, "--limit", min=1),
) -> None:
    """The pages that match a query, as a task would be shown them."""
    _echo(_wiki(project).search(query, limit=limit))


@wiki_app.command("index")
def wiki_index(project: Path = typer.Option(..., "--project")) -> None:
    """Rewrite index.md and review.md, after pages were edited, moved or deleted by hand."""
    wiki = _wiki(project)
    wiki.write_index()
    typer.echo(f"{len(wiki.pages())} pages in {wiki.root}")


__all__ = ["research_app"]
