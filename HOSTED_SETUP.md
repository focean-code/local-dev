# Hosted Setup Guide

## What is included now

- MCP client with:
  - `stdio` transport
  - `http` transport
  - stream-style call method (`/api/mcp/stream`)
- Local control plane endpoints for MCP and command execution.
- Hosted scaffolding package:
  - `hosted/multitenancy.py` (Supabase JWT + GitHub App auth helpers)
  - `hosted/queue_orchestrator.py` (sqlite-backed durable queue + retries)
  - `hosted/orchestration_example.py` (planner/auditor/fixer/critic/verifier pipeline)

## Quick local checks

1. Start console via:
   - `Launch_Local_Dev_Console.vbs`
2. In UI:
   - click `Apply MCP Presets`
   - set token env placeholders in MCP server entries
   - click `Refresh MCP Status`
   - click `Test MCP Stream`

## Supabase multitenancy wiring

Use `hosted.multitenancy.SupabaseTenantAuth`:
- initialize with your Supabase JWT secret
- verify each bearer token
- map token claims to `TenantContext`
- use `tenant_id/workspace_id` as partition keys in all run tables

## GitHub App wiring

Use `hosted.multitenancy.GitHubAppAuth`:
- create app JWT from app id + private key
- request installation tokens per tenant installation id
- use installation token for repo-scoped operations

## Queue-backed orchestrator wiring

Use `hosted.queue_orchestrator.Orchestrator`:
- register handlers for:
  - `planner`
  - `auditor`
  - `fixer`
  - `critic`
  - `verifier`
- enqueue run via `enqueue_run(tenant_id, run_id, payload)`
- stage handlers can enqueue the next stage job

## Production migration notes

Replace sqlite queue with managed queue service:
- Redis streams / SQS / Cloud Tasks / NATS JetStream

Keep interfaces stable:
- `enqueue`
- `claim`
- `complete`
- `fail`

Add required controls:
- per-tenant spend limits
- per-stage timeout ceilings
- strict command/tool allowlists
- immutable run/event logs
