"""Method Skills must not reintroduce the removed orchestration playbook."""

import pytest

from oceanx.skills import load_ocean_skill, ocean_skill_metadata, validate_ocean_skill_document


@pytest.mark.parametrize("role", [
    "coordinator", "ocean_process_expert", "statistical_inference_expert",
    "literature_reproduction_expert",
    "scientific_discussion_partner",
])
def test_consolidated_skills_are_not_separate_native_entries(tmp_path, role):
    from oceanx.native_skills import prepare_skill_library

    library = prepare_skill_library(tmp_path / role, role=role)
    names = {s.name for s in ocean_skill_metadata(role=role)}
    for name in ("ocean-question-and-scale-framing", "paper-grounded-idea-framing",
                 "cmems-data-acquisition", "modis-ocean-download", "seawifs-ocean-download"):
        assert name not in names
        assert not (library / "skills" / name).exists()


@pytest.mark.parametrize("name", [
    "research-trajectory-planning", "ocean-analysis-design", "claim-grounded-writing",
    "ocean-physical-consistency-review", "scientific-figure-design", "paper-navigator",
])
def test_methods_keep_discoverable_headers_without_coordination_protocols(name):
    content, skill = load_ocean_skill(name, capabilities=("literature.read",))
    assert skill.name == name
    assert skill.description
    assert "metadata:" in content and "roles:" in content
    for removed in ("ocean_assign", "two review rounds", "hypothesis states",
                    "subsequent Statistical Expert assignment", "current task's ResultBundle",
                    "do not restart discovery as another instance", "Coordinator should\nrevise"):
        assert removed not in content


def test_numeric_method_examples_remain_available_on_demand():
    analysis, _ = load_ocean_skill("ocean-analysis-design")
    physical, _ = load_ocean_skill("ocean-physical-consistency-review")
    from oceanx.skill_regions import packaged_skill
    from oceanx.skills import ocean_skill_dirs
    array = packaged_skill(ocean_skill_dirs()[0] / "xarray-array-ops", load_ocean_skill("xarray-array-ops")[0])
    assert "/skills/xarray-array-ops/SKILL.md" in analysis
    # The function list is written from the code, so every helper is described where it is read.
    for name in ("check_dims", "exact_align", "column_take", "masked_values", "small_sample",
                 "weighted_mean", "rate_per_day", "angular_gradient_per_metre"):
        assert f"- `ao.{name}(" in array
    assert "oceanx:" not in array
    assert "numerator and denominator" in analysis
    assert "rho * cp * H * tendency_K_per_day / 86400" in physical
    assert "residual" in physical


def test_a_paper_reproduction_points_to_where_its_methods_live():
    """The reproduction skill, which a task with a paper names, says what to do; the method lives in
    the skill or reference that every analysis reads for it, once."""
    from oceanx.runtime import OCEAN_EXPERT_WORKSTREAM_POLICY
    from oceanx.skills import ocean_reference_root

    reproduction = " ".join(load_ocean_skill("paper-reproduction")[0].split())
    # A pointer is followed when it says what to read before which step, as a run on 2026-10-26 showed:
    # "first read" was obeyed, "drawn as ... describes" was not.
    for step in (("Before computing anything, read each equation that defines a quantity you will compute on the "
                  "enlarged part of its page that shows it whole"),
                 "Before writing code for a vorticity budget or a streamfunction, read /skills/ocean-physical-consistency-review/SKILL.md",
                 "Before reporting a trend or correlation of a smoothed series, read /skills/ocean-analysis-design/SKILL.md",
                 "Before drawing the first figure, read /references/coding/matplotlib.md",
                 "before drawing a map, read /references/coding/matplotlib.md, under Maps",
                 # The paper's requirements are written down once and read again at the steps that use them.
                 "Before computing anything, write repro_spec.md in your working directory",
                 "Before drawing each figure, read repro_spec.md again",
                 "Before answering, read repro_spec.md again and review your results against it"):
        assert step in reproduction
    assert "## One computation per quantity" in reproduction
    # A run of 2026-11-04 opened the original once, at its start, and judged its own previews against a spec
    # that had dropped the original's fills: the spec names each figure's file, and opening it shows the original.
    assert "the name of the file you will save yours as" in reproduction
    assert "After saving, open yours: the original repro_spec.md names for it comes after it." in reproduction
    # Each paper value is written down with its data and period, so a run on the paper's own data sees the overlap.
    assert "each with the dataset and period it comes from" in reproduction
    # The skill applies a paper's method to other data too (2026-11-01): it finds the analyses the data support,
    # copies each equation before coding it, and checks other data by the method, not by the paper's numbers.
    for step in ("First list every figure of the paper, one for each figure image its extracted text names",
                 "copy the paper's equation as printed, in its order of operations",
                 "With other data the paper's values are context, not a target",
                 "never fill a gap with another quantity, a table or another kind of figure"):
        assert step in reproduction
    # A run of 2026-11-01 dropped a whole budget figure as "possibly misleading" although one panel was fully
    # computable and two partly, and sampled daily data every 12th day: what to draw is decided per panel,
    # curve and term, and the spec records the time sampling each analysis needs.
    assert "never for a figure as a whole" in reproduction
    assert "Draw a partial budget as partial and not closed rather than withholding it" in reproduction
    assert "period and time sampling it needs" in reproduction
    # Runs of 2026-11-02 wrote the spec as a table of analyses with figures hung on them, so a map of the mean
    # state and a schematic carrying computed trends dropped out with reasons a doubt on the panel would answer,
    # and the review compared only the figures drawn. The spec lists every figure and panel first, the decision
    # is made per panel there, and the review goes over every listed figure.
    assert "whether it shows results, a mean state or a schematic, with its panels" in reproduction
    assert "a figure is left out only when none of its panels can be computed" in reproduction
    assert "is said in the answer, not a reason to leave it out" in reproduction
    assert "every figure it lists, drawn or not, beside the image of its original" in reproduction
    # The first full pass of a run of 2026-11-02 was redone after its check found a sign error.
    assert "on a part of the record such as one year, before computing the whole record" in reproduction
    # Two runs of 2026-11-03 on the same code drew one smoothed series differently in two figures: each figure
    # chose its own window and axis range, since the skill said so for other data while the matplotlib
    # reference it quotes says to fit the axis to the main series, and notes demanded on the panels came out
    # at 5.6 pt. Each topic now has one statement: the window is chosen once and every figure draws the saved
    # series, the axis follows the quoted reference, and doubts and missing terms are named in the answer.
    assert "Every figure that shows a smoothed series draws the one the computation saved" in reproduction
    # With other data too, a figure is drawn as the original draws it, nothing simplified or added, and the spec
    # records each element that drawing needs (the researcher, 2026-11-03: the paper's way of drawing is core
    # to the paper agent; runs had dropped a twin axis and map arrows and added annual-mean markers).
    assert "as the original draws it, with the paper's data or other data" in reproduction
    assert "Simplify nothing: draw every element the original has" in reproduction
    # Runs of 2026-11-05 drew layer streamfunctions as continuous shading where the original shows colour bands,
    # and put text columns of numbers into figures, one over the colour bars: how a field is drawn is part of
    # the drawing, and what the original lacks as text goes in the answer.
    assert "colour bands at the original's levels with contourf where the original shows bands" in reproduction
    assert "continuous shading with pcolormesh only where the original shows shading" in reproduction
    assert "Put no text panel, table or note in a figure that the original lacks" in reproduction
    assert "colour bands or shading, contour lines" in reproduction
    # A run of 2026-11-05 copied the original's "Cyclonic" onto its deep layer, whose own circulation was negative:
    # text that states a result is written from the run's values.
    assert "Text on the original that states a result" in reproduction
    assert "is written from your values, never copied" in reproduction
    # The same run filled its layer series about their means by drawing each minus its mean, under an axis
    # still named for the series, so the upper layer read as turning anticyclonic.
    assert "a fill about a mean is drawn around the quantity itself" in reproduction
    assert "a series drawn minus its mean is labelled as an anomaly" in reproduction
    # "Add nothing" was dropped the same day: a paper's budget figure has no residual bar, so it contradicted the
    # labelled residual the skill asks for, and the next run drew neither the residual nor a partial advection term.
    assert "add nothing" not in reproduction
    # Copying the original's axis range cut off budget bars larger than the paper's (a run of 2026-11-03), so
    # with other data the ranges come from the values, by the one rule of the quoted matplotlib section; a
    # sentence of the skill's own that the axes hold all values flattened the smoothed curves under their raw
    # series and put the budget bars on a symlog axis in the next run. Smoothed curves span the record, as in
    # the version of e6bf82e: without it the next run kept a 7-year window on 10 years as a 3.5-year piece.
    assert "axis ranges are set from your values as the quoted matplotlib section says" in reproduction
    assert "holds all your values" not in reproduction
    assert "Smoothed curves and their fills cover your record as the original's cover its record" in reproduction
    # Asked how to smooth ten years after a paper's 7-year window on 28, the model kept the window and cut the
    # curve to its middle years, citing "do not assume that scaling a window ... is appropriate" (2026-11-03).
    # One rule for any paper and record now: the paper's window up to about a quarter of the record (the start
    # the analysis-design skill gives), else about a quarter, and curves to the ends where the paper's reach them.
    assert "Keep the paper's smoothing window when it is at most about a quarter of your record" in reproduction
    assert "compute yours to the ends of yours, shortening the window near them" in reproduction
    assert "scaling a window in proportion" not in reproduction
    assert "twin axes included, colour encoding, line styles, markers, fills, overlays, arrows" in reproduction
    assert "name each doubt and each missing one in the answer" in reproduction
    for conflict in ("choose smoothing windows", "lines that run off the axes", "written on it"):
        assert conflict not in reproduction
    # Terms that cannot be told apart are a residual, not each missing; a trend too short to hold is
    # drawn and marked, not dropped.
    assert "give their sum as the residual" in reproduction and "marked not significant, never left out" in reproduction
    physical, _ = load_ocean_skill("ocean-physical-consistency-review")
    assert "bottom pressure torque" in physical and "transport streamfunction" in physical
    flat = " ".join(physical.split())
    assert "open boundaries are the real straits" in flat
    # A run of 2026-11-05 cut its domain from a box whose corner lay in the open sea beside its strait, and most
    # of the water it counted through the strait left again across the box's other edge.
    assert "`open_edges(region, ocean, lat, lon, U, V)` from `ocean_layers` lists them" in flat
    assert "every corner where the edge turns in open water" in flat
    # The same run gave a 0-750 m layer 775 m of level thickness and took a boundary flux from the cell outside
    # some faces; the layer sum and the two forms of a flux are the checks that catch both.
    assert "the layer's level thicknesses add up to the layer's own thickness" in flat
    assert "So must the two forms of a flux term" in flat
    # A run of 2026-11-03 zero-filled land before differencing and summed each layer only where it held water,
    # which a sentence here asked for; absent water is now zero transport. A run of 2026-11-05 had the
    # computation in the section as code and wrote its own with a mask for each layer, so the section has the
    # agent call ocean_layers, tested in test_ocean_layers.py, and shows no function to copy.
    assert "A layer's transport is an integral: zero in a water column whose sea floor lies above the layer" in flat
    assert "from ocean_layers import layer_circulations" in physical and "rather than with code of your own" in flat
    assert "def layer_transport" not in physical and "def circulation" not in physical
    # The run of 2026-11-04 copied the example's tangential line integral and, weighted by f, took it for the
    # flux term, which needs the normal component; the example keeps only what holds for every use.
    for gone in ("not just the surface land mask", "outside its support", "def boundary_circulation"):
        assert gone not in flat
    # The run of 2026-11-05 integrated each latitude's streamfunction over its first stretch of water only, so every
    # row crossing an island was left empty past it; an earlier run started again from zero beyond each island.
    assert "Water around an island is one body" in flat
    assert "neither stopping there nor starting again from zero beyond it" in flat
    assert "Do not integrate across disconnected water bodies" not in flat
    # Runs of 2026-11-04 and 11-05 drew the pressure torque from density alone, with no sea surface height,
    # about ten times the other terms, and the residual cancelled it.
    assert "without sea surface height the density part alone is no estimate of them" in flat
    design = " ".join(load_ocean_skill("ocean-analysis-design")[0].split())
    assert "running mean" in design and "say what each ± is" in design
    reference = (ocean_reference_root() / "coding" / "matplotlib.md").read_text(encoding="utf-8")
    assert "## Publication figures" in reference
    # A budget figure of 2026-11-03 put a deep layer about 25 times weaker than the upper one on the same axis,
    # where its bars could not be seen; a log scale had been the answer the run before.
    assert "give each group its own axis, rather than a log scale" in " ".join(reference.split())
    assert "## Maps" in reference and "ax.coastlines('50m'" in reference
    # A figure drawn without the Figure API is told where the craft is described, and every spatial
    # field it draws goes on a map, in either delivery mode.
    from oceanx.runtime import STATIC_EXPERT_WORKSTREAM_POLICY
    for policy in (OCEAN_EXPERT_WORKSTREAM_POLICY, STATIC_EXPERT_WORKSTREAM_POLICY):
        flat = " ".join(policy.split())
        assert "/references/coding/matplotlib.md" in flat and "map with coastlines" in flat
        assert "choose axis ranges and smoothing" not in flat  # the same conflict, in every workstream


@pytest.mark.parametrize("name,allowed_roles", [
    ("ocean-physical-consistency-review", {
        "ocean_process_expert", "statistical_inference_expert", "literature_reproduction_expert",
    }),
    ("ocean-analysis-design", {
        "ocean_process_expert", "statistical_inference_expert", "literature_reproduction_expert",
    }),
    ("ocean-data-acquisition", {"literature_reproduction_expert"}),
])
@pytest.mark.parametrize("role", [
    "coordinator", "ocean_process_expert", "scientific_discussion_partner",
    "statistical_inference_expert", "literature_reproduction_expert",
])
def test_domain_method_native_libraries_are_role_scoped(tmp_path, name, allowed_roles, role):
    from oceanx.native_skills import prepare_skill_library
    from oceanx.skills import OceanResourceUnavailableError

    available = role in allowed_roles
    library = prepare_skill_library(tmp_path / role, role=role)
    assert (library / "skills" / name / "SKILL.md").is_file() is available
    if available:
        _, metadata = load_ocean_skill(name, role=role)
        assert role in metadata.roles
    else:
        with pytest.raises(OceanResourceUnavailableError):
            load_ocean_skill(name, role=role)


def test_download_provider_references_follow_the_literature_library(tmp_path):
    from oceanx.native_skills import prepare_skill_library

    library = prepare_skill_library(tmp_path / "literature", role="literature_reproduction_expert")
    guide = library / "skills/ocean-data-acquisition"
    entry = (guide / "SKILL.md").read_text()
    for provider in ("cmems", "modis", "seawifs"):
        path = f"references/{provider}.md"
        assert (guide / path).is_file()
        assert f"/skills/ocean-data-acquisition/{path}" in entry
        assert not (guide / path).read_text().startswith("---")


def test_heat_budget_is_content_not_a_separate_skill():
    assert "ocean-heat-budget" not in {s.name for s in ocean_skill_metadata()}
    for skill in ocean_skill_metadata():
        content, _ = load_ocean_skill(skill.name)
        assert "/skills/ocean-heat-budget/" not in content


def test_all_packaged_skills_keep_routing_headers_and_drop_retired_artifact_contracts():
    for item in ocean_skill_metadata(capabilities=("literature.read",)):
        content, _ = load_ocean_skill(item.name, capabilities=("literature.read",))
        metadata = validate_ocean_skill_document(content, expected_name=item.name)
        assert metadata.roles == item.roles
        for obsolete in ("DatasetDiagnosisArtifact", "HypothesisArtifact", "DecisionArtifact",
                         "expert_key", "todo_id", "legacy work graph"):
            assert obsolete not in content, (item.name, obsolete)
