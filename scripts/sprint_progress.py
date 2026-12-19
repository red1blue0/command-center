#!/usr/bin/env python3
"""Recalculate each sprint's progress and publish it.

A sprint is a milestone titled "Sprint NN · Name". Its progress is the share of
its task issues that are closed. Run by .github/workflows/sprint-progress.yml
whenever a PR is merged (and when a task is closed or moved), it:
  1. rewrites the body of the "Sprint progress" issue (label: sprint-progress),
  2. comments on the merged PR with the new percentage of the sprint(s) it moved.

Local test without GitHub:  python3 scripts/sprint_progress.py --mock tests/mock.json
"""
import argparse, datetime as dt, json, os, re, sys, urllib.request, urllib.error

API = "https://api.github.com"
PROGRESS_LABEL = "sprint-progress"


# ---------- GitHub access ----------
class GitHub:
    def __init__(self, repo, token):
        self.repo, self.token = repo, token

    def req(self, method, url, body=None):
        r = urllib.request.Request(url, method=method,
                                   data=json.dumps(body).encode() if body is not None else None)
        r.add_header("Authorization", f"Bearer {self.token}")
        r.add_header("Accept", "application/vnd.github+json")
        r.add_header("X-GitHub-Api-Version", "2022-11-28")
        r.add_header("Content-Type", "application/json")
        with urllib.request.urlopen(r) as resp:
            return json.loads(resp.read() or b"null")

    def rest(self, method, path, body=None):
        return self.req(method, f"{API}/repos/{self.repo}{path}", body)

    def all(self, path):
        out, page = [], 1
        while True:
            sep = "&" if "?" in path else "?"
            items = self.rest("GET", f"{path}{sep}per_page=100&page={page}")
            out += items
            if len(items) < 100:
                return out
            page += 1

    def graphql(self, query, **variables):
        return self.req("POST", f"{API}/graphql", {"query": query, "variables": variables})


def closing_issues(gh, pr_number):
    owner, name = gh.repo.split("/")
    q = """query($o:String!,$n:String!,$p:Int!){repository(owner:$o,name:$n){pullRequest(number:$p){
           closingIssuesReferences(first:50){nodes{number}}}}}"""
    try:
        d = gh.graphql(q, o=owner, n=name, p=pr_number)
        return {n["number"] for n in d["data"]["repository"]["pullRequest"]["closingIssuesReferences"]["nodes"]}
    except Exception as e:  # progress still updates from issue states
        print(f"warning: could not read linked issues: {e}")
        return set()


# ---------- calculation ----------
def parse_start(desc):
    m = re.search(r"Start:\s*(\d{4}-\d{2}-\d{2})", desc or "")
    return dt.date.fromisoformat(m.group(1)) if m else None


def compute(milestones, issues, treat_closed, today):
    sprints = []
    for m in milestones:
        if not m["title"].startswith("Sprint "):
            continue
        tasks = [i for i in issues
                 if "pull_request" not in i and (i.get("milestone") or {}).get("number") == m["number"]
                 and i.get("state_reason") != "not_planned"]  # dropped tasks leave the count
        done = sum(1 for i in tasks if i["state"] == "closed" or i["number"] in treat_closed)
        total = len(tasks)
        pct = round(100 * done / total) if total else 0
        start = parse_start(m.get("description"))
        end = dt.date.fromisoformat(m["due_on"][:10]) if m.get("due_on") else None
        if total and done == total:
            status = "Done"
        elif start and end and start <= today <= end:
            status = "Active"
        elif end and today > end:
            status = "Overdue"
        else:
            status = "Upcoming"
        sprints.append(dict(number=m["number"], title=m["title"], url=m.get("html_url", ""),
                            start=start, end=end, done=done, total=total, pct=pct, status=status))
    sprints.sort(key=lambda s: s["title"])
    return sprints


def bar(pct, width=10):
    full = round(pct / 100 * width)
    return "▓" * full + "░" * (width - full)


def fmt_date(d):
    return d.strftime("%b %-d") if d else "?"


def render(sprints, trigger, now):
    done = sum(s["done"] for s in sprints)
    total = sum(s["total"] for s in sprints)
    overall = round(100 * done / total) if total else 0
    active = [s for s in sprints if s["status"] in ("Active", "Overdue")]
    icon = {"Done": "✅ Done", "Active": "🔵 Active", "Overdue": "🟠 Overdue", "Upcoming": "⚪ Upcoming"}
    lines = [
        "# Sprint progress",
        "",
        f"**Overall: {overall}%** {bar(overall, 20)} ({done} of {total} tasks)",
        "",
    ]
    for s in active:
        lines.append(f"**{s['status']} now: {s['title']}: {s['pct']}%** {bar(s['pct'])} "
                     f"({s['done']} of {s['total']}, ends {fmt_date(s['end'])})")
    if active:
        lines.append("")
    lines += ["| Sprint | Dates | Status | Progress | Tasks |", "|---|---|---|---|---|"]
    for s in sprints:
        name = f"[{s['title']}]({s['url']})" if s["url"] else s["title"]
        lines.append(f"| {name} | {fmt_date(s['start'])} to {fmt_date(s['end'])} | {icon[s['status']]} "
                     f"| {bar(s['pct'])} {s['pct']}% | {s['done']}/{s['total']} |")
    lines += ["", f"_Updated {now:%Y-%m-%d %H:%M} UTC after {trigger}. "
              "Progress = closed tasks ÷ all tasks in the sprint. This issue is rewritten automatically; "
              "don't edit it by hand._"]
    return "\n".join(lines), overall


def pr_comment(sprints, affected, overall):
    rows = [s for s in sprints if s["number"] in affected] or \
           [s for s in sprints if s["status"] in ("Active", "Overdue")]
    lines = ["**Sprint progress after this merge**", ""]
    for s in rows:
        lines.append(f"- {s['title']}: **{s['pct']}%** {bar(s['pct'])} ({s['done']} of {s['total']} tasks)")
    lines.append(f"- Overall plan: **{overall}%**")
    return "\n".join(lines)


# ---------- main ----------
def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--mock", help="JSON file with milestones, issues and optional event, for local tests")
    a = ap.parse_args()
    now = dt.datetime.now(dt.timezone.utc)
    today = dt.date.fromisoformat(os.environ["TODAY"]) if os.environ.get("TODAY") else now.date()

    if a.mock:
        data = json.load(open(a.mock))
        milestones, issues, event = data["milestones"], data["issues"], data.get("event", {})
        gh = None
    else:
        gh = GitHub(os.environ["GITHUB_REPOSITORY"], os.environ["GITHUB_TOKEN"])
        milestones = gh.all("/milestones?state=all")
        issues = gh.all("/issues?state=all")
        event = json.load(open(os.environ["GITHUB_EVENT_PATH"])) if os.environ.get("GITHUB_EVENT_PATH") else {}

    pr = event.get("pull_request")
    treat_closed, affected, trigger = set(), set(), "a manual run"
    if pr and pr.get("merged"):
        trigger = f"PR #{pr['number']} was merged"
        treat_closed = set(event.get("closing_issues", [])) if a.mock else closing_issues(gh, pr["number"])
        by_num = {i["number"]: i for i in issues}
        affected = {(by_num.get(n, {}).get("milestone") or {}).get("number") for n in treat_closed}
        if pr.get("milestone"):
            affected.add(pr["milestone"]["number"])
        affected.discard(None)
    elif event.get("issue"):
        trigger = f"task #{event['issue']['number']} was {event.get('action', 'updated')}"

    sprints = compute(milestones, issues, treat_closed, today)
    body, overall = render(sprints, trigger, now)
    comment = pr_comment(sprints, affected, overall) if pr and pr.get("merged") else None

    if a.mock:
        print(body)
        if comment:
            print("\n--- PR comment ---\n" + comment)
        return

    tracker = [i for i in issues if "pull_request" not in i and i["state"] == "open"
               and any(l["name"] == PROGRESS_LABEL for l in i.get("labels", []))]
    if tracker:
        gh.rest("PATCH", f"/issues/{tracker[0]['number']}", {"body": body})
        print(f"updated progress issue #{tracker[0]['number']}")
    else:
        new = gh.rest("POST", "/issues", {"title": "Sprint progress", "body": body, "labels": [PROGRESS_LABEL]})
        print(f"created progress issue #{new['number']}; pin it from the issue page so it stays on top")
    if comment:
        gh.rest("POST", f"/issues/{pr['number']}/comments", {"body": comment})
        print(f"commented on PR #{pr['number']}")


if __name__ == "__main__":
    main()
