#!/usr/bin/env python3
"""
NEXUS EYES — vision smoke guard (post-update contract).

Proves vision health end-to-end after any update or gateway restart:

  1. vision_analyze  — real image → Luna/gpt-5.6-luna must return a real
                       description (not the text-only "no image" failure).
  2. browser_vision  — real rendered page → screenshot capture + vision
                       analysis must succeed end-to-end.

An update is NOT healthy if either test fails. Exit code: 0 = healthy,
1 = vision_analyze failed, 2 = browser_vision failed, 3 = both failed.

Contract rules (Pipe, 2026-08-08 "Lock Forge EYES"):
  - config.yaml auxiliary.vision is canonical (openai-codex / gpt-5.6-luna).
  - Lineage commit cbb972a5e (config-first browser_tool model resolution)
    stays while upstream #14693 is unresolved.
  - 9 regression tests in tests/tools/test_browser_vision_config_first.py
    must keep passing.
  - When upstream fixes #14693: test upstream WITHOUT cbb972a5e; if this
    guard still passes, retire the lineage commit.

Usage:
  python3 tools/nexus-eyes-smoke-guard.py [--image PATH] [--url URL]

Defaults: --image uses the bundled HUD composer fixture, --url uses the
GRID//NODE landing page (both already proven to render + analyze).
"""

import argparse
import asyncio
import os
import sys

# Repo root so imports resolve regardless of CWD.
REPO_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if REPO_ROOT not in sys.path:
    sys.path.insert(0, REPO_ROOT)

# 492x93 crop of the GRID//NODE-adjacent HUD composer bar — known content:
# light warm-gray bar, "Deepseek V4 Flash" model pill, dark send button.
# Falls back to a bundled screenshot on the backend if the path is absent.
FIXTURE_IMAGE = "/home/nexusadmin/.hermes/images/upload_20260808_231450_1.png"
FIXTURE_FALLBACKS = [
    "/home/nexusadmin/.hermes/cache/screenshots/browser_screenshot_7a7becd20a3a46cf873fc3e42d1714db.png",
]
DEFAULT_URL = "https://gridnode.network"


def _pick_image(explicit: str | None) -> str:
    if explicit and os.path.exists(explicit):
        return explicit
    for p in [FIXTURE_IMAGE, *FIXTURE_FALLBACKS]:
        if os.path.exists(p):
            return p
    return FIXTURE_IMAGE


async def _test_vision_analyze(image: str) -> bool:
    from tools.vision_tools import vision_analyze_tool

    prompt = (
        "Smoke test. Describe the dominant colors, any text you can read, "
        "and the shape of the UI element in this image. One short paragraph."
    )
    try:
        result = await vision_analyze_tool(image, prompt)
    except Exception as exc:  # noqa: BLE001
        print(f"[EYES] vision_analyze raised: {type(exc).__name__}: {exc}")
        return False

    if not result or not isinstance(result, str):
        print(f"[EYES] vision_analyze returned empty/non-string: {result!r}")
        return False

    low = result.lower()
    # The text-only failure mode says "no image attached" — treat that and
    # any obviously empty reply as a fail.
    if "no image" in low or "don't see any image" in low or "upload" in low:
        print(f"[EYES] vision_analyze returned text-only boilerplate: {result[:120]!r}")
        return False

    print(f"[EYES] vision_analyze OK ({len(result)} chars): {result[:200]!r}...")
    return True


async def _test_browser_vision(url: str) -> bool:
    from tools.browser_tool import browser_navigate, browser_vision

    # The guard runs in a fresh process — navigate FIRST so browser_vision
    # screenshots a real rendered page, not a blank tab.
    try:
        nav = browser_navigate(url=url)
        if isinstance(nav, dict) and nav.get("error"):
            print(f"[EYES] browser_navigate failed: {nav.get('error')}")
            return False
    except Exception as exc:  # noqa: BLE001
        print(f"[EYES] browser_navigate raised: {type(exc).__name__}: {exc}")
        return False

    question = (
        "Smoke test. Describe the page: dominant accent color, page title, "
        "and one visible text element."
    )
    try:
        result = browser_vision(question=question)
    except Exception as exc:  # noqa: BLE001
        print(f"[EYES] browser_vision raised: {type(exc).__name__}: {exc}")
        return False

    if isinstance(result, dict):
        # Tool result envelope — extract the analysis.
        analysis = result.get("analysis") or result.get("text") or str(result)
        ok = "error" not in result and "image_url" not in str(result.get("error", ""))
    elif isinstance(result, str):
        analysis = result
        ok = True
    else:
        analysis = str(result)
        ok = True

    low = analysis.lower()
    if (
        not ok
        or not analysis
        or "no image" in low
        or "unknown variant" in low
        or "don't see any image" in low
    ):
        print(f"[EYES] browser_vision FAILED: {analysis[:200]!r}")
        return False

    print(f"[EYES] browser_vision OK ({len(analysis)} chars): {analysis[:200]!r}...")
    return True


async def main() -> int:
    parser = argparse.ArgumentParser(description="NEXUS EYES vision smoke guard")
    parser.add_argument("--image", default=None, help="Known image path (default: fixture)")
    parser.add_argument("--url", default=DEFAULT_URL, help="Real page URL (default: gridnode.network)")
    args = parser.parse_args()

    print("=== NEXUS EYES — vision smoke guard ===")
    image = _pick_image(args.image)
    print(f"[EYES] fixture image: {image}")
    print(f"[EYES] target page:   {args.url}")

    va_ok = await _test_vision_analyze(image)
    bv_ok = await _test_browser_vision(args.url)

    print("---")
    print(f"[EYES] vision_analyze : {'PASS' if va_ok else 'FAIL'}")
    print(f"[EYES] browser_vision : {'PASS' if bv_ok else 'FAIL'}")

    if va_ok and bv_ok:
        print("[EYES] HEALTHY — vision contract satisfied.")
        return 0
    if not va_ok and not bv_ok:
        print("[EYES] UNHEALTHY — both vision paths down.")
        return 3
    if not va_ok:
        print("[EYES] UNHEALTHY — vision_analyze down.")
        return 1
    print("[EYES] UNHEALTHY — browser_vision down.")
    return 2


if __name__ == "__main__":
    sys.exit(asyncio.run(main()))
