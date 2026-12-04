"""A small prediction server for the online endpoint, using only the standard library.

The endpoint copies the model directory to AIP_STORAGE_URI. The server loads model.joblib, the
same object the training job saved, so training and serving share one preprocessing step.
Routes follow the custom container contract: AIP_HEALTH_ROUTE and AIP_PREDICT_ROUTE on AIP_HTTP_PORT.
"""

from __future__ import annotations

import json
import os
import tempfile
from http.server import BaseHTTPRequestHandler, HTTPServer
from typing import Any


def load_model() -> Any:
    import joblib
    from google.cloud import storage

    uri = os.environ["AIP_STORAGE_URI"]
    bucket_name, _, prefix = uri.removeprefix("gs://").partition("/")
    local = os.path.join(tempfile.mkdtemp(), "model.joblib")
    storage.Client().bucket(bucket_name).blob(f"{prefix.rstrip('/')}/model.joblib").download_to_filename(
        local
    )
    return joblib.load(local)


MODEL: Any = None


class Handler(BaseHTTPRequestHandler):
    def _send(self, code: int, payload: dict[str, Any]) -> None:
        body = json.dumps(payload).encode()
        self.send_response(code)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def do_GET(self) -> None:
        self._send(200 if MODEL is not None else 503, {"ready": MODEL is not None})

    def do_POST(self) -> None:
        import numpy as np
        import pandas as pd

        from parlevel.model import core

        length = int(self.headers.get("Content-Length", "0"))
        instances = json.loads(self.rfile.read(length) or b"{}").get("instances", [])
        frame = core.prepare(pd.DataFrame(instances))
        predictions = np.clip(MODEL.predict(frame[core.FEATURES]), 0, None)
        self._send(200, {"predictions": [float(p) for p in predictions]})

    def log_message(self, format: str, *args: Any) -> None:
        return


def main() -> None:
    global MODEL
    MODEL = load_model()
    HTTPServer(("0.0.0.0", int(os.environ.get("AIP_HTTP_PORT", "8080"))), Handler).serve_forever()  # noqa: S104


if __name__ == "__main__":
    main()
