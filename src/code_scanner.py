#!/usr/bin/env python3
"""
WNGMN Night Bot — Code Scanner (N1: audit only)

Scan the covershift-box repo for code quality, security issues, and dead code.
Generates a markdown report. Never modifies source code directly.

Usage: python code_scanner.py
Reads WNGMN_REPO (default: /wngmn-nightbot) and WNGMN_OUTPUT_DIR (default: /wngmn-nightbot/docs)
"""
import sys
import os
import re
import glob
import json
from datetime import datetime
from pathlib import Path
from dataclasses import dataclass
from typing import List

# ---------------------------------------------------------------------------
# Config from environment
# ---------------------------------------------------------------------------
GH_TOKEN = os.getenv("GITHUB_TOKEN", "")  # Not strictly needed for scanning, but present in CI
OUTPUT_DIR = Path(os.environ.get("WNGMN_OUTPUT_DIR", "/wngmn-nightbot/docs"))
REPO_ROOT = Path(os.environ.get("WNGMN_REPO", "/wngmn-nightbot"))

OUTPUT_DIR.mkdir(parents=True, exist_ok=True)


def log(msg: str):
    print(f"[NIGHT] {msg}")


print("=== WNGMN Night Bot Audit ===")
print(f"Date: {datetime.now().strftime('%Y-%m-%d %H:%M:%S')}")
print(f"Repo: {REPO_ROOT}")
print(f"Output: {OUTPUT_DIR}")


# ---------------------------------------------------------------------------
# Data model
# ---------------------------------------------------------------------------
@dataclass
class AuditResult:
    file_path: str
    category: str       # e.g. lint, security, dead-code
    severity: str       # critical | warning | info
    message: str
    line: int = 0
    fix_suggestion: str = ""


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------
def all_source_files() -> List[Path]:
    """Return all JS/TS/Python source files, excluding node_modules, dist, .git."""
    patterns = ["*.js", "*.mjs", "*.cjs", "*.ts", "*.tsx", "*.jsx", "*.py"]
    files = []
    for pattern in patterns:
        files.extend(glob.glob(str(REPO_ROOT / "**" / pattern), recursive=True))
    # Filter out common non-source dirs
    filtered = []
    for f in files:
        if any(seg in f for seg in ["/node_modules/", "/dist/", "/build/", "/.git/", "/vendor/", "/coverage/"]):
            continue
        filtered.append(Path(f))
    return filtered


def read_file(path: Path) -> str:
    try:
        return path.read_text(encoding="utf-8", errors="ignore")
    except Exception:
        return ""


def line_number(content: str, needle: str) -> int:
    """Return 1-based line number of first occurrence, or 0."""
    for i, line in enumerate(content.splitlines(), 1):
        if needle in line:
            return i
    return 0


# ---------------------------------------------------------------------------
# 1. LINTING: TODO/FIXME, console.log, debugger
# ---------------------------------------------------------------------------
def scan_linting() -> List[AuditResult]:
    results = []
    log("Running linting checks...")

    for fpath in all_source_files():
        content = read_file(fpath)
        if not content:
            continue

        rel = str(fpath.relative_to(REPO_ROOT))
        is_test = any(k in fpath.name.lower() for k in ["test", "spec", "qa-sql"])

        # TODO/FIXME
        for match in re.finditer(r"(TODO|FIXME|HACK):", content, re.IGNORECASE):
            line = content[:match.start()].count("\n") + 1
            results.append(AuditResult(
                file_path=rel,
                category="lint",
                severity="info",
                message=f"Found {match.group(1)} comment",
                line=line,
                fix_suggestion="Remove or convert to a ticket reference"
            ))

        # console.log in non-test code
        if not is_test:
            for i, line in enumerate(content.splitlines(), 1):
                stripped = line.strip()
                if re.search(r"\bconsole\.(log|debug|warn)\s*\(", stripped) and not stripped.startswith("//"):
                    # Allow in obvious debug-only functions
                    results.append(AuditResult(
                        file_path=rel,
                        category="lint",
                        severity="warning",
                        message="Console.log / console.debug in production code",
                        line=i,
                        fix_suggestion="Remove or replace with a logger"
                    ))

        # debugger statements
        for i, line in enumerate(content.splitlines(), 1):
            if re.search(r"\bdebugger\s*;", line) and not line.strip().startswith("//"):
                results.append(AuditResult(
                    file_path=rel,
                    category="lint",
                    severity="warning",
                    message="Debugger statement left in code",
                    line=i,
                    fix_suggestion="Remove debugger statement"
                ))

    return results


# ---------------------------------------------------------------------------
# 2. SECURITY: hardcoded secrets, insecure patterns
# ---------------------------------------------------------------------------
def scan_security() -> List[AuditResult]:
    results = []
    log("Running security checks...")

    secret_patterns = [
        (r"(?i)aws_access_key_id\s*[:=]\s*['\"]?([A-Z0-9]{20})", "AWS Access Key ID"),
        (r"(?i)aws_secret_access_key\s*[:=]\s*['\"]?([A-Za-z0-9/+=]{40})", "AWS Secret Access Key"),
        (r"sk_live_[0-9a-zA-Z]{24,}", "Stripe live API key"),
        (r"rk_live_[0-9a-zA-Z]{24,}", "Stripe restricted API key"),
        (r"(?i)(api[_-]?key|apikey|secret|token)\s*[:=]\s*['\"]([A-Za-z0-9_\-]{32,})['\"]", "Possible hardcoded secret"),
    ]

    for fpath in all_source_files():
        content = read_file(fpath)
        if not content:
            continue
        rel = str(fpath.relative_to(REPO_ROOT))

        for pattern, desc in secret_patterns:
            for match in re.finditer(pattern, content):
                line = content[:match.start()].count("\n") + 1
                # Don't flag if it looks like a placeholder
                val = match.group(0)
                if "YOUR_" in val.upper() or "PLACEHOLDER" in val.upper() or "REPLACE_ME" in val.upper():
                    continue
                results.append(AuditResult(
                    file_path=rel,
                    category="security",
                    severity="critical",
                    message=f"Possible {desc} detected",
                    line=line,
                    fix_suggestion="Never commit secrets. Use environment variables."
                ))

        # Math.random() for anything crypto-like
        if re.search(r"\bMath\.random\s*\(", content) and not is_test_path(fpath):
            # Math.random is fine for non-security uses; flag only when in auth/session context
            for i, line in enumerate(content.splitlines(), 1):
                if re.search(r"Math\.random\s*\(", line):
                    ctx = content[max(0, content.find(line) - 200):content.find(line) + 200].lower()
                    if any(k in ctx for k in ["token", "session", "auth", "secret", "password", "uuid", "crypto"]):
                        results.append(AuditResult(
                            file_path=rel,
                            category="security",
                            severity="critical",
                            message="Math.random() used in a security-sensitive context",
                            line=i,
                            fix_suggestion="Use crypto.randomBytes() / crypto.randomUUID()"
                        ))
                    break

    return results


def is_test_path(path: Path) -> bool:
    name = path.name.lower()
    return any(k in name for k in ["test", "spec", "qa-sql"])


# ---------------------------------------------------------------------------
# 3. DEAD CODE: unused imports (simple heuristic)
# ---------------------------------------------------------------------------
def scan_dead_code() -> List[AuditResult]:
    results = []
    log("Scanning for dead code...")

    for fpath in all_source_files():
        content = read_file(fpath)
        if not content:
            continue
        rel = str(fpath.relative_to(REPO_ROOT))
        lines = content.splitlines()

        # Collect imported identifiers (simple parser)
        imports = []
        in_block = False
        for i, line in enumerate(lines[:200], 1):
            stripped = line.strip()
            if stripped.startswith("import ") or stripped.startswith("from "):
                # Named imports: import { a, b } from '...'
                m = re.match(r"import\s*\{([^}]+)\}", stripped)
                if m:
                    for name in m.group(1).split(","):
                        name = name.strip().split(" as ")[-1].strip()
                        if name and not name.startswith("_"):
                            imports.append((name, i))
                # Default/named: import X from
                m2 = re.match(r"import\s+(\w+)\s+from", stripped)
                if m2:
                    imports.append((m2.group(1), i))
                m3 = re.match(r"import\s+'(\w+)'", stripped)
                if m3:
                    imports.append((m3.group(1), i))
            if "{" in stripped and "}" in stripped and "import" not in stripped:
                pass

        # Check if each imported name is used elsewhere in the file (rough)
        for name, line_no in imports:
            # Count occurrences beyond the import line
            occurrences = 0
            for i, l in enumerate(lines, 1):
                if i == line_no:
                    continue
                if re.search(rf"\b{re.escape(name)}\b", l):
                    occurrences += 1
            if occurrences == 0:
                results.append(AuditResult(
                    file_path=rel,
                    category="dead-code",
                    severity="info",
                    message=f"Possibly unused import: '{name}'",
                    line=line_no,
                    fix_suggestion="Remove unused import"
                ))

    return results


# ---------------------------------------------------------------------------
# Report
# ---------------------------------------------------------------------------
def write_report(results: List[AuditResult]) -> str:
    report_path = OUTPUT_DIR / "WNGMN-night-audit.md"

    by_sev = {"critical": 0, "warning": 0, "info": 0}
    for r in results:
        by_sev[r.severity] = by_sev.get(r.severity, 0) + 1

    lines = [
        "# WNGMN Night Audit Report",
        f"**Date**: {datetime.now().strftime('%Y-%m-%d %H:%M:%S UTC+1')}",
        f"**Status**: {'✅ Clean' if not results else '⚠️ ' + str(len(results)) + ' issues found'}",
        "",
        "## Summary",
        "",
        f"- Total: **{len(results)}**",
        f"- Critical: **{by_sev['critical']}**",
        f"- Warning: **{by_sev['warning']}**",
        f"- Info: **{by_sev['info']}**",
        "",
    ]

    if results:
        # Group by severity
        for sev in ["critical", "warning", "info"]:
            subset = [r for r in results if r.severity == sev]
            if not subset:
                continue
            lines.append(f"## {sev.upper()} ({len(subset)})")
            lines.append("")
            for r in subset[:30]:
                rel = r.file_path.relative_to(REPO_ROOT) if str(r.file_path).startswith(str(REPO_ROOT)) else r.file_path
                loc = f" (line {r.line})" if r.line else ""
                lines.append(f"### `{rel}`{loc}")
                lines.append(f"- **{r.category}**: {r.message}")
                if r.fix_suggestion:
                    lines.append(f"- **Fix**: {r.fix_suggestion}")
                lines.append("")
            if len(subset) > 30:
                lines.append(f"_... and {len(subset) - 30} more_")
                lines.append("")
    else:
        lines.append("No issues found. Repository looks clean.")

    report_path.write_text("\n".join(lines))
    log(f"Report written: {report_path}")
    return str(report_path)


# ---------------------------------------------------------------------------
# Main
# ---------------------------------------------------------------------------
def main():
    log("Starting WNGMN Night Bot audit...")

    results = []
    results.extend(scan_linting())
    results.extend(scan_security())
    results.extend(scan_dead_code())

    # Dedupe
    seen = set()
    unique = []
    for r in results:
        key = (r.file_path, r.line, r.category, r.message[:50])
        if key not in seen:
            seen.add(key)
            unique.append(r)

    write_report(unique)
    # Also write JSON for the PR generator
    json_path = OUTPUT_DIR / "audit-results.json"
    json_path.write_text(json.dumps([
        {
            "file_path": r.file_path,
            "category": r.category,
            "severity": r.severity,
            "message": r.message,
            "line": r.line,
            "fix_suggestion": r.fix_suggestion
        }
        for r in unique
    ], indent=2))
    print(f"JSON summary written: {json_path}")
    print(f"\n✅ Audit complete: {len(unique)} issues found")
    # Exit 0 always: this is a report generator, not a gate
    return 0


if __name__ == "__main__":
    sys.exit(main())
