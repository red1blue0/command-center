#!/usr/bin/env python3
"""Create sprint milestones, labels and task issues from plan/sprints.yml.

Safe to re-run: it only adds labels, milestones and issues that don't exist yet
(matched by name / title). It never deletes or closes anything.

Usage:
  export GITHUB_TOKEN=...            # or: export GITHUB_TOKEN=$(gh auth token)
  python3 scripts/bootstrap_plan.py --repo OWNER/REPO            # create
  python3 scripts/bootstrap_plan.py --repo OWNER/REPO --dry-run  # preview only
Requires: pip install pyyaml
"""
import argparse, json, os, sys, urllib.request, urllib.error, urllib.parse

try:
    import yaml
except ImportError:
    sys.exit("Missing dependency: pip install pyyaml")

API = "https://api.github.com"


def milestone_title(s):
    return f"Sprint {s['number']:02d} · {s['name']}"


def milestone_description(s):
    # The progress script reads the Start line, so keep its format.
    return f"Start: {s['start']}\nStage: {s['stage']}\nGoal: {s['goal']}"


def issue_body(s, t):
    return (f"**Sprint:** {milestone_title(s)} ({s['start']} to {s['end']})\n\n"
            f"**Done when:** {t['done']}\n\n"
            "Close this task by merging a PR whose description says `Closes #<this issue>`, "
            "or close it by hand if it isn't code work.")


class GitHub:
    def __init__(self, repo, token, dry):
        self.repo, self.token, self.dry = repo, token, dry

    def call(self, method, path, body=None):
        url = path if path.startswith("http") else f"{API}/repos/{self.repo}{path}"
        req = urllib.request.Request(url, method=method,
                                     data=json.dumps(body).encode() if body is not None else None)
        req.add_header("Authorization", f"Bearer {self.token}")
        req.add_header("Accept", "application/vnd.github+json")
        req.add_header("X-GitHub-Api-Version", "2022-11-28")
        req.add_header("Content-Type", "application/json")
        try:
            with urllib.request.urlopen(req) as r:
                return json.loads(r.read() or b"null")
        except urllib.error.HTTPError as e:
            sys.exit(f"{method} {url} failed: {e.code} {e.read().decode()[:300]}")

    def all(self, path):
        out, page = [], 1
        while True:
            sep = "&" if "?" in path else "?"
            items = self.call("GET", f"{path}{sep}per_page=100&page={page}")
            out += items
            if len(items) < 100:
                return out
            page += 1

    def write(self, method, path, body, what):
        print(("would " if self.dry else "") + what)
        if not self.dry:
            return self.call(method, path, body)
        return {"number": 0}


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--repo", required=True)
    ap.add_argument("--plan", default=os.path.join(os.path.dirname(__file__), "..", "plan", "sprints.yml"))
    ap.add_argument("--dry-run", action="store_true")
    a = ap.parse_args()
    plan = yaml.safe_load(open(a.plan))

    if a.dry_run and not os.environ.get("GITHUB_TOKEN"):
        existing_labels, existing_ms, existing_issues = set(), {}, set()
        gh = GitHub(a.repo, "", True)
    else:
        token = os.environ.get("GITHUB_TOKEN") or sys.exit("Set GITHUB_TOKEN first")
        gh = GitHub(a.repo, token, a.dry_run)
        existing_labels = {l["name"] for l in gh.all("/labels")}
        existing_ms = {m["title"]: m["number"] for m in gh.all("/milestones?state=all")}
        existing_issues = {(i.get("milestone") or {}).get("title", "") + "|" + i["title"]
                           for i in gh.all("/issues?state=all") if "pull_request" not in i}

    for l in plan["labels"] + [{"name": "task", "color": "EDEDED", "description": "Sprint task"},
                               {"name": "sprint-progress", "color": "7C5CFF", "description": "Auto-updated progress"}]:
        if l["name"] not in existing_labels:
            gh.write("POST", "/labels", l, f"create label {l['name']}")

    made = 0
    for s in plan["sprints"]:
        title = milestone_title(s)
        if title in existing_ms:
            num = existing_ms[title]
        else:
            m = gh.write("POST", "/milestones", {
                "title": title, "description": milestone_description(s),
                "due_on": f"{s['end']}T23:59:59Z"}, f"create milestone {title}")
            num = m["number"]
        for t in s["tasks"]:
            if f"{title}|{t['title']}" in existing_issues:
                continue
            gh.write("POST", "/issues", {
                "title": t["title"], "body": issue_body(s, t),
                "milestone": num or None, "labels": ["task"] + t.get("labels", [])},
                f"  create issue: {t['title']}")
            made += 1
    print(f"\n{'Would create' if a.dry_run else 'Created'} {made} task issues across {len(plan['sprints'])} sprints.")


if __name__ == "__main__":
    main()
