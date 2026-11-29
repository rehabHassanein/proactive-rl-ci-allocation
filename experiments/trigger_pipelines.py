#!/usr/bin/env python3
# Declaration: Developed with the assistance of generative AI under the author's direction; all outputs reviewed and validated by the author.
"""Trigger N pipelines on projectB and wait for them to finish.

Usage:
    GITLAB_TOKEN=glpat-xxx python3 trigger_pipelines.py \
        --project rehabh/gitlab-ci-research/projectb \
        --ref main \
        --count 5 \
        --interval 30 \
        --label warmup-A

The script:
1. POSTs to /api/v4/projects/<id>/pipeline once every <interval> seconds <count> times.
2. After all pipelines are queued, polls until they reach a terminal state
   (success, failed, canceled, skipped, manual).
3. Writes a summary JSON to experiments/results/<label>-<timestamp>.json.

Notes:
- The script does not block on each individual pipeline. We fire them in
  sequence (one every <interval> seconds), then wait for all of them at the
  end. This keeps wall time low while spreading load on the runner pool.
- A pipeline is considered "done" once the API reports its status as one
  of the terminal values above. Per-job results are not collected here;
  the operator records those into the CSV out-of-band.
"""
import argparse
import json
import os
import sys
import time
import urllib.parse
import urllib.request
from datetime import datetime, timezone
from pathlib import Path


def utcnow():
    """Timezone-aware UTC now (no DeprecationWarning under Python 3.12+)."""
    return datetime.now(timezone.utc).replace(tzinfo=None)

GITLAB_URL = "https://gitlab.com"
TERMINAL_STATES = {"success", "failed", "canceled", "skipped", "manual"}
POLL_INTERVAL = 30  # seconds between status polls
MAX_WAIT = 90 * 60  # give up waiting after 90 minutes (sanity bound)


def api_call(token: str, method: str, path: str, body=None):
    url = f"{GITLAB_URL}/api/v4{path}"
    data = json.dumps(body).encode("utf-8") if body is not None else None
    req = urllib.request.Request(
        url,
        data=data,
        method=method,
        headers={"PRIVATE-TOKEN": token, "Content-Type": "application/json"},
    )
    with urllib.request.urlopen(req) as resp:
        return json.loads(resp.read())


def trigger_one(token: str, project_id: int, ref: str) -> dict:
    return api_call(token, "POST", f"/projects/{project_id}/pipeline", {"ref": ref})


def get_pipeline(token: str, project_id: int, pipeline_id: int) -> dict:
    return api_call(token, "GET", f"/projects/{project_id}/pipelines/{pipeline_id}")


def resolve_project_id(token: str, project_path: str) -> int:
    encoded = urllib.parse.quote(project_path, safe="")
    info = api_call(token, "GET", f"/projects/{encoded}")
    return info["id"]


def main():
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--project", required=True, help="Project path, e.g. rehabh/gitlab-ci-research/projectb")
    parser.add_argument("--ref", default="main", help="Branch or tag to run the pipeline against")
    parser.add_argument("--count", type=int, required=True, help="Number of pipelines to trigger")
    parser.add_argument("--interval", type=int, default=30, help="Seconds between successive triggers")
    parser.add_argument("--label", required=True, help="Short label for the results file (e.g. warmup-A, measure-B)")
    parser.add_argument("--no-wait", action="store_true", help="Trigger and exit; do not wait for pipelines to finish")
    args = parser.parse_args()

    token = os.environ.get("GITLAB_TOKEN")
    if not token:
        print("ERROR: GITLAB_TOKEN env var is not set.", file=sys.stderr)
        sys.exit(2)

    started_at = utcnow().isoformat() + "Z"
    print(f"[{utcnow().isoformat()}Z] Resolving project '{args.project}'...")
    project_id = resolve_project_id(token, args.project)
    print(f"  project_id = {project_id}")

    pipelines = []
    for i in range(args.count):
        result = trigger_one(token, project_id, args.ref)
        pid = result["id"]
        pipelines.append({"id": pid, "web_url": result["web_url"], "status": result["status"]})
        ts = utcnow().isoformat()
        print(f"[{ts}Z] Triggered pipeline {i+1}/{args.count}: id={pid} status={result['status']} url={result['web_url']}")
        if i < args.count - 1:
            time.sleep(args.interval)

    if args.no_wait:
        print("--no-wait set; exiting without polling pipeline status.")
        write_summary(args, project_id, started_at, pipelines)
        return

    print()
    print(f"All {args.count} pipelines triggered. Polling for completion...")
    deadline = time.time() + MAX_WAIT
    while time.time() < deadline:
        all_done = True
        status_counts = {}
        for p in pipelines:
            if p["status"] in TERMINAL_STATES:
                status_counts[p["status"]] = status_counts.get(p["status"], 0) + 1
                continue
            try:
                latest = get_pipeline(token, project_id, p["id"])
                p["status"] = latest["status"]
                p["duration"] = latest.get("duration")
                p["finished_at"] = latest.get("finished_at")
            except Exception as e:
                print(f"  warning: failed to poll pipeline {p['id']}: {e}")
            if p["status"] in TERMINAL_STATES:
                status_counts[p["status"]] = status_counts.get(p["status"], 0) + 1
            else:
                status_counts[p["status"]] = status_counts.get(p["status"], 0) + 1
                all_done = False

        ts = utcnow().isoformat()
        summary = ", ".join(f"{k}={v}" for k, v in sorted(status_counts.items()))
        print(f"[{ts}Z] {summary}")
        if all_done:
            print("All pipelines finished.")
            break
        time.sleep(POLL_INTERVAL)
    else:
        print(f"WARNING: deadline reached after {MAX_WAIT // 60} minutes; some pipelines still running.")

    write_summary(args, project_id, started_at, pipelines)


def write_summary(args, project_id, started_at, pipelines):
    results_dir = Path(__file__).resolve().parent / "results"
    results_dir.mkdir(parents=True, exist_ok=True)
    ts = utcnow().strftime("%Y%m%d-%H%M%S")
    out_path = results_dir / f"{args.label}-{ts}.json"
    summary = {
        "label": args.label,
        "project": args.project,
        "project_id": project_id,
        "ref": args.ref,
        "count": args.count,
        "interval_seconds": args.interval,
        "started_at": started_at,
        "ended_at": utcnow().isoformat() + "Z",
        "pipelines": pipelines,
    }
    out_path.write_text(json.dumps(summary, indent=2))
    print(f"Summary written to {out_path}")


if __name__ == "__main__":
    main()
