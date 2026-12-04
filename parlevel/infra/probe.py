"""Call each candidate model a few times and print which calls the project may make."""

from __future__ import annotations

import sys

from google import genai
from google.genai import types

from parlevel.config import settings


def main(models: list[str]) -> None:
    cfg = settings()
    client = genai.Client(vertexai=True, project=cfg.project_id, location="global")
    tool = types.Tool(
        function_declarations=[
            types.FunctionDeclaration(
                name="stock_position",
                description="stock for an item",
                parameters=types.Schema(
                    type=types.Type.OBJECT, properties={"item_number": types.Schema(type=types.Type.STRING)}
                ),
            )
        ]
    )
    for model in models:
        for label, config in (("plain", None), ("with tool", types.GenerateContentConfig(tools=[tool]))):
            for attempt in range(3):
                try:
                    r = client.models.generate_content(model=model, contents="Say ready.", config=config)
                    print(f"{model} {label} {attempt}: ok {str(r.text)[:30]!r}")
                except Exception as exc:  # noqa: BLE001  the point is to print every outcome
                    print(f"{model} {label} {attempt}: {str(exc)[:140]}")


if __name__ == "__main__":
    main(sys.argv[1:] or [settings().model_flash])
