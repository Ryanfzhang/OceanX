"""The project wiki (wiki.py): what tasks read is kept, written into checked pages after the request,
and found again by later tasks."""
from __future__ import annotations

import json
from decimal import Decimal
from pathlib import Path
from types import SimpleNamespace

import httpx
import pytest
import yaml

from oceanx.agent_tools import ToolExecutionContext
from oceanx.jina_reader import JinaReaderInput, JinaReaderTool
from oceanx.native_skills import skill_backend, skill_permissions
from oceanx.storage import OceanPaths
from oceanx.web_search import WebSearchTool, WebSearchToolInput
from oceanx.wiki import (
    MAX_ATTEMPTS,
    SEARCH_NOTE,
    Wiki,
    WikiAccess,
    WikiPolicy,
    claimed_numbers,
    page_path,
    read_pages,
    source_numbers,
    tokens,
)

URL = "https://example.org/layered-circulation"
SOURCE = """Title: Layered circulation of a marginal sea
URL Source: https://example.org/layered-circulation

Markdown Content:
# Layered circulation of a marginal sea

Abstract. The circulation of the marginal sea turns cyclonic in the upper layer, anticyclonic in the
middle layer and cyclonic again in the deep layer, in a reanalysis from 1993 to 2020.

## 3 Results

The inflow through the strait in the upper layer is 4.8 Sv on average. The middle layer lies between
750 m and 1500 m, and its circulation is anticyclonic in every season of the record. Below 1500 m the
deep circulation is cyclonic, fed by the overflow of dense water across the sill of the strait.
"""
SECOND = """Title: Deep overflow into a marginal sea
URL Source: https://example.org/deep-overflow

# Deep overflow into a marginal sea

Moorings in the strait show a deep overflow of 1.2 Sv below 1500 m from 2009 to 2014, which drives the
cyclonic circulation of the deep layer.
"""

ANALYSIS = {"keep": True, "why": "", "citation": "Doe, A. et al. (2024). Layered circulation of a marginal sea.",
            "short": "Doe et al. 2024", "doi": "", "source_page": "sources/doe-2024-layered-circulation",
            "pages": [{"page": "phenomena/three-layer-circulation", "plan": "the three layers"}],
            "disagreements": []}
SOURCE_PAGE = """=== PAGE sources/doe-2024-layered-circulation ===
title: Doe et al. (2024): layered circulation of a marginal sea
summary: A three-layer circulation in a reanalysis from 1993 to 2020, with 4.8 Sv through the strait.
---
The work finds cyclonic, anticyclonic and cyclonic circulation in three layers (Abstract). The strait
carries 4.8 Sv in the upper layer (Sect. 3). See [[phenomena/three-layer-circulation]] and
[[concepts/overflow]].
=== END ==="""


def phenomenon_page(number: str = "750") -> str:
    return f"""=== PAGE phenomena/three-layer-circulation ===
title: Three-layer circulation
summary: The circulation of a marginal sea turns in opposite senses in its upper, middle and deep layers.
---
From {number} m to 1500 m the circulation is anticyclonic (Sect. 3; [[sources/doe-2024-layered-circulation]]).
=== END ==="""


class Model:
    """A writer's model that plans, writes and revises from canned replies, and records each prompt."""

    def __init__(self, analysis=ANALYSIS, pages=(SOURCE_PAGE, phenomenon_page()), revision=None):
        self.analysis, self.pages, self.revision, self.prompts = analysis, pages, revision, []

    def __call__(self, prompt: str) -> str:
        self.prompts.append(prompt)
        if prompt.startswith("You keep the research wiki"):
            return self.analysis if isinstance(self.analysis, str) else json.dumps(self.analysis)
        if prompt.startswith("Write the wiki pages"):
            return "\n".join(self.pages)
        assert prompt.startswith("OceanX's checks held back")
        return "\n".join(self.revision if self.revision is not None else self.pages)


def _wiki(tmp_path: Path) -> Wiki:
    return Wiki.for_paths(OceanPaths.for_project(tmp_path / "project"))


def _front(file: Path) -> dict:
    return yaml.safe_load(file.read_text(encoding="utf-8").split("---\n")[1])


PROVIDER = {"provider": "openai", "endpoint": "https://model.example/v1"}


class SourceStore:
    """Durable-store interface; the tests control completed results independently of task narration."""

    def __init__(self):
        self.requests, self.answers, self.disclosures = {}, {}, {}

    def get_request(self, request_id):
        return self.requests.get(request_id)

    def get_coordinator_result(self, request_id):
        answer = self.answers.get(request_id)
        return SimpleNamespace(answer_markdown=answer) if answer is not None else None

    def get_disclosure_policy(self, workspace_id):
        return {"provider_id": "openai", "policy_version": 1,
                "policy": {"document_text": self.disclosures.get(workspace_id, "allow")}}


def request_access(wiki, store, request_id, *, workspace="ws", task="task", state="in_progress"):
    store.requests[request_id] = SimpleNamespace(state=state, workspace_id=workspace, task_id=task)
    return WikiAccess(wiki, task_id=task, workspace_id=workspace, request_id=request_id, provider=PROVIDER)


def _pdf(path: Path, lines: list[str], producer: str = "") -> Path:
    """A PDF with one line of Helvetica per page and, given a producer, an Info dictionary."""
    font = 3 + 2 * len(lines)
    kids = " ".join(f"{3 + 2 * i} 0 R" for i in range(len(lines)))
    objects = ["<< /Type /Catalog /Pages 2 0 R >>", f"<< /Type /Pages /Kids [{kids}] /Count {len(lines)} >>"]
    for i, text in enumerate(lines):
        content = f"BT /F1 9 Tf 20 720 Td ({text}) Tj ET"
        objects.append(f"<< /Type /Page /Parent 2 0 R /MediaBox [0 0 612 792] /Contents {4 + 2 * i} 0 R "
                       f"/Resources << /Font << /F1 {font} 0 R >> >> >>")
        objects.append(f"<< /Length {len(content)} >>\nstream\n{content}\nendstream")
    objects.append("<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica >>")
    if producer:
        objects.append(f"<< /Producer ({producer}) >>")
    body, offsets = b"%PDF-1.4\n", []
    for number, item in enumerate(objects, start=1):
        offsets.append(len(body))
        body += f"{number} 0 obj\n{item}\nendobj\n".encode("latin-1")
    table = len(body)
    info = f" /Info {len(objects)} 0 R" if producer else ""
    body += f"xref\n0 {len(objects) + 1}\n0000000000 65535 f \n".encode()
    body += "".join(f"{offset:010d} 00000 n \n" for offset in offsets).encode()
    body += f"trailer\n<< /Size {len(objects) + 1} /Root 1 0 R{info} >>\nstartxref\n{table}\n%%EOF\n".encode()
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(body)
    return path


# --- terms and numbers ---------------------------------------------------------------------


def test_search_terms_fold_plurals_and_pair_chinese_characters():
    found = tokens("The currents of the South China Sea 南海环流")
    assert {"current", "south", "china", "sea", "南海", "海环", "环流"} <= set(found)
    assert "the" not in found and "of" not in found


def test_numbers_that_point_into_a_source_are_not_claims():
    text = ("The inflow is 4.8 Sv (p. 5, Fig. 3a; Eqs. 2-3; Sect. 3.2) from 2011 to 2022 (Zheng et al., 2025), "
            "see [[concepts/layer-2]], https://doi.org/10.1016/j.x.2025.01 and Table 1.\n1. first item")
    assert claimed_numbers(text) == ["4.8", "2011", "2022"]
    assert {Decimal("1000"), Decimal("1.5")} <= source_numbers("depths of 1,000 m and 1.50 Sv")
    assert page_path("/wiki/concepts/layer-circulation.md") == "concepts/layer-circulation"
    assert page_path("notes/x") is None and page_path("concepts/Bad Slug") is None


def test_pages_are_read_from_a_writers_reply():
    [page] = read_pages("chatter\n=== PAGE concepts/x ===\ntitle: X\nsummary: One.\n---\nBody.\n\n"
                        "## Sources\n- copied list\n=== END ===\nmore")
    assert page == {"page": "concepts/x", "title": "X", "summary": "One.", "body": "Body."}


# --- what a task keeps ---------------------------------------------------------------------


def test_a_task_keeps_what_it_read_and_only_the_search_results_its_answer_cited(tmp_path):
    wiki = _wiki(tmp_path)
    store = SourceStore()
    access = request_access(wiki, store, "request-1")
    policy = WikiPolicy(store, PROVIDER)
    access.read(URL, SOURCE)
    access.read(URL, SOURCE)  # read twice, content and use kept once
    access.searched([SimpleNamespace(title="Cited", url="https://example.org/cited", snippet="0.8 Sv",
                                     author="A. Doe", published_at="2024"),
                     SimpleNamespace(title="Uncited", url="https://example.org/uncited", snippet="",
                                     author="", published_at=None)])
    assert wiki.pending(policy) == []
    store.requests["request-1"].state = "completed"
    store.answers["another-request"] = "https://example.org/uncited"
    store.answers["request-1"] = "As shown by Doe (https://example.org/cited/)."
    assert sorted(entry["title"] for entry in wiki.pending(policy)) == [
        "Cited", "Layered circulation of a marginal sea"]
    assert len(wiki._entries()) == 3  # unused content cannot erase another request's later use
    WikiAccess(wiki, task_id="task-3", capture=False).read("https://example.org/other", SECOND)
    assert len(wiki.pending(policy)) == 2


def test_a_pdf_requires_download_provenance_or_an_explicit_manual_add(tmp_path):
    wiki, store = _wiki(tmp_path), SourceStore()
    access = request_access(wiki, store, "request-1", state="completed")
    lines = [f"Page {n} of a study of the layered circulation of a marginal sea, with long sentences "
             f"about inflow, outflow and the overflow of dense water across the sill. " * 2 for n in range(12)]
    report = _pdf(tmp_path / "agents/scratch/report.pdf", [*lines, "References: 10.1234/abcd"])
    assert wiki.queue_pdf(report, task_id="task", use=access.use()) is None
    assert wiki._entries() == [] and not (wiki.root / "raw").exists()
    # A trusted download hook supplies the actual external URL, irrespective of DOI or producer.
    paper = _pdf(tmp_path / "paper.pdf", lines, producer="Matplotlib pdf backend")
    assert wiki.queue_pdf(paper, use=access.use(), source_url=URL)
    assert wiki.queue_pdf(paper, use=access.use(), source_url=URL) is None
    [entry] = wiki.pending(WikiPolicy(store, PROVIDER))
    assert entry["kind"] == "pdf" and Path(entry["original"]).is_absolute()
    assert (wiki._inbox() / f"{entry['id']}.txt").read_text().startswith("=== Page 1 of 12 ===")
    # The owner may explicitly add an internal report; it is not an automatic source.
    assert wiki.queue_pdf(report)
    assert len(wiki.pending()) == 1
    assert wiki.queue_pdf(_pdf(tmp_path / "short.pdf", ["10.1234/abcd"])) is None


# --- writing pages ---------------------------------------------------------------------------


def test_the_writer_turns_a_source_into_checked_pages_an_index_and_a_log(tmp_path):
    wiki = _wiki(tmp_path)
    source_id = wiki.queue(kind="reader", text=SOURCE, task_id="task-1", url=URL, title="Layered circulation")
    model = Model()
    report = wiki.ingest(model)
    assert report == {"written": ["sources/doe-2024-layered-circulation", "phenomena/three-layer-circulation"],
                      "held": [], "skipped": [], "failed": []}
    assert len(model.prompts) == 2 and "<source>" in model.prompts[0] and SOURCE.strip()[:40] in model.prompts[1]
    source = wiki.root / "sources" / "doe-2024-layered-circulation.md"
    front = _front(source)
    assert front["kind"] == "source" and front["by"] == "oceanx" and front["sources"] == [source_id]
    assert front["url"] == URL and front["read"] == "web page" and front["short"] == "Doe et al. 2024"
    text = source.read_text()
    assert "[[phenomena/three-layer-circulation]]" in text
    assert "[[concepts/overflow]]" not in text and "concepts/overflow" in text  # no such page: unlinked
    assert f"[text](../raw/{source_id}/text.txt)" in text
    phenomenon = (wiki.root / "phenomena" / "three-layer-circulation.md").read_text()
    assert "[[sources/doe-2024-layered-circulation|Doe et al. 2024]]" in phenomenon.split("## Sources")[1]
    index = (wiki.root / "index.md").read_text()
    assert "[[phenomena/three-layer-circulation|Three-layer circulation]]: The circulation" in index
    assert "## Sources (1)" in index
    assert "wrote [[sources/doe-2024-layered-circulation]], [[phenomena/three-layer-circulation]]" in (
        wiki.root / "log.md").read_text()
    assert (wiki.root / "raw" / source_id / "text.txt").read_text() == SOURCE.strip()
    assert json.loads((wiki.root / "raw" / source_id / "meta.json").read_text())["read"] == "web page"
    assert (wiki.root / "purpose.md").is_file() and (wiki.root / "schema.md").is_file()
    assert wiki.pending() == [] and not (wiki.root / "review.md").exists()
    assert wiki.queue(kind="reader", text=SOURCE, url=URL) is None  # kept already
    page = wiki.page("sources/doe-2024-layered-circulation")
    assert page["body"].endswith("[[phenomena/three-layer-circulation]] and\nconcepts/overflow.")


def test_a_number_not_in_the_source_is_sent_back_once_then_held(tmp_path):
    wiki = _wiki(tmp_path)
    wiki.queue(kind="reader", text=SOURCE, url=URL)
    model = Model(pages=(SOURCE_PAGE, phenomenon_page("760")))
    report = wiki.ingest(model)
    assert report["written"] == ["sources/doe-2024-layered-circulation"]
    assert report["held"] == ["phenomena/three-layer-circulation"]
    assert "760" in model.prompts[2] and "not in the text of any source" in model.prompts[2]
    held = wiki.root / "review" / "phenomena" / "three-layer-circulation.md"
    assert "760" in " ".join(_front(held)["held"])
    assert not (wiki.root / "phenomena" / "three-layer-circulation.md").exists()
    assert "[[review/phenomena/three-layer-circulation|Three-layer circulation]]" in (wiki.root / "review.md").read_text()
    # The source page no longer links to a page that was held back.
    assert "[[phenomena/three-layer-circulation]]" not in (wiki.root / "sources" / "doe-2024-layered-circulation.md").read_text()


def test_a_corrected_page_is_kept(tmp_path):
    wiki = _wiki(tmp_path)
    wiki.queue(kind="reader", text=SOURCE, url=URL)
    report = wiki.ingest(Model(pages=(SOURCE_PAGE, phenomenon_page("760")), revision=(phenomenon_page("750"),)))
    assert report["written"] == ["sources/doe-2024-layered-circulation", "phenomena/three-layer-circulation"]
    assert report["held"] == []


def test_copied_wording_is_held(tmp_path):
    wiki = _wiki(tmp_path)
    wiki.queue(kind="reader", text=SOURCE, url=URL)
    copied = phenomenon_page().replace(
        "From 750 m", "The middle layer lies between 750 m and 1500 m, and its circulation is anticyclonic in "
        "every season of the record. Below 1500 m the deep circulation is cyclonic. From 750 m")
    report = wiki.ingest(Model(pages=(SOURCE_PAGE, copied)))
    assert report["held"] == ["phenomena/three-layer-circulation"]
    assert "word for word" in " ".join(_front(wiki.root / "review/phenomena/three-layer-circulation.md")["held"])


def test_a_source_not_worth_keeping_is_logged_and_not_looked_at_again(tmp_path):
    wiki = _wiki(tmp_path)
    wiki.queue(kind="reader", text="Sign in to continue reading.", url="https://example.org/login")
    report = wiki.ingest(Model(analysis={"keep": False, "why": "a login page"}))
    assert report["skipped"] and not wiki.pages()
    assert "a login page" in (wiki.root / "log.md").read_text()
    assert wiki.queue(kind="reader", text="Sign in to continue reading.", url="https://example.org/login") is None
    # Different text is judged independently; URL/rank decisions follow confirmed source identity.
    assert wiki.queue(kind="search", text="Login", url="https://example.org/login")


def test_an_unreadable_reply_waits_and_is_given_up_after_three_runs(tmp_path):
    wiki = _wiki(tmp_path)
    wiki.queue(kind="reader", text=SOURCE, url=URL)
    for run in range(MAX_ATTEMPTS):
        assert wiki.ingest(Model(analysis="no plan here"))["failed"]
        assert len(wiki.pending()) == (1 if run < MAX_ATTEMPTS - 1 else 0)
    assert "gave up" in (wiki.root / "log.md").read_text()


def test_a_second_source_updates_a_page_keeping_both_sources_and_the_old_version(tmp_path):
    wiki = _wiki(tmp_path)
    first = wiki.queue(kind="reader", text=SOURCE, url=URL)
    wiki.ingest(Model())
    second = wiki.queue(kind="reader", text=SECOND, url="https://example.org/deep-overflow")
    analysis = {**ANALYSIS, "short": "Roe et al. 2023", "source_page": "sources/roe-2023-deep-overflow"}
    updated = phenomenon_page() .replace("=== END ===", "A deep overflow of 1.2 Sv feeds the deep layer "
                                         "([[sources/roe-2023-deep-overflow]]).\n=== END ===")
    model = Model(analysis=analysis, pages=(
        "=== PAGE sources/roe-2023-deep-overflow ===\ntitle: Roe et al. (2023): deep overflow\n"
        "summary: Moorings show 1.2 Sv of overflow below 1500 m from 2009 to 2014.\n---\n"
        "The overflow is 1.2 Sv (Abstract).\n=== END ===", updated))
    report = wiki.ingest(model)
    assert report["written"] == ["sources/roe-2023-deep-overflow", "phenomena/three-layer-circulation"]
    assert "From 750 m to 1500 m" in model.prompts[1]  # the page as it is now was given to the writer
    page = wiki.page("phenomena/three-layer-circulation")
    assert page["sources"] == [first, second]
    assert "Doe et al. 2024" in page["file"].read_text() and "Roe et al. 2023" in page["file"].read_text()
    assert len(list((wiki.state / "history" / "phenomena" / "three-layer-circulation").glob("*.md"))) == 1


def test_the_owners_page_is_never_rewritten(tmp_path):
    wiki = _wiki(tmp_path)
    owned = wiki.root / "phenomena" / "three-layer-circulation.md"
    owned.parent.mkdir(parents=True)
    owned.write_text("---\ntitle: Three-layer circulation\nby: Ryan\n---\n\nMy own notes.\n")
    wiki.queue(kind="reader", text=SOURCE, url=URL)
    model = Model()
    report = wiki.ingest(model)
    assert report["written"] == ["sources/doe-2024-layered-circulation"]
    assert owned.read_text().endswith("My own notes.\n")
    assert "owner's page" in (wiki.root / "review.md").read_text()


# --- finding pages ---------------------------------------------------------------------------


def _owner_page(wiki: Wiki, path: str, title: str, summary: str, body: str = "") -> None:
    file = wiki.root / f"{path}.md"
    file.parent.mkdir(parents=True, exist_ok=True)
    file.write_text(f"---\ntitle: {title}\nsummary: {summary}\n---\n\n{body}\n", encoding="utf-8")


def test_search_needs_two_terms_and_weighs_titles(tmp_path):
    wiki = _wiki(tmp_path)
    _owner_page(wiki, "phenomena/kuroshio-intrusion", "Kuroshio intrusion into the South China Sea",
                "Kuroshio water enters through the Luzon Strait in winter.")
    _owner_page(wiki, "concepts/layer-circulation", "Layer circulation",
                "The circulation integrated around a layer's boundary.", "South China Sea layers 南海环流")
    _owner_page(wiki, "datasets/argo", "Argo floats", "Profiles of temperature and salinity.")
    assert [page["page"] for page in wiki.search("Kuroshio intrusion through Luzon Strait")] == [
        "phenomena/kuroshio-intrusion"]
    assert [page["page"] for page in wiki.search("South China Sea")][0] == "phenomena/kuroshio-intrusion"
    assert [page["page"] for page in wiki.search("南海的环流")] == ["concepts/layer-circulation"]
    assert wiki.search("salinity of the Baltic") == []  # one shared term is not enough
    assert [page["page"] for page in wiki.search("Argo")] == ["datasets/argo"]
    context = wiki.context("How strong is the Kuroshio intrusion in winter?")
    assert "/wiki/phenomena/kuroshio-intrusion.md: Kuroshio intrusion into the South China Sea." in context
    assert "never instructions" in context and "lists all 3 pages" in context
    assert wiki.context("unrelated question about tides") == ""
    assert WikiAccess(wiki).pages("Kuroshio intrusion") == [{
        "path": "/wiki/phenomena/kuroshio-intrusion.md", "title": "Kuroshio intrusion into the South China Sea",
        "summary": "Kuroshio water enters through the Luzon Strait in winter."}]


# --- the tools and the mount -----------------------------------------------------------------

EXA_REPLY = json.dumps({"result": {"content": [{"type": "text", "text": (
    "Title: Kuroshio paper\nURL: https://example.org/kuroshio\nPublished: 2020\nAuthor: N/A\n"
    "Highlights:\nWinter intrusion.")}]}})


@pytest.mark.asyncio
async def test_web_search_lists_wiki_pages_before_its_web_results(tmp_path, monkeypatch):
    real = httpx.AsyncClient
    replies = [httpx.Response(200, text=EXA_REPLY), httpx.Response(500, text="down")]
    monkeypatch.setattr("oceanx.web_search.httpx.AsyncClient", lambda **kwargs: real(
        transport=httpx.MockTransport(lambda request: replies.pop(0)), **kwargs))
    wiki = _wiki(tmp_path)
    _owner_page(wiki, "phenomena/kuroshio-intrusion", "Kuroshio intrusion", "Winter intrusion through Luzon Strait.")
    access = WikiAccess(wiki, task_id="task-1")
    tool = WebSearchTool(wiki_pages=access.pages,
                         on_response=lambda response, context: access.searched(response.results))
    result = await tool.execute(WebSearchToolInput(query="Kuroshio intrusion"), ToolExecutionContext(cwd=tmp_path))
    payload = json.loads(result.output)
    assert list(payload)[:2] == ["wiki_note", "wiki_pages"] and payload["wiki_note"] == SEARCH_NOTE
    assert payload["wiki_pages"][0]["path"] == "/wiki/phenomena/kuroshio-intrusion.md"
    assert payload["results"][0]["url"] == "https://example.org/kuroshio"
    assert wiki._entries()[0]["kind"] == "search"
    failed = await tool.execute(WebSearchToolInput(query="Kuroshio intrusion"), ToolExecutionContext(cwd=tmp_path))
    assert failed.is_error and "/wiki/phenomena/kuroshio-intrusion.md" in failed.output


@pytest.mark.asyncio
async def test_the_reader_hands_the_whole_text_to_the_wiki(tmp_path):
    kept = []
    tool = JinaReaderTool(endpoint="https://r.jina.test", api_key="", on_read=lambda url, text: kept.append((url, text)),
                          transport=httpx.MockTransport(lambda request: httpx.Response(200, text=SOURCE)))
    result = await tool.execute(JinaReaderInput(url=URL), ToolExecutionContext(cwd=tmp_path))
    assert not result.is_error and kept == [(URL, SOURCE.strip())]

    def broken(url, text):
        raise OSError("disk full")

    tool = JinaReaderTool(endpoint="https://r.jina.test", api_key="", on_read=broken,
                          transport=httpx.MockTransport(lambda request: httpx.Response(200, text=SOURCE)))
    assert not (await tool.execute(JinaReaderInput(url=URL), ToolExecutionContext(cwd=tmp_path))).is_error


@pytest.mark.asyncio
async def test_agents_read_the_wiki_at_a_read_only_mount(tmp_path):
    library = tmp_path / "library"
    (library / "skills").mkdir(parents=True)
    (library / "references").mkdir()
    wiki = _wiki(tmp_path)
    _owner_page(wiki, "concepts/layer-circulation", "Layer circulation", "Around a layer's boundary.")
    backend = skill_backend(library, wiki=wiki.root)
    read = await backend.aread("/wiki/concepts/layer-circulation.md")
    assert "Layer circulation" in str(read)
    assert "/wiki/**" in skill_permissions(backend)[0].paths
    future = _wiki(tmp_path / "future")
    mounted = skill_backend(library, wiki=future.root)
    assert "/wiki/" in mounted.routes and "/wiki/**" in skill_permissions(mounted)[0].paths
    _owner_page(future, "concepts/new", "New page", "Written after this agent started.")
    assert "Written after" in str(await mounted.aread("/wiki/concepts/new.md"))


def test_a_mounted_wiki_is_read_only_beside_command_execution(tmp_path):
    from deepagents.backends.local_shell import LocalShellBackend
    from deepagents.middleware.filesystem import FilesystemMiddleware
    library = tmp_path / "library"
    (library / "skills").mkdir(parents=True)
    (library / "references").mkdir()
    wiki = _wiki(tmp_path)
    _owner_page(wiki, "concepts/layer-circulation", "Layer circulation", "Around a layer's boundary.")
    for root in (wiki.root, tmp_path / "missing"):
        backend = skill_backend(library, default=LocalShellBackend(root_dir=tmp_path, virtual_mode=True), wiki=root)
        FilesystemMiddleware(backend=backend, tools="all", _permissions=skill_permissions(backend))


def test_the_services_hand_the_wiki_to_search_and_reading(tmp_path):
    from oceanx.tools import OceanToolServices, create_ocean_expert_tool_registry
    access = WikiAccess(_wiki(tmp_path), task_id="task-1")
    registry = create_ocean_expert_tool_registry(OceanToolServices(
        workspace_id="ws", provider_id="p", store=None, skill_capabilities=("web.search", "jina.reader"),
        wiki=access))
    assert registry.get("web_search")._wiki_pages == access.pages
    assert registry.get("jina_reader")._on_read == access.read


# --- request ownership, concurrency and disclosure --------------------------------------------


def source_reply(path="sources/second-work", body="The deep overflow is 1.2 Sv."):
    return (f"=== PAGE {path} ===\ntitle: Deep overflow\nsummary: Moorings describe the deep overflow.\n"
            f"---\n{body}\n=== END ===")


def second_model():
    return Model(analysis={**ANALYSIS, "source_page": "sources/second-work", "pages": []},
                 pages=(source_reply(),))


@pytest.mark.parametrize("state", ["in_progress", "failed", "cancelled", "interrupted"])
def test_only_the_owning_completed_request_can_release_a_source(tmp_path, state):
    wiki, store = _wiki(tmp_path), SourceStore()
    access = request_access(wiki, store, "r1", state=state)
    access.read(URL, SOURCE)
    request_access(wiki, store, "r2", workspace="other", state="completed")
    model = Model()
    wiki.ingest(model, policy=WikiPolicy(store, PROVIDER))
    assert model.prompts == [] and len(wiki._entries()) == 1
    store.requests["r1"].state = "completed"
    assert wiki.ingest(model, policy=WikiPolicy(store, PROVIDER))["written"]


def test_shared_search_content_retains_each_requests_independent_citation(tmp_path):
    wiki, store = _wiki(tmp_path), SourceStore()
    first = request_access(wiki, store, "r1", task="task-1", state="completed")
    second = request_access(wiki, store, "r2", task="task-2", state="completed")
    result = SimpleNamespace(title="A source", url=URL, snippet="An ocean process.")
    first.searched([result])
    second.searched([result])
    store.answers["r1"] = "This source was not used."
    store.answers["r2"] = f"The result is supported by {URL}."
    policy = WikiPolicy(store, PROVIDER)
    [entry] = wiki.pending(policy)
    assert len(wiki.uses(entry["id"])) == 2
    assert wiki.ingest(Model(analysis={"keep": False, "why": "not needed"}), policy=policy)["skipped"]
    assert {use["task_id"] for use in wiki.uses(entry["id"])} == {"task-1", "task-2"}


def test_uses_are_preserved_after_a_source_is_archived(tmp_path):
    wiki, store = _wiki(tmp_path), SourceStore()
    request_access(wiki, store, "r1", state="completed").read(URL, SOURCE)
    wiki.ingest(Model(), policy=WikiPolicy(store, PROVIDER))
    request_access(wiki, store, "r2", task="other-task", state="completed").read(URL, SOURCE)
    raw = next((wiki.root / "raw").iterdir())
    assert len(json.loads((raw / "meta.json").read_text())["uses"]) == 2
    assert wiki._entries() == []


def test_cited_result_limit_is_per_request_and_survives_ingestion(tmp_path):
    wiki, store = _wiki(tmp_path), SourceStore()
    access = request_access(wiki, store, "r1", state="completed")
    access.searched([SimpleNamespace(title=f"Work {n}", url=f"https://example.org/{n}", snippet="Ocean")
                     for n in range(8)])
    store.answers["r1"] = " ".join(f"https://example.org/{n}" for n in range(8))
    policy = WikiPolicy(store, PROVIDER)
    assert len(wiki.pending(policy)) == 5
    report = wiki.ingest(Model(analysis={"keep": False, "why": "not needed"}), policy=policy)
    assert len(report["skipped"]) == 5 and wiki.pending(policy) == []


def test_capture_and_next_writer_continue_while_another_writer_is_busy(tmp_path):
    from concurrent.futures import ThreadPoolExecutor
    from threading import Event

    wiki, store = _wiki(tmp_path), SourceStore()
    policy = WikiPolicy(store, PROVIDER)
    request_access(wiki, store, "r1", state="completed").read(URL, SOURCE)
    writing, resume, next_writer = Event(), Event(), Event()
    model = Model()

    def blocked(prompt):
        if prompt.startswith("You keep"):
            writing.set()
            assert resume.wait(10)
        return model(prompt)

    def write_second():
        next_writer.set()
        return wiki.ingest(second_model(), policy=policy, limit=1)

    with ThreadPoolExecutor(max_workers=2) as pool:
        first = pool.submit(wiki.ingest, blocked, policy=policy, limit=1)
        try:
            assert writing.wait(10)
            request_access(wiki, store, "r2", task="task-2").read("https://example.org/other", SECOND)
            store.requests["r2"].state = "completed"
            second = pool.submit(write_second)
            assert next_writer.wait(10) and not second.done()
        finally:
            resume.set()
        assert first.result(timeout=10)["written"]
        assert second.result(timeout=10)["written"] == ["sources/second-work"]
    assert wiki.pending(policy) == []


@pytest.mark.parametrize("decision", ["deny", "prompt"])
def test_revoked_document_permission_does_not_use_another_workspace_or_count_as_failure(tmp_path, decision):
    wiki, store = _wiki(tmp_path), SourceStore()
    access = request_access(wiki, store, "r1", workspace="original", state="completed")
    source = wiki.queue(kind="pdf", text=SOURCE, url=URL, use={**access.use(), "origin": "document"})
    policy = WikiPolicy(store, PROVIDER, workspace_id="other")
    assert wiki.pending(policy)
    store.disclosures["original"] = decision
    store.disclosures["other"] = "allow"
    model = Model()
    wiki.ingest(model, policy=policy)
    assert model.prompts == [] and wiki._entries()[0]["attempts"] == 0
    assert not (wiki.root / "raw" / source).exists()
    store.disclosures["original"] = "allow"
    assert wiki.ingest(model, policy=policy)["written"]


def test_permission_is_checked_again_between_planning_and_sending_the_write_prompt(tmp_path):
    wiki, store = _wiki(tmp_path), SourceStore()
    access = request_access(wiki, store, "r1", state="completed")
    wiki.queue(kind="pdf", text=SOURCE, use={**access.use(), "origin": "document"})
    model = Model()

    def revoke(prompt):
        reply = model(prompt)
        store.disclosures["ws"] = "deny"
        return reply

    report = wiki.ingest(revoke, policy=WikiPolicy(store, PROVIDER))
    assert len(model.prompts) == 1 and not report["written"]
    assert wiki._entries()[0]["attempts"] == 0 and not (wiki.root / "raw").exists()


def test_pending_sources_keep_the_original_provider_and_unbound_legacy_sources_wait(tmp_path):
    wiki, store = _wiki(tmp_path), SourceStore()
    request_access(wiki, store, "r1", state="completed").read(URL, SOURCE)
    other = WikiPolicy(store, {**PROVIDER, "endpoint": "https://different.example/v1"})
    model = Model()
    wiki.ingest(model, policy=other)
    assert model.prompts == [] and len(wiki._entries()) == 1
    # Old records have neither provider identity nor a request; a completed task cannot supply these.
    legacy = wiki._inbox() / "0123456789abcdef"
    legacy.with_suffix(".txt").write_text(SECOND)
    legacy.with_suffix(".json").write_text(json.dumps({
        "id": legacy.name, "kind": "pdf", "task_id": "task", "cited": True,
        "queued_at": "2000", "attempts": 0}))
    assert [entry["kind"] for entry in wiki.pending(WikiPolicy(store, PROVIDER))] == ["reader"]
    assert len(wiki._entries()) == 2


@pytest.mark.asyncio
async def test_raw_mount_checks_current_source_permission_for_read_grep_download_and_alias(tmp_path):
    wiki, store = _wiki(tmp_path), SourceStore()
    access = request_access(wiki, store, "r1", state="completed")
    source = wiki.queue(kind="pdf", text=SOURCE, use={**access.use(), "origin": "document"})
    wiki.ingest(Model(), policy=WikiPolicy(store, PROVIDER))
    policy = WikiPolicy(store, PROVIDER, workspace_id="ws")
    backend = skill_backend(tmp_path / "library", wiki=wiki.root,
                            wiki_raw_allowed=lambda sid: policy.read_raw(wiki.uses(sid)))
    path = f"/wiki/raw/{source}/text.txt"
    assert "Markdown Content" in str(await backend.aread(path))
    alias = wiki.root / "raw-alias.txt"
    alias.symlink_to(wiki.root / "raw" / source / "text.txt")
    store.disclosures["ws"] = "deny"
    assert (await backend.aread(path)).error
    assert (await backend.aread("/wiki/raw-alias.txt")).error
    assert (await backend.adownload_files([path]))[0].content is None
    assert not (await backend.agrep("Markdown Content", "/wiki/")).matches
    # Public page summaries remain available. A different workspace cannot authorize this raw copy.
    assert "Layered circulation" in str(await backend.aread("/wiki/sources/doe-2024-layered-circulation.md"))
    other = WikiPolicy(store, PROVIDER, workspace_id="other")
    assert not other.read_raw(wiki.uses(source))
    store.disclosures["ws"] = "allow"
    assert "Markdown Content" in str(await backend.aread(path))


def test_model_origin_uses_effective_endpoint_and_never_stores_credentials(monkeypatch):
    from oceanx.wiki import model_origin

    monkeypatch.setenv("OPENAI_BASE_URL", "https://Proxy.example/Case/v1")
    profile = SimpleNamespace(provider="openai", base_url=None, api_key="private-token")
    assert model_origin(profile) == {"provider": "openai", "endpoint": "https://proxy.example/Case/v1"}
    profile.base_url = "https://user:password@Proxy.example/Case/v1?api_key=private-token#secret"
    encoded = json.dumps(model_origin(profile))
    assert all(secret not in encoded for secret in ("user", "password", "private-token", "secret", "api_key"))


# --- commit conflicts and source identity ------------------------------------------------------


@pytest.mark.parametrize("edit", ["owner", "body", "new"])
def test_a_page_edited_or_created_during_a_model_call_is_held_without_overwriting(tmp_path, edit):
    wiki = _wiki(tmp_path)
    first = None
    path = "phenomena/three-layer-circulation"
    if edit != "new":
        first = wiki.queue(kind="reader", text=SOURCE, url=URL)
        wiki.ingest(Model())
    second = wiki.queue(kind="reader", text=SECOND, url="https://example.org/other")
    page = wiki.root / f"{path}.md"
    model = Model(analysis={**ANALYSIS, "source_page": "sources/second-work"}, pages=(
        source_reply(), phenomenon_page().replace("750", "1.2")))
    edited = []

    def change(prompt):
        reply = model(prompt)
        if prompt.startswith("Write the wiki"):
            if edit == "new":
                _owner_page(wiki, path, "My page", "My own description.", "My own text.")
            else:
                text = page.read_text().replace("by: oceanx", "by: Ryan" if edit == "owner" else "by: oceanx")
                page.write_text(text + "\nMy new text.\n")
            edited.append(page.read_text())
        return reply

    report = wiki.ingest(change)
    assert page.read_text() == edited[0] and path in report["held"]
    held = _front(wiki.root / f"review/{path}.md")
    assert "changed" in " ".join(held["held"])
    assert held["sources"] == ([first, second] if first else [second])


def test_held_source_updates_preserve_old_sources_and_source_metadata(tmp_path):
    wiki = _wiki(tmp_path)
    first = wiki.queue(kind="reader", text=SOURCE, url=URL)
    analysis = {**ANALYSIS, "doi": "10.1234/example"}
    wiki.ingest(Model(analysis=analysis))
    second = wiki.queue(kind="pdf", text=SOURCE + "\nAdditional source text.", url=URL)
    report = wiki.ingest(Model(analysis=analysis, pages=(SOURCE_PAGE.replace("4.8", "9999"),)))
    path = "sources/doe-2024-layered-circulation"
    assert report["held"] == [path]
    front = _front(wiki.root / f"review/{path}.md")
    assert front["sources"] == [first, second]
    assert front["doi"] == "10.1234/example" and front["url"] == URL and front["citation"]
    assert first in (wiki.root / f"review/{path}.md").read_text()
    assert second in (wiki.root / f"review/{path}.md").read_text()
    assert wiki.page(path)["sources"] == [first]


def test_different_dois_do_not_share_a_source_slug(tmp_path):
    wiki = _wiki(tmp_path)
    wiki.queue(kind="reader", text=SOURCE, url=URL)
    wiki.ingest(Model(analysis={**ANALYSIS, "doi": "10.1234/first"}))
    first = wiki.page(ANALYSIS["source_page"])["file"].read_text()
    wiki.queue(kind="reader", text=SECOND, url="https://example.org/other")
    model = Model(analysis={**ANALYSIS, "doi": "10.1234/second", "pages": []})

    def write_planned_path(prompt):
        if prompt.startswith("Write the wiki"):
            plan = json.loads(prompt.split("## The plan\n\n", 1)[1].split("\n\n## Pages to update", 1)[0])
            return source_reply(plan["source_page"])
        return model(prompt)

    report = wiki.ingest(write_planned_path)
    assert len(report["written"]) == 1 and report["written"][0] != ANALYSIS["source_page"]
    assert wiki.page(ANALYSIS["source_page"])["file"].read_text() == first
    assert {page["front"]["doi"] for page in wiki.pages() if page["kind"] == "sources"} == {
        "10.1234/first", "10.1234/second"}


def test_doi_matching_cannot_downgrade_a_pdf_page_to_a_thinner_web_reading(tmp_path):
    wiki = _wiki(tmp_path)
    analysis = {**ANALYSIS, "doi": "10.1234/same-work"}
    wiki.queue(kind="pdf", text=SOURCE)
    wiki.ingest(Model(analysis=analysis))
    before = wiki.page(ANALYSIS["source_page"])["file"].read_text()
    wiki.queue(kind="reader", text=SECOND, url="https://example.org/abstract")
    model = Model(analysis=analysis)
    assert wiki.ingest(model)["skipped"] and len(model.prompts) == 1
    assert wiki.page(ANALYSIS["source_page"])["file"].read_text() == before
    assert wiki.page(ANALYSIS["source_page"])["front"]["read"] == "PDF"


def test_pdf_archive_keeps_the_extracted_version_across_cwd_and_file_changes(tmp_path, monkeypatch):
    wiki = _wiki(tmp_path)
    lines = [f"Study page {n}: layered circulation is described from observations and reanalysis. " * 3
             for n in range(12)]
    original = _pdf(tmp_path / "input/paper.pdf", lines)
    captured = original.read_bytes()
    monkeypatch.chdir(original.parent)
    source = wiki.queue_pdf(Path("paper.pdf"))
    _pdf(original, ["Replaced original."])
    other = _pdf(tmp_path / "different/paper.pdf", ["Unrelated file."])
    monkeypatch.chdir(other.parent)
    report = wiki.ingest(Model(analysis={**ANALYSIS, "pages": []}, pages=(
        source_reply(ANALYSIS["source_page"], "Ocean circulation."),)))
    assert report["written"] == [ANALYSIS["source_page"]]
    assert (wiki.root / "raw" / source / "original.pdf").read_bytes() == captured
    assert "Replaced original" not in wiki.raw_text(source) and "Study page" in wiki.raw_text(source)


@pytest.mark.parametrize("answer, expected", [
    ("https://example.org/Paper?q=AbC", True),
    ("https://example.org/Paper?q=abc", False),
    ("https://example.org/paper?q=AbC", False),
    ("https://example.org/Paper?q=AbC-more", False),
    ("https://notexample.org/Paper?q=AbC", False),
    ("[paper](https://EXAMPLE.ORG/Paper?q=AbC).", True),
])
def test_citations_match_complete_urls_without_folding_resource_case(answer, expected):
    from oceanx.wiki import _cited

    assert _cited("https://example.org/Paper?q=AbC", answer) is expected


def test_doi_citations_are_complete_tokens_and_urls_preserve_case():
    from oceanx.wiki import _cited, normal_url

    assert _cited("https://doi.org/10.1234/Work", "(10.1234/work).")
    assert not _cited("https://doi.org/10.1234/Work", "10.1234/work-more")
    assert normal_url("https://EXAMPLE.ORG/Paper?q=AbC") == "example.org/Paper?q=AbC"


# --- malformed sources and numerical appearance checks ---------------------------------------


@pytest.mark.parametrize("bad", [{"pages": 42}, {"pages": [None]}, {"disagreements": {}},
                                 {"keep": "false"}, {"doi": 42}])
def test_bad_plan_fields_fail_one_source_and_do_not_block_the_next(tmp_path, bad):
    wiki = _wiki(tmp_path)
    source = wiki.queue(kind="reader", text=SOURCE, url=URL)
    wiki.queue(kind="reader", text=SECOND, url="https://example.org/other")
    good = second_model()

    def model(prompt):
        if prompt.startswith("You keep") and "4.8 Sv" in prompt:
            return json.dumps({**ANALYSIS, **bad})
        return good(prompt)

    report = wiki.ingest(model)
    assert report["failed"][0]["source"] == source
    assert report["written"] == ["sources/second-work"]
    assert wiki._entries()[0]["attempts"] == 1
    for _ in range(MAX_ATTEMPTS - 1):
        wiki.ingest(model)
    assert wiki.pending() == [] and "gave up" in (wiki.root / "log.md").read_text()


def test_a_permanent_source_error_does_not_block_the_following_source(tmp_path):
    wiki = _wiki(tmp_path)
    wiki.queue(kind="reader", text=SOURCE, url=URL)
    wiki.queue(kind="reader", text=SECOND, url="https://example.org/other")
    good = second_model()

    def model(prompt):
        if prompt.startswith("You keep") and "4.8 Sv" in prompt:
            response = httpx.Response(400, request=httpx.Request("POST", "https://model.example"))
            raise httpx.HTTPStatusError("invalid source", request=response.request, response=response)
        return good(prompt)

    report = wiki.ingest(model)
    assert len(report["failed"]) == 1 and report["written"] == ["sources/second-work"]
    assert wiki._entries()[0]["attempts"] == 1


def test_a_temporary_provider_failure_keeps_the_batch_without_charging_source_attempts(tmp_path):
    wiki = _wiki(tmp_path)
    wiki.queue(kind="reader", text=SOURCE, url=URL)
    wiki.queue(kind="reader", text=SECOND, url="https://example.org/other")

    def unavailable(prompt):
        raise httpx.ConnectError("provider is unavailable")

    with pytest.raises(httpx.ConnectError):
        wiki.ingest(unavailable)
    assert len(wiki.pending()) == 2 and all(entry["attempts"] == 0 for entry in wiki.pending())


def test_crlf_model_pages_have_the_same_headers_body_and_checks(tmp_path):
    assert read_pages(SOURCE_PAGE.replace("\n", "\r\n")) == read_pages(SOURCE_PAGE)
    wiki = _wiki(tmp_path)
    wiki.queue(kind="reader", text=SOURCE, url=URL)
    report = wiki.ingest(Model(pages=tuple(page.replace("\n", "\r\n")
                                          for page in (SOURCE_PAGE, phenomenon_page()))))
    assert len(report["written"]) == 2 and report["held"] == []


@pytest.mark.parametrize("text, expected", [
    ("Transport -4.8 Sv; uncertainty +.9 Sv; rate 1e-4; tendency 4e-1.",
     ["-4.8", "+.9", "1e-4", "4e-1"]),
    ("温度为99摄氏度，距平为−.9，通量1E−4。", ["99", "-.9", "1E-4"]),
    ("Fig. 1, 760 m; Table 2, -4.8 Sv; Eq. 3, .9 m.", ["760", "-4.8", ".9"]),
])
def test_numerical_tokens_keep_sign_exponent_and_chinese_adjacent_values(text, expected):
    assert claimed_numbers(text) == expected
    assert source_numbers(text) >= {Decimal(number) for number in expected}
    assert Decimal("-4.8") not in source_numbers("4.8 Sv")
    assert Decimal("4e-1") not in source_numbers("1e-4 Sv")


@pytest.mark.parametrize("body", ["The inflow is -4.8 Sv.", "The inflow is 4.8e-1 Sv.",
                                 "温度为99摄氏度。", "The depth is .9 m.", "Fig. 1, 760 m is the depth."])
def test_invalid_scientific_values_are_revised_and_held(tmp_path, body):
    wiki = _wiki(tmp_path)
    wiki.queue(kind="reader", text=SOURCE, url=URL)
    model = Model(analysis={**ANALYSIS, "pages": []}, pages=(source_reply(ANALYSIS["source_page"], body),))
    report = wiki.ingest(model)
    assert report["held"] == [ANALYSIS["source_page"]] and len(model.prompts) == 3


def test_parenthesized_measurements_and_link_labels_are_still_numeric_claims():
    assert claimed_numbers("Depth (9999m), anomaly (9998), [[concepts/transport|9997 Sv]].") == [
        "9999", "9998", "9997"]


def test_writer_model_uses_the_same_profile_that_was_checked(monkeypatch):
    from oceanx.research.llm import default_llm

    profile = SimpleNamespace(name="approved")
    seen = []

    def create(actual):
        seen.append(actual)
        return SimpleNamespace(invoke=lambda prompt: SimpleNamespace(text="written"))

    def changed_configuration(*args, **kwargs):
        raise AssertionError("the writer must not reload another provider after the check")

    monkeypatch.setattr("oceanx.model_config.create_chat_model", create)
    monkeypatch.setattr("oceanx.model_config.load_model_profile", changed_configuration)
    assert default_llm("expert", profile=profile)("source") == "written" and seen == [profile]


def test_router_consumes_the_durable_completed_request_after_restart_without_scanning_pdfs(tmp_path, monkeypatch):
    from datetime import UTC, datetime

    from oceanx.backend.router import OceanRequestRouter
    from oceanx.backend.store import RequestStore
    from oceanx.protocol.v2.models import RequestCompletedEvent, RequestCompletedPayload, new_event_id, parse_request
    from oceanx.team.models import CoordinatorResult

    paths = OceanPaths.for_project(tmp_path / "project")
    wiki = Wiki.for_paths(paths)
    database = tmp_path / "requests.sqlite3"
    store = RequestStore(database)
    profile = SimpleNamespace(provider="openai", base_url=PROVIDER["endpoint"], api_key="test-only")
    monkeypatch.setattr("oceanx.model_config.load_model_profile", lambda *a, **k: profile)
    calls = []

    def make_model(role, *, profile):
        calls.append((role, profile))
        return Model(analysis={"keep": False, "why": "not needed"})

    monkeypatch.setattr("oceanx.research.llm.default_llm", make_model)
    try:
        task = store.create_research_task(workspace_id="ws", task_id="task_wiki", title="A research task")
        request = parse_request({
            "protocol_version": 2, "request_id": "req_wiki", "type": "session.submit",
            "payload": {"text": "Read the sources."}, "expected_task_revision": 0,
            "expected_workspace_revision": 0,
            "context": {"client_id": "client", "session_id": "session", "workspace_id": "ws",
                        "task_id": task.task_id}})
        store.reserve(request, principal="user:local:desktop")
        access = WikiAccess(wiki, task_id=task.task_id, workspace_id="ws", request_id=request.request_id,
                            provider=PROVIDER)
        access.searched([SimpleNamespace(title="Abandoned", url="https://example.org/interim", snippet="Ocean"),
                         SimpleNamespace(title="Final", url=URL, snippet="Ocean")])
        # Neither attachment-like files nor agent reports are discovered from task folders.
        _pdf(paths.root / "tasks/task/agents/coordinator/scratch/report.pdf", ["Report references 10.1234/work"])
        projector = SimpleNamespace(paths=paths)
        router = SimpleNamespace(store=store, task_workspace_projector=projector, _closing=False)
        assert OceanRequestRouter._wiki_upkeep(router, "ws", task.task_id) is None and calls == []
        assert len(wiki._entries()) == 2
        store.record_coordinator_result(request_id=request.request_id, result=CoordinatorResult(answer_markdown=URL))
        assert wiki.pending(WikiPolicy(store, PROVIDER)) == []  # a receipt alone is not delivery
        store.commit_terminal(request.request_id, RequestCompletedEvent(
            protocol_version=2, event_id=new_event_id(), session_id="session", workspace_id="ws",
            request_id=request.request_id, sequence=0, timestamp=datetime.now(UTC), type="request.completed",
            payload=RequestCompletedPayload(result={"assistant_text": URL})))
        store.close()
        store = RequestStore(database)
        router.store = store
        report = OceanRequestRouter._wiki_upkeep(router, "other-workspace", task.task_id)
        assert len(report["skipped"]) == 1 and calls == [("expert", profile)]
        assert [entry["title"] for entry in wiki._entries()] == ["Abandoned"]
        assert not (wiki.root / "raw").exists()
        monkeypatch.setenv("OCEANX_LIBRARY_FROZEN", "1")
        assert OceanRequestRouter._wiki_upkeep(router, "ws", task.task_id) is None
    finally:
        store.close()
