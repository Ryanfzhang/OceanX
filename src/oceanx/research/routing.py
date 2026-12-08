"""One agent works on each request first; the research team takes over the open research problems.

The single agent has the Experts' tools and the data and search Experts' skills, answers in chat and
can give independent parts of a request to helpers of its own. When a request turns out to be an
open research problem it calls hand_to_research_team, and the same server run goes on with the
Coordinator and its Experts in research mode (graphs.coordinator). On a simple request the choice
costs nothing extra: the agent makes it on the call that starts the work.
"""
from __future__ import annotations

import asyncio
import base64
import re
import time
from collections.abc import Awaitable, Callable
from pathlib import Path

from langchain.agents.middleware import AgentMiddleware, ModelCallLimitMiddleware, hook_config
from langchain_core.messages import AIMessage, HumanMessage, SystemMessage, ToolMessage
from langchain_core.tools import StructuredTool
from pydantic import BaseModel, Field

SINGLE_AGENT = "single_agent"
HELPER = "helper"
TEAM = "team"  # the Coordinator and its Experts, as the writer of a message
AGENT_TAG = "oceanx_agent"  # which of SINGLE_AGENT and TEAM wrote a message of the task's conversation
HANDOFF_TOOL = "hand_to_research_team"
HELPER_TOOL = "assign_helper"

SINGLE_AGENT_CALL_LIMIT = 200
HELPER_CALL_LIMIT = 20
MAX_HELPERS = 3  # helpers of one request that work at once
BUDGET_NOTE_CALLS = 5  # the last calls of a budget end their tool result with the calls left
# The single agent's time for one request (QuickCallBudgetMiddleware). A paper request of 2026-11-02 computed
# for 2 h 27 min without drawing a figure and was cancelled with nothing delivered: from FIGURE_MINUTES on, the
# figures the saved results allow come before more long computation, and a call after SINGLE_AGENT_MINUTES
# may only answer. Running code is never stopped.
SINGLE_AGENT_MINUTES = 120
FIGURE_MINUTES = 45

WORKFLOW_MODES = ("auto", "standard", "research")


def workflow_mode(config) -> str:
    """auto: the single agent first and the team for an open research problem (the desktop);
    standard: the single agent alone; research: the team at once (the default of headless runs)."""
    mode = config["configurable"].get("request_options", {}).get("workflow_mode", "research")
    return mode if mode in WORKFLOW_MODES else "research"


def team_config(config):
    """The run's configuration with research mode on, for the team that takes a request over."""
    c = config["configurable"]
    return {**config, "configurable": {**c, "request_options": {
        **c.get("request_options", {}), "workflow_mode": "research"}}}


HANDOFF_POLICY = f"""\
## Routing — decide before starting work

Decide from the request text alone, before reading files or data.
Route by the scientific goal. The number of steps, datasets or figures does not decide the route.

Hand open scientific questions to the research team. This includes discovering
where or when a phenomenon is strongest, how a pattern varies across regions
or seasons, what changed during an event, whether a signal is robust, which
mechanisms explain it, and whether a model captures it. The user need not ask
why or propose hypotheses. The team chooses the comparisons and checks needed
to support the conclusion. A requested map, dataset or method can be part of
that investigation. Also hand over explicit requests for deep research.

Handle the following yourself when they are the entire task:
- basic Q&A, including everyday questions, definitions and current information lookups.
  A location or time in a factual lookup does not make it an open scientific investigation.
- a prescribed calculation, plot, map or file transformation
- reproducing a paper, testing its findings or applying its method, including to different data or periods

If the user also asks for an independent scientific conclusion, hand over
the whole request. Respect explicit limits on scope.

Examples of the distinction:
- Plot monthly currents at this station → handle yourself.
- How does the circulation change across the shelf? Show it on a map → research team.
- Return the maximum of the supplied anomaly array and its coordinates → handle yourself.
- Where was the warming most pronounced during the event? → research team.

For research questions, your first and only tool call must be {HANDOFF_TOOL}, then stop.

If, while doing a task you handled yourself, the work reveals an open
research question, call {HANDOFF_TOOL} with your progress and
reusable files, then stop. Do not inspect data to decide the initial route.
"""

HELPER_POLICY = f"""\
# Helpers
{HELPER_TOOL} gives one part of the request to a helper that has your tools, skills and data but not this
conversation, and returns the helper's reply. Use helpers for parts that are independent of each other and each
need several steps, such as the same analysis for three variables or periods: call {HELPER_TOOL} several times in
one turn, and up to {MAX_HELPERS} helpers work at once. Do short or dependent work yourself. A helper starts from
nothing, so make each part complete: what to do, the data and files to use (full paths) and what to return.
"""

FIELD_MAP_RULE = """For a standalone map of one continuous field on a regular lon/lat grid,
use this complete shortcut directly, without opening the full API or figure design skill:
from oceanx.scientific_view import save_field_map
print(save_field_map(field, "map.nc", x="lon", y="lat", title=title, units=units, spacing="adaptive"))
Pass a 2-D xarray DataArray after selecting the requested time and depth. Substitute the actual
1-D coordinate names and a descriptive filename. Mask invalid cells as NaN before calling.
Use the default palette and adaptive bands unless the user specifies a scale. The helper
chooses bands from the data before plotting, retaining zeros and the full value range.
The map file contains the data. This call saves it, verifies coordinates, mask and values by
reading it back, and returns the preview path, range and valid count. Print the selected time
and depth in the same run, open that preview once and deliver. No separate file inspection.
This shortcut never applies to research, paper reproduction, verification or method transfer."""

ROUTINE_PLOT_POLICY = """
# Standalone plots and simple data requests
Only for a prescribed plot, lookup, subset or simple statistic, use the shortest verified path.
Never apply this shortcut to reproducing, testing or applying a paper, including a single panel
or a method transferred to new data. Exclude open research and mechanism questions.
Use known paths and metadata from this conversation. If missing, call ocean_resources once.
Batch any necessary discovery (matching filenames, coordinates, units) in one call. Use one
ocean_expert_run_code call to select the requested slice, check actual coordinates, units and
validity, compute the answer and save the requested output. Select a calendar day by its date,
not a guessed midnight or nearest record. Retain valid zero values. Avoid intermediate files,
extra statistics, progress narration, additional exports and helper agents for this work.
For routine figures save the final figure directly. Skip drafts and cosmetic variants.
Use one stable filename per requested figure, including corrections. Never clip data for a
colour scale. In the drawing call, check the values, axes, labels and units, then print a
short summary. Use that summary and one final preview to verify the result. Do not dump
metadata or try alternative palettes after those checks pass. Rerun only for a specific
error such as a missing layer, wrong scale or illegible labels; reuse the
computed arrays and correct the same output. Once verified, answer immediately in one or two
sentences with the requested value or figure binding. No extra tools after a successful check.
"""

BOUNDED_WORK_POLICY = """\
# Bounded work
Reproducing, testing or applying a paper's analysis is not bounded work: it is finished only when every analysis
of the paper that the data allow is done, each quantity and budget term computed as the paper defines it and
checked, and each of the paper's figures redrawn as the paper draws it, with every panel, curve and term the
data allow. A term counts as missing only after deriving it from the stored variables has failed, and nothing
the data allow is withheld or left as an offer for later; /skills/paper-reproduction/SKILL.md describes how.
For a bounded task you handle yourself, the requested output (a figure, number, table, route or file) is the finish line. Compute it
with one defensible method, verify the requested output, publish it, answer and stop. Open {saved_view} of a figure
you saved and correct errors before delivery.
Do not add unrequested sensitivity tests, extra figures or statistics, or investigations beyond the requested
objective. Checking and correcting the requested output is part of the task. State a
remaining limitation in one sentence instead of investigating it.
When a request needs data, read only the variables, region, depth and period the work needs, sliced in the read itself;
never load a whole field or water column when a slice answers it. {long_runs} Reading every n-th time step is
allowed when the timescale studied is much longer than the step, for example every fifth day of a daily record
for monthly or longer timescales; say in the answer which steps you read.
"""
# What the single agent and its helpers are told about long runs; the research team's runs stop after
# expert_execution.RESEARCH_CODE_SECONDS.
LONG_RUNS = ("Code runs until it ends, with no time limit. Split work over many files, years or regions into "
             "independent parts and run them in parallel: run one part first to check its result, its time and "
             "its memory, then start the parts as separate processes in one execute command, as many at once as "
             "the cores and free memory allow, and wait for all of them there; a process left running in the "
             "background is stopped when its command returns, and ocean_expert_run_code cannot start processes. "
             "Have each part print its progress and save its result to a file instead of repeating the same read.")

LAST_CALL = ("# Last model call\nThis is the last model call of your budget, and no tools are available on it. "
             "Answer the researcher now from what you have, and say plainly what is unfinished.")
LAST_CALL_HANDOFF = (
    "# Last model call\nThis is the last model call of your budget, and only "
    f"{HANDOFF_TOOL} is available on it. If you have answered the request, give the final answer now. "
    f"Otherwise call {HANDOFF_TOOL}, saying what you did, which saved files can be reused and what is "
    "unfinished.")
HELPER_LAST_CALL = ("# Last model call\nThis is the last model call of your budget, and no tools are "
                    "available on it. Reply now with what you found and saved, and say plainly what is "
                    "unfinished.")
PLAIN_TEXT_RETRY = "No tool can be called on this call, so reply in plain text now."


def call_budget_sentence(limit: int) -> str:
    return (f"Call budget: you have {limit} model calls for this request, and one call can run several "
            f"tools. The last {BUDGET_NOTE_CALLS} tool results show how many remain.\n")


def time_budget_sentence(minutes: int = SINGLE_AGENT_MINUTES, figures: int = FIGURE_MINUTES) -> str:
    return (f"Time: a request has {minutes} minutes, and each tool result shows the minutes used. After {figures} "
            "minutes, before you start more long computation, draw each figure of the request that your saved "
            "results allow and deliver it under OCEAN_OUTPUT_DIR under its final name, saying in your answer what "
            "is not computed yet; then go on, and redraw it when its results are complete. After "
            f"{minutes} minutes your next call can only answer, with no tools; code still running then is not "
            "stopped, so start no computation that cannot finish and be drawn before then.\n")


def _tool_name(tool) -> str | None:
    return tool.get("name") if isinstance(tool, dict) else getattr(tool, "name", None)


def _markup_only(request, response) -> bool:
    """The tool-free last call answered with tool-call markup instead of text."""
    from oceanx.research.graphs import _prose
    messages = getattr(response, "result", None)
    reply = messages[-1] if messages else response
    return not request.tools and isinstance(reply, AIMessage) and not _prose(reply)


class QuickCallBudgetMiddleware(ModelCallLimitMiddleware):
    """A fixed number of model calls: the last ones say how many remain, and the very last one may only
    answer (or, for the single agent in auto mode, hand the request over). With ``minutes`` it also keeps
    the request's time, from its first call: each tool result shows the minutes used, from ``figures``
    minutes on with the figures first, and a call after ``minutes`` may only answer. Code running then is
    not stopped; the limit acts on the model call after it."""

    def __init__(self, limit: int, *, last_call: str, last_tools: frozenset[str] = frozenset(),
                 minutes: int | None = None, figures: int | None = None,
                 clock: Callable[[], float] = time.monotonic) -> None:
        super().__init__(run_limit=limit, exit_behavior="end")
        self.last_call, self.last_tools = last_call, last_tools
        self.minutes, self.figures, self.clock = minutes, figures, clock
        self.started: float | None = None

    def _minutes_used(self) -> float | None:
        if self.minutes is None:
            return None
        now = self.clock()
        self.started = now if self.started is None else self.started
        return (now - self.started) / 60

    def _prepare(self, request):
        left = self.run_limit - int(request.state.get("run_model_call_count", 0))  # with this call
        used = self._minutes_used()
        if used is not None and used >= self.minutes:
            return _last_call(request, LAST_CALL)  # no handoff either: the team would start the work anew
        if left <= 1:
            return _last_call(request, self.last_call, self.last_tools)
        if left <= BUDGET_NOTE_CALLS:
            request = _with_note(request, f"[Budget: {left} model calls left, this one included; "
                                          "the last has no tools.]")
        if used is None:
            return request
        note = f"[Time: {int(used)} of {self.minutes} minutes used"
        if self.figures is not None and used >= self.figures:
            note += (f"; past {self.figures}, deliver each figure your saved results allow, if not done yet, "
                     "before more long computation")
        return _with_note(request, note + ".]")

    def wrap_model_call(self, request, handler):
        request = self._prepare(request)
        response = handler(request)
        if _markup_only(request, response):
            response = handler(request.override(
                messages=[*request.messages, HumanMessage(content=PLAIN_TEXT_RETRY)]))
        return response

    async def awrap_model_call(self, request, handler):
        request = self._prepare(request)
        response = await handler(request)
        if _markup_only(request, response):
            response = await handler(request.override(
                messages=[*request.messages, HumanMessage(content=PLAIN_TEXT_RETRY)]))
        return response


def _last_call(request, notice: str, tools: frozenset[str] = frozenset()):
    """The request of a last model call: only ``tools`` stay, and the instructions end with ``notice``."""
    base = request.system_message.text if request.system_message else ""
    return request.override(
        tools=[tool for tool in request.tools if _tool_name(tool) in tools],
        system_message=SystemMessage(content=f"{base}\n\n{notice}".strip()))


def _with_note(request, note: str):
    """End the last tool result of this request, never the saved conversation, with ``note``."""
    messages = list(request.messages)
    if not messages or not isinstance(messages[-1], ToolMessage):
        return request
    last = messages[-1]
    content = ([*last.content, {"type": "text", "text": note}] if isinstance(last.content, list)
               else f"{last.content}\n\n{note}")
    messages[-1] = last.model_copy(update={"content": content})
    return request.override(messages=messages)


class HandoffInput(BaseModel):
    reason: str = Field(description=(
        "One sentence shown to the researcher, in the researcher's language, saying that the research "
        "team takes this request over and why."))
    progress: str = Field(default="", description=(
        "For the research team: what you already did, which saved files or results it can reuse (full "
        "paths) and what is unfinished. Empty when you have not started."))


HANDOFF_DESCRIPTION = (
    "Hand this request to OceanX's research team (a Coordinator and Experts), which takes over at once and "
    "answers the researcher. Use this tool for research questions under 'Routing — decide before starting work'.")
HANDOFF_RECEIPT = "The research team takes this request over now."


def handed_over(messages) -> bool:
    """The tool results of the latest model turn include the handoff."""
    for message in reversed(messages):
        if not isinstance(message, ToolMessage):
            return False
        if message.name == HANDOFF_TOOL:
            return True
    return False


class HandoffMiddleware(AgentMiddleware):
    """hand_to_research_team, and the end of the single agent's run right after it."""

    def __init__(self) -> None:
        super().__init__()

        def hand_over(reason: str, progress: str = "") -> str:
            del reason, progress  # read from the call by graphs.coordinator
            return HANDOFF_RECEIPT

        async def ahand_over(reason: str, progress: str = "") -> str:
            return hand_over(reason, progress)

        self.tools = [StructuredTool.from_function(
            func=hand_over, coroutine=ahand_over, name=HANDOFF_TOOL,
            description=HANDOFF_DESCRIPTION, args_schema=HandoffInput)]

    @hook_config(can_jump_to=["end"])
    def before_model(self, state, runtime):
        return {"jump_to": "end"} if handed_over(state.get("messages") or ()) else None

    @hook_config(can_jump_to=["end"])
    async def abefore_model(self, state, runtime):
        return self.before_model(state, runtime)


def handoff_request(messages) -> dict[str, str] | None:
    """The reason and progress of the latest hand_to_research_team call among ``messages``."""
    for message in reversed(messages):
        if isinstance(message, AIMessage):
            for call in message.tool_calls:
                if call.get("name") == HANDOFF_TOOL:
                    args = call.get("args") or {}
                    return {"reason": str(args.get("reason") or "").strip(),
                            "progress": str(args.get("progress") or "").strip()}
    return None


def handoff_note(handoff: dict[str, str], folder) -> str:
    """What the Coordinator is told about a request the single agent handed over."""
    progress = handoff.get("progress") or ""
    return ("\n# Handed over by the single agent\n"
            "OceanX's single agent, which works alone, received this request first and handed it to the "
            f"research team. Its reason: {handoff.get('reason') or 'none given'}\n"
            + (f"What it did: {progress}\n" if progress else "It had not started on it.\n")
            + f"Its files are in {folder}, read-only for the team; reuse what helps.\n")


def budget_handoff(limit: int) -> dict[str, str]:
    return {"reason": f"The single agent used all {limit} model calls without finishing the request.",
            "progress": "See its last messages and its files."}


class HelperInput(BaseModel):
    task: str = Field(description=(
        "The part for the helper, complete in itself: what to do, the data and files to use (full paths) "
        "and what to return. The helper does not see this conversation."))


HELPER_DESCRIPTION = (
    "Give one independent part of the request to a helper with your tools, skills and data, and get its "
    f"reply. Several calls in one turn run in parallel, up to {MAX_HELPERS} at once.")


class HelperMiddleware(AgentMiddleware):
    """assign_helper for the single agent; ``run_helper`` builds and runs one helper (graphs.py)."""

    def __init__(self, run_helper: Callable[[str], Awaitable[str]], *, limit: int = MAX_HELPERS) -> None:
        super().__init__()
        slots = asyncio.Semaphore(limit)

        async def assign_helper(task: str) -> str:
            async with slots:
                try:
                    return await run_helper(task)
                except Exception as exc:  # noqa: BLE001 - the single agent does the part itself instead
                    return f"The helper failed ({type(exc).__name__}: {exc}). Do this part yourself."

        self.tools = [StructuredTool.from_function(
            coroutine=assign_helper, name=HELPER_TOOL, description=HELPER_DESCRIPTION,
            args_schema=HelperInput)]


PAPER_SKILL = "/skills/paper-reproduction/SKILL.md"
REPRO_SPEC = "repro_spec.md"  # what the paper requires, written by the agent in its working directory
SPEC_CHARS = 20_000  # of repro_spec.md shown with the instructions; the rest stays in the file
# A run of 2026-11-04 looked at the original of each figure once, at its start, and later judged its
# own previews against a repro_spec.md that had dropped the original's fills; so when the agent opens a
# figure of its own, the original repro_spec.md names for it comes after it (PaperSkillMiddleware).
ORIGINAL_NOTE = ("Next is the paper's original of this figure, {original}, as {spec} names it; compare yours "
                 "with it item by item.")
_PAPER_IMAGE = re.compile(r"page-(\d+)[\w-]*\.jpg")  # the page, part and figure images of pdf_text.py
_DRAWN = (".preview.png", ".display.png")  # the images figure_delivery.py draws of a saved PDF
# A figure number in a file name: fig3_budget.pdf, or _fig3_check.png as a run of 2026-11-05 named its drafts
_FIGURE_FILE = re.compile(r"(?<![a-z])fig(?:ure)?[_\- ]?(\d+)(?!\d)", re.IGNORECASE)
_FIGURE = re.compile(r"\bfig(?:ure)?s?\.?\s*(\d+)(?!\d)", re.IGNORECASE)  # Fig. 3, Figure 3
# Named only in the text note of an attached paper, the skill was not opened in a run of
# 2026-11-01; opened, read_file shows the first 100 of its about 200 lines, and a summary later
# replaces what was read. So the agent decides on the call that starts the work, and the skill it
# opens stays in its instructions for the rest of the request (PaperSkillMiddleware).
PAPER_RULE = (
    "\n# Attached paper\nThe researcher attached a paper; the extracted text of each PDF, which "
    "names its page and figure images, is at {texts}. Decide from the request, and the "
    "conversation it continues, whether it asks to reproduce, test or apply the paper's analysis, "
    f"with the paper's data or other data. If it does, read {PAPER_SKILL} before any other tool "
    "call: from your next call on, that skill, with the sections it points to, is part of these "
    "instructions in full, also after a summary replaces earlier messages.\n")


def paper_rule(texts: list[str]) -> str:
    """PAPER_RULE for a task with attached papers, given the paths of their extracted texts."""
    return PAPER_RULE.format(texts=", ".join(texts)) if texts else ""


def opened_in_request(messages, path: str) -> bool:
    """Whether the agent read ``path`` with read_file since the researcher's latest message."""
    for message in reversed(messages):
        if isinstance(message, HumanMessage):
            return False
        if isinstance(message, AIMessage) and any(
                call.get("name") == "read_file"
                and str((call.get("args") or {}).get("file_path", "")).endswith(path)
                for call in message.tool_calls):
            return True
    return False


def _named(text: str, images: dict[str, Path]) -> list[str]:
    return [found.group() for found in _PAPER_IMAGE.finditer(text) if found.group() in images]


def _page(name: str) -> str:
    return _PAPER_IMAGE.match(name).group(1)


def _one_page(named: list[str]) -> str:
    """Of paper images named together, the first one's page: its figure image, else the first."""
    page = [name for name in named if _page(name) == _page(named[0])]
    return next((name for name in page if "-figure-" in name), page[0])


def original_for(figure: str, spec: str, images: dict[str, Path]) -> tuple[Path, str] | None:
    """The paper's original of the agent's figure image ``figure``, and how to name it, from where
    ``spec`` names them together: a line, else a section under a heading, that names the figure's file
    or, failing that, the figure number its file name carries (fig3_budget.pdf and _fig3_check.png are
    Fig. 3). The image is the first of ``images`` the spec names after that mention and before the next
    figure's, or the one page a line or section about no other figure names. None when the spec names
    no image of the paper for it."""

    name = Path(figure).name
    for drawn in _DRAWN:
        name = name.removesuffix(drawn)
    stem = Path(name).stem
    number = _FIGURE_FILE.search(stem)
    keys = [re.compile(re.escape(stem), re.IGNORECASE)] if len(stem) >= 4 else []
    if number:
        keys.append(re.compile(rf"\bfig(?:ure)?s?\.?\s*{number.group(1)}(?!\d)", re.IGNORECASE))
    lines, sections, section = spec.splitlines(), [], []
    for line in lines:
        if line.lstrip().startswith("#") and section:
            sections.append("\n".join(section))
            section = []
        section.append(line)
    sections.append("\n".join(section))
    for key in keys:
        for unit in [*lines, *sections]:
            found = None
            for mention in key.finditer(unit):
                after = unit[mention.end():]
                following = _FIGURE.search(after)
                named = _named(after[:following.start()] if following else after, images)
                if named:
                    found = _one_page(named)
                    break
            numbers = {other.group(1) for other in _FIGURE.finditer(unit)}
            if (found is None and key.search(unit) and len(numbers) <= 1
                    and (not number or numbers <= {number.group(1)})):
                named = _named(unit, images)
                if named and len({_page(image) for image in named}) == 1:
                    found = _one_page(named)
            if found:
                label = number or _FIGURE.search(unit)
                return images[found], f"Fig. {label.group(1)} ({found})" if label else found
    return None


class PaperSkillMiddleware(AgentMiddleware):
    """From the call after the single agent opened the paper skill, the skill as its library holds
    it, with the sections it points to, ends its instructions on every call of that request, and so
    does the repro_spec.md the skill has it write, as the file stands before each call. A run of
    2026-11-03 wrote there which panels and terms were computable, never read it again, and after a
    summary answered that they were not. The skill is looked for in the saved messages, which a
    summary leaves in place. In that request, when the agent opens an image of a figure of its own
    that repro_spec.md names with one of the images of ``papers``, the extracted texts of the attached
    papers, that original comes after it in the same result (ORIGINAL_NOTE)."""

    def __init__(self, skill: Path, spec: Path | None = None, papers: list[str] | None = None) -> None:
        super().__init__()
        text = skill.read_text(encoding="utf-8")
        body = text.split("\n---\n", 1)[-1].strip()  # without its header
        self.block = (f"# Paper skill\nYou opened {PAPER_SKILL} for this request; here it is in "
                      "full, with the sections it points to, for the rest of the request.\n\n"
                      + body)
        self.spec = spec
        self.papers = list(papers or [])

    def _spec_block(self) -> str:
        try:
            text = self.spec.read_text(encoding="utf-8").strip() if self.spec is not None else ""
        except (OSError, UnicodeDecodeError):
            return ""
        if not text:
            return ""
        if len(text) > SPEC_CHARS:
            text = f"{text[:SPEC_CHARS]}\n[The rest is in {self.spec}.]"
        return (f"# {REPRO_SPEC}\nYour {self.spec} as it stands before this call; reading the file "
                "gives the same text.\n\n" + text)

    def _prepare(self, request):
        if not opened_in_request(request.state.get("messages") or (), PAPER_SKILL):
            return request
        blocks = [self.block, *filter(None, [self._spec_block()])]
        content = request.system_message.content if request.system_message else ""
        content = ([*content, *({"type": "text", "text": block} for block in blocks)]
                   if isinstance(content, list) else "\n\n".join([content, *blocks]).strip())
        return request.override(system_message=SystemMessage(content=content))

    def wrap_model_call(self, request, handler):
        return handler(self._prepare(request))

    async def awrap_model_call(self, request, handler):
        return await handler(self._prepare(request))

    def _with_original(self, request, result):
        """``result`` of a read_file, with the paper's original after an image of the agent's own figure."""
        if (request.tool_call.get("name") != "read_file" or self.spec is None or not self.papers
                or not isinstance(result, ToolMessage) or not isinstance(result.content, list)
                or not any(isinstance(block, dict) and block.get("type") == "image" for block in result.content)):
            return result
        state = request.state if isinstance(request.state, dict) else {}
        if not opened_in_request(state.get("messages") or (), PAPER_SKILL):
            return result
        from oceanx.pdf_text import paper_images
        images = paper_images(self.papers)
        path = str((request.tool_call.get("args") or {}).get("file_path", ""))
        if Path(path).name in images:  # the paper's own image
            return result
        try:
            found = original_for(path, self.spec.read_text(encoding="utf-8"), images)
            data = base64.b64encode(found[0].read_bytes()).decode() if found else None
        except (OSError, UnicodeDecodeError):
            return result
        if not data:
            return result
        note = ORIGINAL_NOTE.format(original=found[1], spec=REPRO_SPEC)
        return result.model_copy(update={"content": [
            *result.content, {"type": "text", "text": note},
            {"type": "image", "base64": data, "mime_type": "image/jpeg"}]})

    def wrap_tool_call(self, request, handler):
        return self._with_original(request, handler(request))

    async def awrap_tool_call(self, request, handler):
        return self._with_original(request, await handler(request))


def tagged(messages, agent: str) -> list:
    """``messages`` marked as written by ``agent``."""
    return [message.model_copy(update={"additional_kwargs": {
        **(message.additional_kwargs or {}), AGENT_TAG: agent}}) for message in messages]


def seen_by(messages, agent: str) -> list:
    """The task's conversation as ``agent`` sees it: the researcher's messages, its own work, and only
    the answers of the other agent, whose tool calls and results are left out."""
    return [message for message in messages
            if isinstance(message, HumanMessage)
            or (message.additional_kwargs or {}).get(AGENT_TAG, agent) == agent
            or (isinstance(message, AIMessage) and not message.tool_calls and message.text.strip())]


def last_answer(messages) -> str:
    return next((message.text.strip() for message in reversed(messages)
                 if isinstance(message, AIMessage) and not message.tool_calls and message.text.strip()), "")


__all__ = [
    "AGENT_TAG", "BOUNDED_WORK_POLICY", "FIGURE_MINUTES", "HANDOFF_POLICY", "HANDOFF_TOOL", "HELPER",
    "HELPER_CALL_LIMIT", "HELPER_LAST_CALL", "HELPER_POLICY", "HELPER_TOOL", "LAST_CALL", "LAST_CALL_HANDOFF",
    "LONG_RUNS", "MAX_HELPERS", "ORIGINAL_NOTE", "PAPER_RULE", "PAPER_SKILL", "REPRO_SPEC", "ROUTINE_PLOT_POLICY", "SINGLE_AGENT",
    "SINGLE_AGENT_CALL_LIMIT", "SINGLE_AGENT_MINUTES", "TEAM",
    "HandoffMiddleware", "HelperMiddleware", "PaperSkillMiddleware", "QuickCallBudgetMiddleware",
    "budget_handoff", "call_budget_sentence", "handed_over", "handoff_note", "handoff_request",
    "last_answer", "opened_in_request", "original_for", "paper_rule", "seen_by", "tagged", "team_config",
    "time_budget_sentence", "workflow_mode",
]
