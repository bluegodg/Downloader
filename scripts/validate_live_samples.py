#!/usr/bin/env python3
from __future__ import annotations

import asyncio
import json
import sys
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from app.services.parse_service import parse_service

SAMPLES_PATH = ROOT / "samples" / "live_samples.json"


async def validate_sample(sample: dict[str, Any]) -> tuple[bool, str]:
    url = sample["url"]
    expected_platform = sample.get("platform")
    expected_content_type = sample.get("content_type")
    retries = int(sample.get("retries", 2))

    last_error: Exception | None = None
    result = None
    for attempt in range(retries + 1):
        try:
            result = await parse_service.parse_source(url)
            break
        except Exception as exc:  # pragma: no cover - live verification script
            last_error = exc
            if attempt >= retries:
                raise
            await asyncio.sleep(1)

    if result is None:
        raise RuntimeError(f"failed to parse sample after retries: {last_error}")

    mismatches: list[str] = []
    if expected_platform and result.platform != expected_platform:
        mismatches.append(f"platform={result.platform} (expected {expected_platform})")
    if expected_content_type and result.content_type != expected_content_type:
        mismatches.append(f"content_type={result.content_type} (expected {expected_content_type})")
    if not result.resources:
        mismatches.append("resources=0")

    summary = (
        f"title={result.title!r}, platform={result.platform}, "
        f"content_type={result.content_type}, resources={len(result.resources)}"
    )
    if mismatches:
        return False, f"{summary}; mismatches: {', '.join(mismatches)}"
    return True, summary


async def main() -> int:
    if not SAMPLES_PATH.exists():
        print(f"sample file not found: {SAMPLES_PATH}")
        return 1

    samples = json.loads(SAMPLES_PATH.read_text(encoding="utf-8"))
    if not isinstance(samples, list) or not samples:
        print("no samples configured")
        return 1

    failures = 0
    for sample in samples:
        sample_id = sample.get("id", "unknown")
        url = sample.get("url", "")
        try:
            ok, detail = await validate_sample(sample)
        except Exception as exc:  # pragma: no cover - live verification script
            failures += 1
            print(f"FAIL {sample_id} :: {url} :: {type(exc).__name__}: {exc}")
            continue

        if ok:
            print(f"PASS {sample_id} :: {url} :: {detail}")
        else:
            failures += 1
            print(f"FAIL {sample_id} :: {url} :: {detail}")

    if failures:
        print(f"\ncompleted with {failures} failing sample(s)")
        return 1

    print("\nall live samples passed")
    return 0


if __name__ == "__main__":
    raise SystemExit(asyncio.run(main()))
