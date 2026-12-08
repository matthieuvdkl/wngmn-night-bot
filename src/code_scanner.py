#!/usr/bin/env python3
"""
WNGMN Night Bot — Code Scanner (N1: audit only)

Scan WNGMN repo for code quality, security, dead code.
Generate PRs on isolated branches. Never merges to main/develop without human approval.

Usage: python code_scanner.py --output-dir /wngmn-nightbot/docs --token $GITHUB_TOKEN
"""
import sys
import os
from datetime import datetime
from pathlib import Path
from dataclasses import dataclass, asdict
from typing import List, Dict, Any

# GitHub env vars (set by Actions)
GH_TOKEN = os.getenv("GITHUB_TOKEN")
if not GH_TOKEN:
    print("❌ ERROR: GITHUB_TOKEN required. Set via environment.")
    sys.exit(1)

# Output dir for reports
OUTPUT_DIR = Path(os.environ.get("WNGMN_OUTPUT_DIR", "/wngmn-nightbot/docs"))
OUTPUT_DIR.mkdir(parents=True, exist_ok=True)

# Repo path (from checkout root)
REPO_ROOT = Path("/wngmn-nightbot")  # Ajuster selon le repo source

print("=== WNGMN Night Bot Audit ==="  )
print(f"Date: {datetime.now().strftime('%Y-%m-%d %H:%M:%S')}")
print(f"Output dir: {OUTPUT_DIR}")


@dataclass
class AuditResult:
    file_path: str
    category: str
    severity: str
    message: str
    line: int = 0
    fix_suggestion: str = ""


def log(msg: str):
    print(f"[NIGHT] {msg}")


def write_report(results: List[AuditResult]) -> str:
    report_path = OUTPUT_DIR / "WNGMN-night-audit.md"
    
    lines = [
        "# WNGMN Night Audit Report",
        f"**Date**: {datetime.now().strftime('%Y-%m-%d %H:%M:%S UTC+1')}",
        f"**Status**: {'✅ Clean' if not results else '⚠️ Issues found'}",
        "",
        "## Summary",
        "",
    ]
    
    by_severity = {}
    for r in results:
        sev = r.severity
        by_severity[sev] = by_severity.get(sev, 0) + 1
    
    lines.append(f"- Total issues: {len(results)}")
    lines.append(f"- Critical ({by_severity.get('critical', 0)}): {by_severity.get('critical', 0)}")
    lines.append(f"- Warning ({by_severity.get('warning', 0)}): {by_severity.get('warning', 0)}")
    lines.append(f"- Info ({by_severity.get('info', 0)}): {by_severity.get('info', 0)}")
    
    if results:
        lines.extend([
            "", "## Issues",
            ""
        ])
        
        for r in results[:20]:  # Limit to first 20 issues
            lines.append(f"### [{r.severity.upper()}] `{r.file_path.split('/')[-1]}`")
            lines.append("")
            if r.line:
                lines.append(f"- **Line** {r.line}: {r.message}")
            else:
                lines.append(f"- **{r.category}**: {r.message}")
            if r.fix_suggestion:
                lines.append(f"- **Fix**: {r.fix_suggestion}")
            lines.extend(["", ""])
    
    report_path.write_text("\n".join(lines))
    print(f"📄 Report written to: {report_path}")
    return str(report_path)


def scan_linting() -> List[AuditResult]:
    """Run basic linting (typos, style issues)."""
    results = []
    log("Running linting checks...")
    
    # Basic checks on .ts/.js/.py files if they exist in repo
    for ext in ["*.ts", "*.js", "*.tsx", "*.jsx", "*.py"]:
        import glob
        files = glob.glob(f"{REPO_ROOT}/**/*{ext}", recursive=True)
        for fpath in files[:10]:  # Limit to first 10 per extension
            try:
                content = open(fpath).read()
                
                # Typos / common mistakes
                if "TODO" in content or "FIXME" in content:
                    lines = content.split("\n")
                    for i, line in enumerate(lines, 1):
                        if "TODO" in line or "FIXME" in line:
                            results.append(AuditResult(
                                file_path=str(fpath),
                                category="lint",
                                severity="info",
                                message=f"Found TODO/FIXME comment",
                                line=i,
                                fix_suggestion="Remove or convert to proper JIRA ticket reference"
                            ))
                
                # Dead code (console.log in prod)
                pattern = r"console\\.(log|debug|warn)\\(["
                
                import re
                if re.search(pattern, content):
                    lines = content.split("\n")
                    for i, line in enumerate(lines, 1):
                        if "console." in line and not ("test" in fpath.lower() or "spec" in fpath.lower()):
                            results.append(AuditResult(
                                file_path=str(fpath),
                                category="dead-code",
                                severity="warning",
                                message="Console.log in production code",
                                line=i,
                                fix_suggestion="Remove console logs before merge to main"
                            ))
                
            except Exception as e:
                pass
    
    return results


def scan_security() -> List[AuditResult]:
    """Run basic security checks (hardcoded secrets, unsafe imports)."""
    results = []
    log("Running security checks...")
    
    import re
    
    for fpath in Path(f"{REPO_ROOT}").rglob("*.{ts,js,py,cjs,mjs}"):
        try:
            content = open(fpath).read()
            
            # Hardcoded secrets (API keys, tokens)
            secret_patterns = [
                (r"(AKIA[0-9A-Z]{16})", "AWS Access Key"),
                (r"[\"'](sk_live_|pk_live_)[\"'][A-Za-z0-9]{32,}", "Stripe API key"),
                (r"[\"'](api[_-]?key|apikey)[\"']\s*:\s*[\"\'][^\"\']+[\"\']", "Hardcoded API key"),
                (r"(password|passwd|pwd)\s*=\s*[\"\'][^\"\']+[\"\']", "Hardcoded password"),
            ]
            
            for pattern, desc in secret_patterns:
                if re.search(pattern, content, re.IGNORECASE):
                    lines = content.split("\n")
                    for i, line in enumerate(lines, 1):
                        results.append(AuditResult(
                            file_path=str(fpath),
                            category="security",
                            severity="critical",
                            message=f"Possible {desc} detected!",
                            line=i,
                            fix_suggestion="NEVER commit secrets to repo. Use env vars."
                        ))
            
            # Insecure random (Math.random in crypto)
            if "Math.random()" in content and ("crypto" not in fpath.lower() or ".test." not in str(fpath)):
                results.append(AuditResult(
                    file_path=str(fpath),
                    category="security",
                    severity="critical",
                    message="Insecure random (Math.random()) used for crypto",
                    line=0,
                    fix_suggestion="Use crypto module with proper seeding"
                ))
                
        except Exception:
            pass
    
    return results


def scan_dead_code() -> List[AuditResult]:
    """Detect unused imports and dead functions."""
    results = []
    log("Scanning for dead code...")
    
    import re
    
    for fpath in Path(f"{REPO_ROOT}").rglob("*.{ts,js,py}"):
        try:
            content = open(fpath).read()
            lines = content.split("\n")
            
            # Unused imports (simplified check)
            import_section = ""
            for i, line in enumerate(lines[:50], 1):  # Imports usually first 50 lines
                if not line.strip().startswith("import") and not line.strip().startswith("from"):
                    break
                import_section += line
            
            if "import " in import_section:
                unused_patterns = [
                    r"^\s*import\s+[_a-zA-Z]",  # Named imports that are never used
                ]
                
                for pattern in unused_patterns:
                    matches = re.findall(pattern, import_section)
                    if matches and not any("node_modules" in str(m) for m in matches):
                        results.append(AuditResult(
                            file_path=str(fpath),
                            category="dead-code",
                            severity="info",
                            message="Potentially unused import detected",
                            line=1,  # Approximate
                            fix_suggestion="Remove unused imports"
                        ))
                
            # Functions that exist once but never called (simplified)
            if f"function " in content or f"def " in content:
                func_def_count = len(re.findall(r"(?:^|\s)(?:const |let |var )?(?:async\s+)?(?:function|const|let|var)\s+(\w+)", content))
                func_call_count = len(re.findall(r"(?<!\w)\1(?!\w)", content))  # Self-match (approximation)
                
                if func_def_count > 0 and func_def_count != func_call_count:
                    # This is a weak heuristic, skip for now to avoid false positives
                    pass
                    
        except Exception:
            pass
    
    return results


def main():
    log("Starting WNGMN Night Bot audit...")
    print(f"Repo root: {REPO_ROOT}")
    
    all_results = []
    
    # Run all checks
    lint_results = scan_linting()
    sec_results = scan_security()
    dead_code_results = scan_dead_code()
    
    all_results.extend(lint_results)
    all_results.extend(sec_results)
    all_results.extend(dead_code_results)
    
    # Dedupe (same file + line + category)
    seen = set()
    unique_results = []
    for r in all_results:
        key = (r.file_path, r.line, r.category, r.message[:50])
        if key not in seen:
            seen.add(key)
            unique_results.append(r)
    
    # Write report
    report_path = write_report(unique_results)
    print(f"\n✅ Audit complete: {len(unique_results)} issues found")
    
    return 0 if not unique_results else 1


if __name__ == "__main__":
    sys.exit(main())
