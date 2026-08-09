#!/usr/bin/env python3
"""
NEXUS EYES — lineage retirement check for the vision config-first patch.

Upstream issue #14693 ("Tool-layer env vars defeat config.yaml auxiliary
routing") tracks the browser_vision model-resolution bug. While it is open,
NEXUS carries lineage commit cb00d4bff (config-first _get_vision_model /
_get_extraction_model in tools/browser_tool.py).

RETIREMENT CONTRACT (Pipe, 2026-08-08):

    UPSTREAM CHECK
          |
    Does upstream browser_tool.py itself contain
    the config-first auxiliary model resolution?
          |
       NO --+--> KEEP NEXUS PATCH
          |
         YES
          |
    Test upstream WITHOUT our committed patch
          |
    Vision contract passes?
          |
       NO --+--> KEEP NEXUS PATCH
          |
         YES
          |
    RETIRE NEXUS PATCH

INVARIANT: this check may NEVER modify the live working tree permanently.
It must restore the exact pre-check state whether it passes, fails, or
crashes. Implementation: the guard runs inside a temporary git WORKTREE
checked out at HEAD, where the upstream version of browser_tool.py is
checked out in place of our patch. The live tree is never written to at
any point, so there is nothing to restore — even a hard kill leaves the
live tree untouched. Stale worktrees from crashed runs are pruned on the
next invocation.

Exit codes: 0 = safe to retire, 1 = keep lineage, 2 = could not evaluate.

Usage:
  python3 tools/nexus-eyes-retire-check.py [--upstream-ref origin/main]
"""

import argparse
import os
import shutil
import subprocess
import sys
import tempfile

REPO_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))

LINEAGE_FIX_FILE = "tools/browser_tool.py"


def _lineage_fix_commit() -> str:
    """Find the lineage commit that added the config-first helper.

    Auto-detected via git log -S so the check survives rebases and
    upstream-sync rewrites (the commit SHA is NOT stable — never hardcode
    it). Returns the commit whose parent holds the upstream version of the
    file, or raises if not found.
    """
    out = subprocess.run(
        ["git", "-C", REPO_ROOT, "log", "--format=%H", "-S", "_get_aux_model", "--", LINEAGE_FIX_FILE],
        capture_output=True,
        text=True,
        check=False,
    )
    commit = (out.stdout or "").strip().splitlines()
    if not commit:
        raise RuntimeError("could not locate lineage config-first commit (is the patch present?)")
    return commit[0]


def _git(args: list[str]) -> str:
    out = subprocess.run(
        ["git", "-C", REPO_ROOT, *args],
        capture_output=True,
        text=True,
        check=False,
    )
    return out.stdout.strip()


def _upstream_file_has_config_first(ref: str) -> bool:
    """True only if upstream _get_vision_model reads config.yaml first.

    Precise: pull the upstream function body and require the config read
    inside it (our marker is the _get_aux_model helper; upstream's eventual
    fix may inline cfg_get — accept either). The env-only fallback alone
    (os.getenv only) means NOT fixed.
    """
    content = _git(["show", f"{ref}:tools/browser_tool.py"])
    if not content:
        return False
    # Our patch: _get_vision_model delegates to _get_aux_model.
    if "_get_aux_model(" in content:
        return True
    # Upstream-equivalent: the function body must contain a config read.
    import re

    m = re.search(
        r"def _get_vision_model\(\)[^)]*\):.*?(?=\ndef |\Z)",
        content,
        re.S,
    )
    if not m:
        return False
    body = m.group(0)
    return "cfg_get" in body or "load_config" in body


def _run_guard(worktree: str, image: str, url: str) -> int:
    guard = os.path.join(worktree, "tools", "nexus-eyes-smoke-guard.py")
    cmd = [sys.executable, guard]
    if image:
        cmd += ["--image", image]
    cmd += ["--url", url]
    out = subprocess.run(cmd, capture_output=True, text=True, check=False)
    print(out.stdout)
    if out.stderr:
        print(out.stderr[-500:])
    return out.returncode


def _run_regression_tests(worktree: str) -> int:
    """Run the 9 vision-config-first tests inside the worktree (unpatched)."""
    test_file = os.path.join(worktree, "tests", "tools", "test_browser_vision_config_first.py")
    if not os.path.exists(test_file):
        print(f"[EYES] regression test file missing in worktree: {test_file}")
        return 2
    out = subprocess.run(
        [sys.executable, "-m", "pytest", test_file, "-q"],
        cwd=worktree,
        capture_output=True,
        text=True,
        check=False,
    )
    print(out.stdout[-400:] if out.stdout else "")
    if out.stderr:
        print(out.stderr[-300:])
    return out.returncode


def main() -> int:
    parser = argparse.ArgumentParser(description="NEXUS EYES lineage retire check")
    parser.add_argument("--upstream-ref", default="origin/main")
    parser.add_argument("--image", default="")
    parser.add_argument("--url", default="https://gridnode.network")
    args = parser.parse_args()

    print("=== NEXUS EYES — lineage retirement check ===")
    print(f"[EYES] upstream ref: {args.upstream_ref}")

    has = _upstream_file_has_config_first(args.upstream_ref)
    print(f"[EYES] upstream browser_tool.py config-first? {'YES' if has else 'NO'}")

    if not has:
        print("[EYES] Upstream #14693 NOT fixed yet — keep lineage commit cb00d4bff.")
        return 1

    # Upstream claims a fix. Verify the EYES contract WITHOUT our patch —
    # inside a temporary worktree so the live tree is never modified.
    worktree = None
    try:
        # Prune any stale worktrees from crashed runs first.
        _git(["worktree", "prune"])

        worktree = tempfile.mkdtemp(prefix="nexus-eyes-check-")
        add = subprocess.run(
            ["git", "-C", REPO_ROOT, "worktree", "add", "--detach", worktree, "HEAD"],
            capture_output=True,
            text=True,
            check=False,
        )
        if add.returncode != 0:
            print(f"[EYES] worktree add failed: {add.stderr[-300:]}")
            return 2

        # Swap in the upstream (parent) version of the patched file INSIDE
        # the worktree only. The live tree is untouched.
        fix_commit = _lineage_fix_commit()
        print(f"[EYES] lineage fix commit: {fix_commit[:10]}")

        detach = subprocess.run(
            ["git", "-C", worktree, "checkout", f"{fix_commit}^", "--", LINEAGE_FIX_FILE],
            capture_output=True,
            text=True,
            check=False,
        )
        if detach.returncode != 0:
            print(f"[EYES] detach failed: {detach.stderr[-300:]}")
            return 2

        # Sanity: the file inside the worktree must now be the env-only
        # (upstream) version — the patch must be genuinely absent.
        on_disk = open(os.path.join(worktree, LINEAGE_FIX_FILE), encoding="utf-8").read()
        if "_get_aux_model(" in on_disk:
            print("[EYES] detach did not take effect — aborting.")
            return 2

        # The smoke guard alone is NOT discriminating: with the env var
        # unset, the centralized router reads config.yaml even without our
        # patch, so the guard can pass either way. The 9 regression tests
        # ARE discriminating — they pin the stale-env precedence (config
        # beats env). Run BOTH against the unpatched worktree.
        guard_code = _run_guard(worktree, args.image, args.url)
        test_code = _run_regression_tests(worktree)
        print(f"[EYES] guard exit {guard_code} | regression tests exit {test_code}")

        if guard_code == 0 and test_code == 0:
            print("[EYES] CONTRACT PASSES WITHOUT LINEAGE PATCH — retire cb00d4bff.")
            return 0
        print("[EYES] CONTRACT FAILS WITHOUT LINEAGE PATCH — keep cb00d4bff.")
        return 1
    finally:
        if worktree is not None and os.path.isdir(worktree):
            subprocess.run(
                ["git", "-C", REPO_ROOT, "worktree", "remove", "--force", worktree],
                capture_output=True,
                text=True,
                check=False,
            )
            shutil.rmtree(worktree, ignore_errors=True)
            _git(["worktree", "prune"])


if __name__ == "__main__":
    sys.exit(main())
