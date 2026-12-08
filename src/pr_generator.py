#!/usr/bin/env python3
"""
WNGMN Night Bot — PR Generator

Crée une PR sur covershift-box avec les findings de l'audit.
Toujours vers une branche isolée nightbot-optimize-YYYY-MM-DD.

Requirements: the repo must be a clone of covershift-box with git installed.
Usage: python pr_generator.py
Reads: WNGMN_OUTPUT_DIR/audit-results.json
Env: WNGMN_REPO, GITHUB_TOKEN
"""
import sys
import os
import json
import subprocess
from datetime import datetime, timedelta
from pathlib import Path
from dataclasses import dataclass

OUTPUT_DIR = Path(os.environ.get("WNGMN_OUTPUT_DIR", "/wngmn-nightbot/docs"))
RESULTS_PATH = OUTPUT_DIR / "audit-results.json"
REPORT_PATH = OUTPUT_DIR / "WNGMN-night-audit.md"

# GitHub token (set by Actions)
GITHUB_TOKEN = os.getenv("GITHUB_TOKEN", "")
if not GITHUB_TOKEN:
    print("❌ ERROR: GITHUB_TOKEN required. Set via environment.")
    sys.exit(1)


def log(msg: str):
    print(f"[PR] {msg}")


def get_branch_name() -> str:
    """Generate isolated branch name."""
    today = datetime.now()
    return f"nightbot-optimize-{today.strftime('%Y-%m-%d')}"


def load_results() -> list:
    """Load audit results from JSON."""
    if not RESULTS_PATH.exists():
        log(f"No audit results JSON at {RESULTS_PATH}")
        # Fallback: try to parse the markdown if JSON missing
        if REPORT_PATH.exists():
            log("Falling back to markdown report (no results)")
        return []

    with open(RESULTS_PATH) as f:
        return json.load(f)


def generate_pr_content(audit_results: list) -> tuple[str, str]:
    """Generate PR title and body from audit findings."""
    if not audit_results:
        return "Night Bot Audit — No Issues Found", "No code issues detected. Repository is clean."

    severity_counts = {}
    categories = {}

    for r in audit_results:
        sev = r.get("severity", "unknown").lower()
        cat = r.get("category", "general").lower()
        severity_counts[sev] = severity_counts.get(sev, 0) + 1
        categories[cat] = categories.get(cat, 0) + 1

    critical = severity_counts.get("critical", 0)
    total = sum(severity_counts.values())

    # Title
    if critical:
        title = f"🔴 Night Bot — {critical} Critical Issue(s) Detected"
    elif total > 10:
        title = f"🔧 Night Bot — {total} Code Issues Found"
    else:
        title = f"✨ Night Bot — Minor improvements ({total})"

    # Body
    body_lines = [
        title,
        "",
        "## Summary",
        "",
        f"- Total issues: **{total}**",
        f"- Critical: **{critical}**",
        f"- Warnings: **{severity_counts.get('warning', 0)}**",
        f"- Info: **{severity_counts.get('info', 0)}**",
        "",
    ]

    if categories:
        body_lines.extend(["## Issues by Category", ""])
        for cat, count in sorted(categories.items(), key=lambda x: -x[1]):
            body_lines.append(f"- `{cat}`: {count}")
        body_lines.append("")

    # Top 10 issues
    body_lines.extend(["## Top Issues", ""])
    for r in audit_results[:10]:
        icon = {"critical": "🔴", "warning": "⚠️", "info": "ℹ️"}.get(r.get("severity", ""), "")
        file_rel = r.get("file_path", "/unknown")
        line = r.get("line", "?")
        message = r.get("message", "No description").strip()[:200]
        cat = r.get("category", "general")

        body_lines.extend([
            f"### {icon} `{file_rel}` (line {line})",
            "",
            f"**{cat.title()}**: {message}",
            ""
        ])

    body_lines.extend([
        "## Proposed Action",
        "",
        "Review the changes in the diff and approve if they look safe.",
        "Critical issues (secrets, hardcoded credentials) should always be addressed.",
    ])

    return " ".join(title.split()), "\n".join(body_lines)


def create_branch_with_commit(repo: str, branch_name: str, base_sha: str, files: dict, token: str) -> str | None:
    """Create a branch with commits using the GitHub Contents API.
    files: dict of {path: content_string}
    Returns the branch name on success."""
    import requests

    api_base = "https://api.github.com"
    headers = {"Authorization": f"token {token}", "Accept": "application/vnd.github+json"}

    try:
        # Create branch from base
        resp = requests.post(
            f"{api_base}/repos/{repo}/git/refs",
            json={"ref": f"refs/heads/{branch_name}", "sha": base_sha},
            headers=headers, timeout=10
        )
        if resp.status_code not in [201, 422]:
            log(f"Failed to create branch: HTTP {resp.status_code}")
            return None
        log(f"Branch ready: {branch_name}")

        # Commit each file (or all in one commit using tree API)
        # For simplicity: commit files one by one on top of each other
        last_commit_sha = base_sha
        for path, content in files.items():
            # Get current blob SHA for this path at last_commit
            blob_resp = requests.get(
                f"{api_base}/repos/{repo}/contents/{path}?ref={branch_name}",
                headers=headers, timeout=10
            )
            if blob_resp.status_code == 200:
                # Update existing file
                import base64
                resp = requests.put(
                    f"{api_base}/repos/{repo}/contents/{path}",
                    json={
                        "message": f"Night Bot: add audit report for {path}",
                        "content": base64.b64encode(content.encode()).decode(),
                        "sha": blob_resp.json()["sha"],
                        "branch": branch_name
                    },
                    headers=headers, timeout=10
                )
            else:
                # Create new file
                import base64
                resp = requests.put(
                    f"{api_base}/repos/{repo}/contents/{path}",
                    json={
                        "message": f"Night Bot: add audit report",
                        "content": base64.b64encode(content.encode()).decode(),
                        "branch": branch_name
                    },
                    headers=headers, timeout=10
                )

            if resp.status_code in [200, 201]:
                log(f"  Committed: {path}")
                last_commit_sha = resp.json()["commit"]["sha"]
            else:
                log(f"  Failed to commit {path}: HTTP {resp.status_code}")
                return None

        return branch_name

    except Exception as e:
        log(f"Exception creating branch/commit: {e}")
        return None


def create_github_pr(repo: str, title: str, body: str, branch_name: str, token: str, base_sha: str) -> str | None:
    """Create a PR using GitHub API."""
    import requests

    if not token:
        return None

    api_base = "https://api.github.com"
    headers = {"Authorization": f"token {token}", "Accept": "application/vnd.github+json"}

    try:
        pr_data = {
            "title": title,
            "body": body,
            "head": branch_name,
            "base": "main",
            "maintainer_can_modify": True
        }
        resp = requests.post(f"{api_base}/repos/{repo}/pulls", json=pr_data, headers=headers, timeout=10)
        if resp.status_code in [201, 202]:
            return resp.json().get("html_url")
        else:
            log(f"Failed to create PR: HTTP {resp.status_code} — {resp.text[:200]}")
            return None

    except Exception as e:
        log(f"Exception creating PR: {e}")
        return None


def main():
    log("=== WNGMN Night Bot — PR Generator ===")
    print(f"Date: {datetime.now().strftime('%Y-%m-%d %H:%M:%S')}")

    # Load results
    audit_results = load_results()
    if not audit_results:
        log("No audit results found — nothing to PR")
        return 0

    log(f"Loaded {len(audit_results)} audit findings")

    # Generate PR content
    title, body = generate_pr_content(audit_results)
    branch_name = get_branch_name()
    log(f"Branch: {branch_name}")

    # Get the repo from WNGMN_REPO env or derive from git remote
    repo = "matthieuvdkl/covershift-box"
    try:
        remotes = subprocess.run(
            ["git", "remote", "get-url", "origin"],
            cwd=repo_env or "/wngmn-nightbot",
            capture_output=True, text=True, timeout=5
        )
        if remotes.returncode == 0:
            url = remotes.stdout.strip()
            if "github.com" in url:
                repo = url.rstrip("/").split(".git")[0].split("github.com/")[-1]
                log(f"Using remote repo: {repo}")
    except Exception:
        log("Could not determine remote, using default matthieuvdkl/covershift-box")

    # Get default branch and its SHA
    import requests
    api_base = "https://api.github.com"
    headers = {"Authorization": f"token {GITHUB_TOKEN}", "Accept": "application/vnd.github+json"}

    resp = requests.get(f"{api_base}/repos/{repo}", headers=headers, timeout=10)
    if resp.status_code != 200:
        log(f"Failed to fetch repo info: HTTP {resp.status_code}")
        return 1
    default_branch = resp.json().get("default_branch", "main")
    log(f"Default branch: {default_branch}")

    resp = requests.get(f"{api_base}/repos/{repo}/git/ref/heads/{default_branch}", headers=headers, timeout=10)
    if resp.status_code != 200:
        log(f"Failed to get {default_branch} ref: HTTP {resp.status_code}")
        return 1
    base_sha = resp.json()["object"]["sha"]
    log(f"Base SHA: {base_sha[:7]}")

    # Build files to commit on the bot branch
    report_content = ""
    if REPORT_PATH.exists():
        report_content = REPORT_PATH.read_text()
    results_content = json.dumps(audit_results, indent=2)

    files_to_commit = {
        "docs/nightbot-audit.md": report_content or "# WNGMN Night Audit\n\nNo report generated.",
        "docs/nightbot-audit.json": results_content,
    }

    # Create branch with commits
    branch_created = create_branch_with_commit(repo, branch_name, base_sha, files_to_commit, GITHUB_TOKEN)
    if not branch_created:
        log("Failed to create branch with commits — aborting")
        return 1

    # Create PR
    pr_url = create_github_pr(repo, title, body, branch_name, GITHUB_TOKEN, base_sha)

    if pr_url:
        log(f"✅ PR created: {pr_url}")
        print(f"\n✅ SUCCESS: {pr_url}")
        return 0
    else:
        print("\n❌ FAILED to create PR — check logs above")
        return 1


if __name__ == "__main__":
    sys.exit(main())
