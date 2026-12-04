"""Find the Gemini model ids this project can call today, and prove one call works.

Writes evidence/runs/models.json. The ids found here go into infra/models.env.
"""

from __future__ import annotations

import json
import os
from typing import Any

from parlevel.config import settings

PREFERRED = ("flash", "flash-lite")


def main() -> None:
    from google import genai

    cfg = settings()
    client = genai.Client(vertexai=True, project=cfg.project_id, location="global")
    names: list[str] = []
    for model in client.models.list():
        name = str(getattr(model, "name", "")).split("/")[-1]
        if "gemini" in name or "embedding" in name:
            names.append(name)
    names.sort()
    print("\n".join(names))
    flash = sorted(
        n for n in names if "flash" in n and "lite" not in n and "image" not in n and "live" not in n
    )
    lite = sorted(n for n in names if "flash-lite" in n)
    probe: dict[str, Any] = {}
    for candidate in [*reversed(flash[-3:]), "gemini-flash-latest"]:
        try:
            response = client.models.generate_content(model=candidate, contents="Reply with the word ready.")
            probe = {
                "model": candidate,
                "text": response.text,
                "usage": response.usage_metadata.model_dump() if response.usage_metadata else None,
            }
            break
        except Exception as exc:  # noqa: BLE001  record every failure, try the next id
            probe.setdefault("errors", []).append({"model": candidate, "error": str(exc)[:300]})
    out = {"models": names, "flash_candidates": flash, "lite_candidates": lite, "probe": probe}
    os.makedirs("evidence/runs", exist_ok=True)
    with open("evidence/runs/models.json", "w", encoding="utf-8") as fh:
        json.dump(out, fh, indent=2, default=str)
    print(json.dumps(probe, indent=2, default=str))


if __name__ == "__main__":
    main()
