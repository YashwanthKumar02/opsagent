# Product

<!-- impeccable:product-schema 1 -->

## Platform

web

## Users
Two audiences, weighted equally (confirmed): hiring managers who open the live demo from a resume link and skim for about 30 seconds, and engineers who review it in depth (retrieval scores, tool calls, eval numbers). The headline story must land without reading docs; technical detail sits one click deeper.

## Product Purpose
Two portfolio demos by one AI products engineer, sharing one visual system:
- **DocGround**: answers questions from the Kubernetes documentation with a citation on every sentence, filters passages by the reader's access group before ranking, and declines when the docs do not cover the question.
- **OpsAgent**: an AI agent that investigates and fixes simulated IT incidents through its own MCP server, pausing for human approval before every change, with a red-team page for prompt-injection attempts.
Success: a viewer understands what each does and sees it work within one viewport, and an engineer finds the evidence (scores, traces, evals) that it is built properly.

## Positioning
Both demos show their own evidence: DocGround shows the passages and scores behind each answer; OpsAgent shows every tool call and asks before acting. Measured evals are published in the app, including the unflattering results.

## Operating Context
Opened on a laptop browser from a resume or GitHub README, sometimes on a phone. Hosted on Hugging Face Spaces. May run without model credentials, in which case DocGround shows evidence only and OpsAgent runs are paused.

## Capabilities and Constraints
- React + Vite + TypeScript single pages, served by FastAPI; API contracts (SSE events, endpoints) must keep working.
- DocGround: access groups public/ops/admin, four retrieval methods, streamed answer with [n] citations, evidence cards with scores, evals page.
- OpsAgent: ticket list, live trace of read/write tool calls, Approve/Decline per write, service health, attacks page, evals page.
- Terminology: "access group", "passage", "citation", "ticket", "tool call", "approve/decline".

## Brand Commitments
Product names DocGround and OpsAgent. Copy, layout and look may all change (confirmed free hand).

## Evidence on Hand
Corpus: Kubernetes docs (CC BY 4.0). DocGround offline eval in eval/results.json. OpsAgent eval not yet run; never invent its numbers. No testimonials, users or usage claims exist.

## Product Principles
- Show the evidence next to the claim.
- Safety is visible: approvals, refusals and declines are first-class states, not errors.
- Honest numbers, including the ones that do not flatter.
- Readable by a non-specialist in one glance, inspectable by an engineer in one click.
