# Open Newsroom AI Benchmark (ONAB)

An independent, free and open-source platform that helps newsrooms evaluate and compare the reliability of AI tools on real journalism tasks.

## Run locally

Install dependencies with `npm install`, then run `npm run dev` and open
http://127.0.0.1:5173/. Vite compiles React and TypeScript and reloads changes
automatically.

To use the VS Code **Live Server** extension, run `npm run build` first, then
click **Go Live** and open http://127.0.0.1:5500/. The workspace settings point
Live Server at `dist`, which contains the compiled site. Run the build again
after editing source files, or use `npm run build -- --watch` to rebuild as you
work. Live Server serves the public site; the local admin workspace requires
Vite and the backend service.

On Windows PowerShell, use `npm.cmd` in place of `npm` if script execution is
disabled (for example, `npm.cmd run dev`).

## Overview

As AI becomes increasingly integrated into newsroom workflows, journalists need reliable, independent evidence to determine which models are suitable for their work.

ONAB provides a transparent evaluation framework that compares AI models using identical source materials, prompts and evaluation criteria. Rather than relying solely on aggregate scores, the platform allows users to examine individual errors and the source evidence behind each evaluation.

The initial benchmark focuses on generating news reports from local council meeting transcripts.

## Evaluation Criteria

- **Quotation accuracy:** Whether direct quotations accurately reflect the source.
- **Speaker attribution:** Whether statements are attributed to the correct individuals.
- **Numerical accuracy:** Whether figures, dates and statistics are correctly reported.
- **Decision accuracy:** Whether motions, votes and decisions are accurately represented.
- **Unsupported claims:** Whether reports introduce information not supported by the source material.
- **Key fact coverage:** Whether important information from the meeting is captured.

## Evaluation Pipeline

1. Ingest and prepare meeting transcripts.
2. Extract and review reference facts against source evidence.
3. Generate news reports using identical inputs across AI models.
4. Evaluate reports against established reference facts.
5. Review discrepancies and measure reviewer agreement.
6. Aggregate and publish evaluation results.

## Architecture

The platform separates benchmark execution, evaluation and public presentation into distinct components.

- **Data ingestion:** Prepares transcripts and associated source materials.
- **Reference fact workspace:** Supports the creation and human verification of reference facts.
- **Model runner:** Provides a common interface for running different AI models under consistent evaluation conditions.
- **Evaluation workspace:** Supports evidence-based judgments, discrepancy review and inter-rater agreement measurement.
- **Public benchmark explorer:** Presents model comparisons, individual reports, evaluation scores and supporting evidence without requiring authentication.

The public explorer is designed to consume precomputed benchmark results, reducing hosting costs and eliminating the need for live model inference when browsing results.

## Current Implementation

The working prototype includes:

- Public benchmark explorer with model comparison and report-level analysis.
- Transcript ingestion and reference fact management.
- Model adapters for OpenAI, Anthropic and Google Gemini, currently operating with mocked responses.
- Human evaluation workspace with reviewer agreement calculations.
- Automated backend tests covering core evaluation workflows.

The current demonstration uses synthetic data to validate the evaluation pipeline. Demonstration scores should not be interpreted as measured performance of commercial AI models.

## Dataset

The initial real-world benchmark will use municipal meeting transcripts from MeetingBank.

- [MeetingBank Dataset](https://zenodo.org/records/7989108)
- [MeetingBank Research Paper — Hu et al., ACL 2023](https://aclanthology.org/2023.acl-long.906/)

## Links

Live Site URL: https://open-newsroom-ai-benchmark.gbadebodebo24.workers.dev/

## Roadmap

- Integrate real-world meeting transcripts and verified reference facts.
- Execute benchmark evaluations against live AI models.
- Expand deterministic factual accuracy checks.
- Validate evaluation methodology with journalism professionals.
- Publish reproducible benchmark results and periodic updates.
- Develop a local evaluation toolkit for newsrooms.

## Project Goals

ONAB aims to make AI evaluation accessible to newsrooms regardless of their technical resources, while promoting transparency, reproducibility and informed AI adoption in journalism.

The project is under active development.
