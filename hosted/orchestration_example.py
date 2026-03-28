"""Example hosted orchestration wiring.

Run locally:
  python hosted/orchestration_example.py
"""

from __future__ import annotations

import time
from pathlib import Path

try:
    from hosted.queue_orchestrator import Orchestrator, Job
except Exception:
    import sys
    from pathlib import Path

    sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
    from hosted.queue_orchestrator import Orchestrator, Job


def planner(job: Job):
    print(f"[planner] run={job.run_id} tenant={job.tenant_id}")
    orch.q.enqueue(job.tenant_id, job.run_id, "auditor", {"plan": "strict-json-plan"})


def auditor(job: Job):
    print(f"[auditor] run={job.run_id}")
    orch.q.enqueue(job.tenant_id, job.run_id, "fixer", {"findings": [{"severity": "high"}]})


def fixer(job: Job):
    print(f"[fixer] run={job.run_id}")
    orch.q.enqueue(job.tenant_id, job.run_id, "critic", {"patch": "diff --git ..."})


def critic(job: Job):
    print(f"[critic] run={job.run_id}")
    orch.q.enqueue(job.tenant_id, job.run_id, "verifier", {"approved": True})


def verifier(job: Job):
    print(f"[verifier] run={job.run_id} done")


if __name__ == "__main__":
    db = str((Path(__file__).parent / "orchestrator_jobs.db").resolve())
    orch = Orchestrator(db)
    orch.register_stage("planner", planner)
    orch.register_stage("auditor", auditor)
    orch.register_stage("fixer", fixer)
    orch.register_stage("critic", critic)
    orch.register_stage("verifier", verifier)
    orch.start()
    orch.enqueue_run("tenant-1", "run-001", {"objective": "improve code quality"})
    try:
        time.sleep(5)
    finally:
        orch.stop()
