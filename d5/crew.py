"""Live status of the agents, for the dashboard.

Every step writes docs/agents.json. The same file is pushed to a separate branch called `live`, so the page can show
work in progress without a site rebuild or noise on main. A failure here never stops a job.

  python3 -m d5.crew <job> start|done|failed      job is evening, open, midday or improve
  python3 -m d5.crew say <agent> working|done|failed "what happened"
"""
import json, os, subprocess, sys
from datetime import datetime, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
FILE = ROOT / "docs" / "agents.json"
KEEP = 160
CREW = json.loads((ROOT / "config" / "crew.json").read_text())
AGENTS = {a["id"]: a for a in CREW["agents"]}


def now():
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def git(*a, data=None):
    return subprocess.run(["git", *a], cwd=ROOT, capture_output=True, text=True, timeout=90, input=data)


def load():
    try:
        d = json.loads(FILE.read_text())
    except (FileNotFoundError, ValueError):
        d = {}
    return {"jobs": d.get("jobs", {}), "agents": d.get("agents", {}), "log": d.get("log", [])}


def pull():
    """Start from the newest status, which may come from a job that never reached main."""
    if not os.environ.get("D5_OFFLINE") and not git("fetch", "-q", "origin", "live").returncode:
        r = git("show", "FETCH_HEAD:agents.json")
        if not r.returncode:
            FILE.write_text(r.stdout)


def push(message):
    """Commit docs/agents.json, alone, on top of origin/live. No checkout, so the working tree is not touched."""
    if os.environ.get("D5_OFFLINE"):
        return None
    blob = git("hash-object", "-w", str(FILE)).stdout.strip()
    tree = git("mktree", data=f"100644 blob {blob}\tagents.json\n").stdout.strip()
    for _ in range(2):
        parent = [] if git("fetch", "-q", "origin", "live").returncode else ["-p", git("rev-parse", "FETCH_HEAD").stdout.strip()]
        c = git("commit-tree", tree, *parent, "-m", message)
        p = git("push", "-q", "origin", f"{c.stdout.strip()}:refs/heads/live") if not c.returncode else c
        if not p.returncode:
            return None
    return p.stderr.strip()


def save(d, message):
    d["log"] = d["log"][-KEEP:]
    try:
        FILE.write_text(json.dumps(d, indent=1, ensure_ascii=False) + "\n")
        problem = push(message)
    except (OSError, subprocess.SubprocessError) as e:
        problem = e
    if problem:
        print(f"Live status not updated, carry on: {problem}")


def say(agent, state, text):
    """state: working, done or failed."""
    if agent not in AGENTS:
        raise SystemExit(f"Unknown agent {agent}")
    d, t = load(), now()
    d["agents"][agent] = {"state": state, "text": text, "at": t}
    d["log"].append({"at": t, "agent": agent, "state": state, "text": text})
    print(f"[{AGENTS[agent]['name']}] {text}")
    save(d, f"{AGENTS[agent]['name']}: {state}")


def job(name, event):
    if event == "start":
        pull()
    d, t = load(), now()
    old = d["jobs"].get(name, {})
    d["jobs"][name] = {"state": {"start": "working"}.get(event, event), "started": t if event == "start" else old.get("started", t), "finished": None if event == "start" else t}
    if event != "start":  # an agent left on "working" did not finish
        for a in d["agents"].values():
            if a["state"] == "working":
                a["state"] = "failed" if event == "failed" else "done"
    save(d, f"{name}: {event}")
    print(f"{CREW['jobs'][name]['name']}: {event}")


def main(a):
    if len(a) == 4 and a[0] == "say" and a[2] in ("working", "done", "failed"):
        say(*a[1:])
    elif len(a) == 2 and a[0] in CREW["jobs"] and a[1] in ("start", "done", "failed"):
        job(*a)
    else:
        raise SystemExit(__doc__)


if __name__ == "__main__":
    main(sys.argv[1:])
