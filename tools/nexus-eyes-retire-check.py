#!/usr/bin/env python3
"""
NEXUS EYES — lineage retirement check for the vision config-first patch.

Upstream issue #14693 ("Tool-layer env vars defeat config.yaml auxiliary
routing") tracks the browser_vision model-resolution bug. While it is open,
NEXUS carries lineage commit cb00d4bff (config-first _get_vision_model /
_get_extraction_model in tools/browser_tool.py).

When upstream FIXES #14693, run this check BEFORE manually retiring the
lineage commit:

  1. It verifies the upstream browser_tool.py actually resolves auxiliary
     models config-first (the fix marker), not merely that the file mentions
     cfg_get (which it does for unrelated reasons).
  2. It runs the EYES smoke guard against the upstream version of
     browser_tool.py (our committed patch temporarily checked out away).
  3. Only if BOTH hold — upstream has a real fix AND the guard passes
     without our patch — is retirement safe (exit 0).

Exit codes: 0 = safe to retire, 1 = keep lineage, 2 = could not evaluate.

Usage:
  python3 tools/nexus-eyes-retire-check.py [--upstream-ref origin/main]
"""

import argparse
import os
import subprocess
import sys

REPO_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
GUARD = os.path.join(REPO_ROOT, "tools", "nexus-eyes-smoke-guard.py")

LINEAGE_FIX_FILE = "tools/browser_tool.py"
LINEAGE_FIX_COMMIT = "cb00d4bff"  # the config-first patch; its parent has upstream code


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


def _run_guard(image: str, url: str) -> int:
    cmd = [sys.executable, GUARD]
    if image:
        cmd += ["--image", image]
    cmd += ["--url", url]
    out = subprocess.run(cmd, capture_output=True, text=True, check=False)
    print(out.stdout)
    if out.stderr:
        print(out.stderr[-500:])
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

    # Upstream claims a fix. Verify the EYES contract WITHOUT our patch by
    # checking out the upstream version of the file (the lineage commit's
    # parent IS upstream code, since cb00d4bff is the only change to it),
    # running the guard, then restoring our version.
    print("[EYES] Testing guard against UPSTREAM browser_tool.py (patch detached)...")
    detached = False
    try:
        # Checkout the parent (upstream) version of the patched file.
        detach = subprocess.run(
            ["git", "-C", REPO_ROOT, "checkout", f"{LINEAGE_FIX_COMMIT}^", "--", LINEAGE_FIX_FILE],
            capture_output=True,
            text=True,
            check=False,
        )
        if detach.returncode != 0:
            print(f"[EYES] detach failed: {detach.stderr[-300:]}")
            return 2
        detached = True

        # Sanity: the file on disk must now be the env-only version.
        on_disk = open(os.path.join(REPO_ROOT, LINEAGE_FIX_FILE), encoding="utf-8").read()
        if "_get_aux_model(" in on_disk:
            print("[EYES] detach did not take effect — aborting.")
            return 2

        code = _run_guard(args.image, args.url)
        if code == 0:
            print("[EYES] CONTRACT PASSES WITHOUT LINEAGE PATCH — retire cb00d4bff.")
            return 0
        print(f"[EYES] CONTRACT FAILS WITHOUT LINEAGE PATCH (guard exit {code}) — keep cb00d4bff.")
        return 1
    finally:
        if detached:
            subprocess.run(
                ["git", "-C", REPO_ROOT, "checkout", "HEAD", "--", LINEAGE_FIX_FILE],
                capture_output=True,
                text=True,
                check=False,
            )


if __name__ == "__main__":
    sys.exit(main())
