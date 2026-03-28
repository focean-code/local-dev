# Full-Throttle SaaS Blueprint

## 1) Target Product

Ship as a hosted platform:
- Autonomous code audit and repair loops
- Browser/runtime observation
- MCP-backed tool execution (GitHub, Supabase, Vercel, Playwright)
- Human-in-the-loop approvals for high-risk edits

Core value proposition:
- "Continuous code quality and reliability improvements without manual babysitting."

## 2) Reference Architecture (Vercel + Workers + Queues)

Frontend:
- Vercel-hosted dashboard (Next.js)
- Auth + team/workspace UI
- Job monitor + review/approval UI

API layer:
- Vercel API routes for lightweight control plane calls
- Signed webhooks for external integrations

Worker layer:
- Long-running execution workers (container workers, not Vercel serverless)
- One worker pool per workload class:
  - `audit`
  - `fix`
  - `critic`
  - `runtime-validation`
  - `browser-observation`

Queue layer:
- Durable queue per stage with retries + dead-letter queue
- Suggested: Redis queues, SQS, or Cloud Tasks

State layer:
- Supabase Postgres for:
  - orgs, users, repos, runs, steps, artifacts, billing usage
- Supabase Storage for:
  - screenshots, logs, diffs, traces

Git provider:
- GitHub App for installation and least-privilege repo access
- Branch-per-run + PR-based merge workflow

Deploy provider:
- Vercel API integration for preview deployments and environment checks

## 3) Multi-Agent Orchestration

Agent roles:
1. Planner
2. Auditor
3. Fixer
4. Critic
5. Verifier (tests/build/runtime/browser)
6. Policy gate (accept/reject/escalate)

Run graph:
1. Planner emits strict JSON plan (schema-validated).
2. Auditor produces findings + weighted score.
3. Fixer produces candidate patches.
4. Critic evaluates diff safety.
5. Verifier executes stack checks and browser observation.
6. Policy gate decides:
   - accept and open/update PR
   - retry with failure context
   - escalate to human review

Stop conditions:
- Max iterations
- No improvement plateau
- Cost budget exceeded
- Human rejection

## 4) Security and Governance

Requirements:
- Per-tenant secret vaulting
- Command/tool allowlist enforcement
- Workspace-level policy engine:
  - allowed repos
  - allowed MCP servers/tools
  - max command timeout
  - max spend per day
- Full audit log:
  - prompt
  - tool calls
  - code diffs
  - acceptance decisions

## 5) Monetization

Pricing model:
- Starter: per-repo/month + capped runs
- Growth: per-seat + usage bundles
- Enterprise: annual contract + private worker pool + SSO/SAML + policy controls

Usage meters:
- LLM tokens
- worker minutes
- browser observation minutes
- MCP tool calls
- repositories connected

Expansion revenue:
- Premium reliability pack (advanced verification pipelines)
- Security pack (policy + vulnerability-focused loops)
- Design QA pack (visual regression + accessibility checks)

## 6) GTM Plan

Phase 1 (0-6 weeks):
- Narrow ICP: startup teams with 1-5 active repos
- Focus use case: nightly "safe improvement PRs"
- KPI: accepted PR rate, regression-free run rate

Phase 2 (6-12 weeks):
- Add GitHub marketplace distribution
- Publish benchmark case studies
- KPI: weekly active repos, trial-to-paid conversion

Phase 3 (12+ weeks):
- Enterprise motion:
  - SOC2 path
  - private networking
  - custom policy packs
- KPI: ACV, expansion ARR, net revenue retention

## 7) Build Plan (Execution Order)

1. Harden local engine into deterministic worker task.
2. Add queue-backed orchestration and retry semantics.
3. Add GitHub App PR workflow with branch isolation.
4. Add Supabase schema for runs/artifacts/usage.
5. Add Vercel integration for preview and deployment checks.
6. Add billing and quota enforcement.
7. Add enterprise controls and compliance readiness.
