"""Tell the owner of the repository when the weekly update needs a person.

    python scripts/auto_report.py --repo OWNER/REPO --run ADDRESS --plan plan

If a step failed, everything is tried once more before the owner hears of it,
because most failures come from a server that did not answer. After that, one
issue stays open for as long as something needs attention, and is closed when
everything is in order again. It is in Bengali, like the program.

This script also keeps the weekly schedule alive, which GitHub switches off after 60
days without a change in the repository.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import os
import subprocess
import sys
import time
from datetime import UTC, datetime
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from scripts.auto_update import SHOWN, load, summary

TITLE = "অটোমেটিক আপডেট: আপনার নজর দরকার"
STEPS = {
    "check": "নতুন সংস্করণ খোঁজা", "build": "প্রোগ্রাম তৈরি ও পরীক্ষা", "install": "অন্য কম্পিউটারে ইনস্টল করে দেখা",
    "publish": "স্বাক্ষর ও প্রকাশ",
}  # fmt: skip
BUSY_DAYS = 45


def failures(jobs: dict[str, str]) -> list[str]:
    return [name for name in STEPS if jobs.get(name) in ("failure", "cancelled")]


def worth_another_try(jobs: dict[str, str], has_key: bool, second: bool) -> bool:
    failed = failures(jobs)
    if second or not failed or "cancelled" in jobs.values():  # the owner may have stopped it
        return False
    return failed != ["publish"] or has_key


def describe(jobs: dict[str, str], plan: dict, rejected: dict[str, str], has_key: bool, run: str, second: bool = False) -> str:
    """The text of the issue, or nothing if all is well."""
    parts = []
    failed = failures(jobs)
    if failed == ["publish"] and not has_key:
        parts.append(
            "**স্বাক্ষরের কী বসানো নেই।** নতুন সংস্করণ তৈরি ও পরীক্ষা হয়ে আছে, কিন্তু প্রকাশ করা যায়নি।\n\n"
            "Settings → Secrets and variables → Actions → New repository secret-এ গিয়ে `UPDATE_SIGNING_KEY` নামে "
            "কী ফাইলের পুরো লেখাটি বসান। তারপর Actions → Weekly update → Run workflow চাপুন।"
        )
    elif failed:
        parts.append(
            f"**এই সপ্তাহের আপডেট শেষ হয়নি।** {'দুবার চেষ্টা করা হয়েছে। ' if second else ''}যে ধাপে আটকেছে: {STEPS[failed[0]]}। ব্যবহারকারীদের কিছু হয়নি, তাঁদের কাছে "
            "আগের সংস্করণই আছে। আগামী সপ্তাহে নিজে থেকে আবার চেষ্টা হবে।"
        )
    if rejected:
        lines = [f"- {SHOWN.get(name, name)}: {summary(plan['groups'].get(name, {}).get('changes', []))}" for name in rejected]
        parts.append(
            "**এই নতুন সংস্করণগুলো পরীক্ষায় টেকেনি, তাই বাদ দেওয়া হয়েছে:**\n\n" + "\n".join(lines) + "\n\nবাকি সব আপডেট ঠিকমতো চলছে।"
        )
    if plan.get("beyond"):
        lines = [f"- {item['name']} {item['version']}" for item in plan["beyond"]]
        parts.append(
            "**বড় পরিবর্তনের নতুন সংস্করণ বেরিয়েছে:**\n\n" + "\n".join(lines) + "\n\nএগুলো নিতে প্রোগ্রামেও বদল লাগতে পারে, "
            "তাই নিজে থেকে নেওয়া হয়নি। এখনকার সংস্করণ চলতে থাকবে।"
        )
    if not parts:
        return ""
    return "\n\n".join([*parts, f"[এবারের পুরো বিবরণ]({run})"])


def gh(*arguments: str) -> str:
    return subprocess.run(["gh", *arguments], check=True, capture_output=True, text=True, encoding="utf-8").stdout


def update_issue(repo: str, text: str, run: str) -> None:
    # Not with --search: the search index is slow, and may not know Bengali words.
    found = json.loads(gh("issue", "list", "--repo", repo, "--state", "open", "--limit", "500", "--json", "number,title,body"))
    issue = next((item for item in found if item["title"] == TITLE), None)
    if not text:
        if issue:
            gh("issue", "close", str(issue["number"]), "--repo", repo, "--comment", f"সব আবার ঠিক আছে। [বিবরণ]({run})")
        return
    mark = f"<!-- {hashlib.sha256(text.replace(run, '').encode()).hexdigest()[:16]} -->"
    body = f"{text}\n\n{mark}"
    if issue is None:
        gh("issue", "create", "--repo", repo, "--title", TITLE, "--body", body)
    elif mark not in issue["body"]:  # something new, so the owner gets a message
        gh("issue", "edit", str(issue["number"]), "--repo", repo, "--body", body)
        gh("issue", "comment", str(issue["number"]), "--repo", repo, "--body", "নতুন খবর আছে, ওপরের লেখাটি বদলানো হয়েছে।")


def keep_schedule(repo: str) -> None:
    def git(*arguments: str) -> str:
        return subprocess.run(["git", *arguments], check=True, capture_output=True, text=True).stdout.strip()

    last = datetime.fromtimestamp(int(git("log", "-1", "--format=%ct", "origin/main")), UTC)
    if (datetime.now(UTC) - last).days >= BUSY_DAYS:
        git("checkout", "-B", "main", "origin/main")
        git("commit", "--allow-empty", "--message", "Weekly check: everything is up to date")
        git("push", "origin", "HEAD:main")
    gh("api", "--method", "PUT", f"repos/{repo}/actions/workflows/update.yml/enable")


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--repo", required=True)
    parser.add_argument("--run", required=True)
    parser.add_argument("--plan", type=Path, required=True)
    parser.add_argument("--second", action="store_true", help="this was already the second try")
    parser.add_argument("--force", action="store_true", help="pass on that a release was asked for")
    arguments = parser.parse_args()
    jobs = {name: job["result"] for name, job in json.loads(os.environ["JOBS"]).items()}
    path = arguments.plan / "plan.json"
    plan = load(path) if path.exists() else {"groups": {}, "beyond": []}
    rejected = json.loads(os.environ.get("REJECTED") or "{}")
    has_key = os.environ.get("HAS_KEY") == "true"
    if worth_another_try(jobs, has_key, arguments.second):
        print(f"{failures(jobs)[0]} failed. Trying everything once more in ten minutes.", flush=True)
        time.sleep(600)
        force = f"force={str(arguments.force).lower()}"
        gh("workflow", "run", "update.yml", "--repo", arguments.repo, "--ref", "main", "--field", "second=true", "--field", force)
    else:
        text = describe(jobs, plan, rejected, has_key, arguments.run, arguments.second)
        print(text or "Nothing needs attention.")
        update_issue(arguments.repo, text, arguments.run)
    keep_schedule(arguments.repo)


if __name__ == "__main__":
    main()
