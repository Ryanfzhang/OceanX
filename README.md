# OceanX

**A trustworthy and continually evolving AI co-scientist for oceanography**

OceanX investigates oceanographic questions using observations, model output and published research. You can follow the analysis, inspect the evidence behind each conclusion and download the figures and analysis notebook.

[Get started](#get-started) · [Architecture](#how-oceanx-works) · [Benchmark](#benchmark) · [Installation guide](INSTALL.md)

> How did Typhoon Mangkhut affect the upper ocean of the northern South China Sea?

A satellite map shows where the surface cooled. To investigate why, OceanX can compare float profiles before and after the storm, test whether mixing or uplift explains the cooling, and check how far evidence from a few floats extends across the wake.

## How OceanX works

[![OceanX study regions and datasets (a), coupled research and evolution loops (b), and interactive desktop workspace (c)](assets/oceanx-architecture.png)](assets/oceanx-architecture.png)

**Analytical rigor · Inner Research Loop.** A single agent handles focused calculations, plotting and paper reproduction. For open questions, a Coordinator organizes the investigation into a [Research Tree](docs/native-task-architecture.md). Ocean, Statistics and Search Experts report findings, limitations and proposed follow-ups. Conflicting results can trigger new tests or a request for scientific review.

**Methodological evolution · Outer Evolution Loop.** On desktop, a Meta Agent compares completed investigations with expert outlines and turns recurring gaps into reusable lessons and tools. Open **Review** to inspect their sources and supporting evidence. The [literature wiki](docs/learned-checks-and-wiki.md) organizes research for later use.

## Benchmark

We evaluated six systems on **30 oceanographic tasks** across four regions. On the 20 open questions, OceanX averaged **83.4/100**, compared with **68.8** for Claude Code, the highest-scoring baseline. On the 10 paper verification tasks, their averages were **81.5** and **74.1**.

<p align="center">
  <a href="assets/benchmark/fig2f-open-problems.png"><img src="assets/benchmark/fig2f-open-problems.png" width="420" alt="Open questions, mean scores out of 100. OceanX 83.4, OceanX-L1 89.4, Claude Code 68.8, AI Scientist-v2 50.2, Robin 57.4, Finch 38.6."></a>
  <a href="assets/benchmark/fig2f-paper-verification.png"><img src="assets/benchmark/fig2f-paper-verification.png" width="420" alt="Paper verification, mean scores out of 100. OceanX 81.5, OceanX-L1 83.7, Claude Code 74.1, AI Scientist-v2 36.3, Robin 57.9, Finch 44.4."></a>
</p>

*Diamonds mark mean scores. Arrows show how the means changed with the learned library.*

**What did OceanX learn from earlier studies?** We built a library of lessons and tools from 12 separate California Current investigations, then froze it for evaluation. With this library, **OceanX-L1** gained **6.0 points** on open questions and **2.2 points** on paper verification. On the 20 open questions, it outscored OceanX on 15, tied on three and scored lower on two.

<details>
<summary>Which skills improved, and how were answers scored?</summary>

The largest gains on open questions were in quantitative correctness (+9.4 points), breadth (+8.8) and depth (+8.1).

[![Open questions by indicator. Mean point changes from OceanX to OceanX-L1 were 0.0 for framing, +9.4 for correctness, +8.1 for depth, +8.8 for breadth, +3.8 for robustness and +5.9 for rigor.](assets/benchmark/fig2g-open-problems.png)](assets/benchmark/fig2g-open-problems.png)

The judge (`gpt-6.1-sol`) scored anonymized answers against predefined references and rubrics. Each task type had six equally weighted criteria. For Q19, we selected an earlier OceanX run to match the Arabian Sea case study and scored it separately under the same blind rubric.

</details>

## Get started

On **Apple silicon Macs**, open the DMG and drag **OceanX** into **Applications**. The app includes Python 3.11, scientific libraries, map data and plotting fonts. The **Windows x64** preview currently disables scientific code execution pending sandbox validation.

1. **Connect a model.** In **Settings**, enter the endpoint, model name and API key for an OpenAI-compatible or Anthropic-compatible service.
2. **Create a task.** Open a local project folder, click **+** and attach your data. For a first map, use a NetCDF file with sea surface temperature, time and geographic coordinates.
3. **Ask a question.** Try *Map the mean sea surface temperature for September 2018. Show the units and mark missing observations.* Adjust the dates to match your file.
4. **Check the work.** Open the figure, download the analysis notebook under **Supplementary Materials**, or ask a follow-up in the same task.

For a second opinion, enable **Advisor** in **Settings → Role APIs** and enter a separate model and key. **Ask advisor** sends the question and completed answer to that model on demand. Save its advice separately from your own feedback or add it to a follow-up. The [web workspace](docs/web/server.md#research-feedback-and-a-second-opinion) uses the server's advisor configuration.

Model requests can include excerpts from attached sources and analysis results. Choose a provider appropriate for your data.

---

[Documentation](docs/) · [Contributing](CONTRIBUTING.md) · [MIT license](LICENSE)
