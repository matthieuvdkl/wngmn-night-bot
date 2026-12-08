#!/usr/bin/env python3
"""
WNGMN Night Bot — PR Generator

Génère des commits/PRs basés sur les résultats d'audit.
Toujours vers une branche isolée : nightbot-optimize-YYYY-MM-DD

Usage: python pr_generator.py --token $GITHUB_TOKEN --base-report /wngmn-nightbot/docs/WNGMN-night-audit.md
"""
import sys
import os
from datetime import datetime, timedelta
from pathlib import Path
from dataclasses import dataclass
import hashlib

OUTPUT_DIR = Path(os.environ.get("WNGMN_OUTPUT_DIR", "/wngmn-nightbot/docs"))
REPORT_PATH = OUTPUT_DIR / "WNGMN-night-audit.md"

# GitHub token (set by Actions)
GITHUB_TOKEN = os.getenv("GITHUB_TOKEN")
if not GITHUB_TOKEN:
    print("❌ ERROR: GITHUB_TOKEN required. Set via environment.")
    sys.exit(1)


@dataclass
class CommitInfo:
    branch_name: str
    title: str
    body: str
    parent_commit: str = ""  # Hash du commit à partir (si existant)


def log(msg: str):
    print(f"[PR] {msg}")


def get_branch_name() -> str:
    """Generate isolated branch name."""
    today = datetime.now()
    tomorrow = today + timedelta(hours=8)
    return f"nightbot-optimize-{today.strftime('%Y-%m-%d')}"


def read_audit_report(path: Path) -> list:
    """Parse the audit report JSON from previous step."""
    if not path.exists():
        log(f"No audit report found at {path}")
        return []
    
    with open(path) as f:
        return json.load(f)


def generate_commit_message(audit_results: list[dict]) -> tuple[str, str]:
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
    
    # Build title
    critical = severity_counts.get("critical", 0)
    if critical:
        title = f"🔴 Night Bot — {critical} Critical Issue(s) Detected"
    else:
        warning = severity_counts.get("warning", 0)
        info = severity_counts.get("info", 0)
        total = sum(severity_counts.values())
        if total > 10:
            title = f"🔧 Night Bot — {total} Code Issues Found"
        else:
            title = f"✨ Night Bot — Minor improvements suggested ({total})"
    
    # Build body with details
    body_lines = [
        f"{title}",
        "",
        "## Summary",
        "",
        f"- Total issues: {sum(severity_counts.values())}",
        f"- Critical: {critical}",
        f"- Warnings: {severity_counts.get('warning', 0)}",
        f"- Info: {info}",
        "",
    ]
    
    if categories:
        body_lines.extend(["## Issues by Category", ""])
        for cat, count in sorted(categories.items(), key=lambda x: -x[1]):
            body_lines.append(f"- `{cat}`: {count}")
    
    # Add top 10 issues
    if audit_results[:5]:
        body_lines.extend(["", "## Top Issues", ""])
        for r in audit_results[:5]:
            severity_icon = {"critical": "🔴", "warning": "⚠️", "info": "ℹ️"}.get(r.get("severity", ""), "")
            file_rel = r.get("file_path", "").replace("/wngmn-nightbot/", "", 1) or r.get("file_path", "/unknown")
            line = r.get("line", "?")
            message = r.get("message", "No description").strip()[:200]
            
            body_lines.extend([
                f"### {severity_icon} `{file_rel}` (line {line})",
                "",
                f"**{r.get('category', 'general').title()}**: {message}",
                ""
            ])
    
    body_lines.append("")
    body_lines.append("## Proposed Action", "")
    body_lines.append("Review the changes in the diff and approve if they look safe.")
    body_lines.append("Critical issues (secrets, hardcoded credentials) should always be addressed.")
    
    return " ".join(title.split()), "\n".join(body_lines)


def create_git_repo(repo_path: Path = Path("/wngmn-nightbot")):
    """Initialize git repo if needed."""
    import subprocess
    
    # Check if .git exists
    if not (repo_path / ".git").exists():
        log("Initializing git repository...")
        subprocess.run(["git", "init"], cwd=repo_path, check=True)
    
    log(f"Git repo: {repo_path.absolute()}")


def generate_pr(audit_results: list, parent_commit: str = "HEAD") -> dict:
    """Generate a PR with the audit findings."""
    import subprocess
    
    branch_name = get_branch_name()
    title, body = generate_commit_message(audit_results)
    
    log(f"Creating PR: {title}")
    
    # Create branch from HEAD (or parent commit if specified)
    log(f"Branch target: {parent_commit[:7] if parent_commit else 'HEAD'}")
    
    # Write the report file to repo
    REPORT_PATH.parent.mkdir(parents=True, exist_ok=True)
    if not REPORT_PATH.exists():
        log("No audit report found — nothing to commit")
        return {}
    
    with open(REPORT_PATH) as f:
        content = f.read()
    
    # Create PR in GitHub
    pr_url = create_github_pr(
        repo="wngmn-wagons/wngmn",  # Ajuster selon le vrai repo WNGMN
        title=title,
        body=body,
        branch_name=branch_name,
        parent_commit=parent_commit,
        token=GITHUB_TOKEN
    )
    
    if pr_url:
        log(f"✅ PR created: {pr_url}")
        
        return {
            "pr_url": pr_url,
            "title": title,
            "branch": branch_name,
            "audit_issues": len(audit_results),
            "report_path": str(REPORT_PATH)
        }
    else:
        log("❌ Failed to create PR in GitHub")
        return {}


def create_github_pr(
    repo: str,
    title: str,
    body: str,
    branch_name: str,
    parent_commit: str = "HEAD",
    token: str = None
) -> str | None:
    """Create a PR using GitHub API."""
    import requests
    
    if not token:
        return None
    
    api_base = "https://api.github.com"
    
    try:
        # Create branch (if parent_commit exists)
        if parent_commit:
            log(f"Creating branch {branch_name} from {parent_commit[:7]}...")
            create_url = f"{api_base}/repos/{repo}/git/refs"
            
            data = {
                "ref": f"refs/heads/{branch_name}",
                "sha": parent_commit
            }
            
            response = requests.post(create_url, json=data, headers={"Authorization": f"token {token}"})
            
            if response.status_code != 201:
                log(f"Failed to create branch: HTTP {response.status_code}")
                return None
            
            branch_sha = response.json().get("sha")
            log(f"Branch SHA: {branch_sha[:7]}")
        
        # Create PR
        pr_url = f"{api_base}/repos/{repo}/pulls"
        
        data = {
            "title": title,
            "body": body,
            "head": branch_name,
            "base": "main",  # Target branch
            "maintainer_can_modify": True
        }
        
        response = requests.post(pr_url, json=data, headers={"Authorization": f"token {token}"})
        
        if response.status_code in [201, 202]:
            return response.json().get("html_url")
        else:
            log(f"Failed to create PR: {response.text[:200]}")
            return None
            
    except Exception as e:
        log(f"Exception creating PR: {e}")
        return None


def main():
    """Main entry point for PR generator."""
    import json
    
    log("=== WNGMN Night Bot — PR Generator ===")
    print(f"Date: {datetime.now().strftime('%Y-%m-%d %H:%M:%S')}")
    
    # Step 1: Check if audit report exists
    if not REPORT_PATH.exists():
        log("No audit report found. Run code_scanner.py first.")
        sys.exit(0)
    
    with open(REPORT_PATH) as f:
        try:
            audit_results = json.load(f)
        except json.JSONDecodeError:
            log("Audit report is not valid JSON — regenerating from text...")
            # Fallback to text parsing if needed
            audit_results = []
    
    # Step 2: Get parent commit (from previous build or HEAD)
    try:
        result = subprocess.run(
            ["git", "rev-parse", "--quiet", "--verify", "FETCH_HEAD^{commit}"],
            cwd="/wngmn-nightbot",
            capture_output=True,
            text=True
        )
        
        if result.returncode == 0:
            parent_commit = result.stdout.strip()
            log(f"Using previous build as base (SHA: {parent_commit[:7]})")
        else:
            parent_commit = "HEAD"
            log("Using HEAD as base (no previous build)")
            
    except Exception as e:
        log(f"Could not get parent commit: {e}")
        parent_commit = "HEAD"
    
    # Step 3: Generate PR
    pr_data = generate_pr(audit_results, parent_commit)
    
    if pr_data:
        print(f"\n✅ SUCCESS: {pr_data['pr_url']}")
        return 0
    else:
        print("\n❌ FAILED to create PR — check logs above")
        return 1


if __name__ == "__main__":
    import requests
    sys.exit(main())
