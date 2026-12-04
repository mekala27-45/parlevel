"""Training entry point. Runs inside the managed training job, the tuning trials and the pipeline.

  python -m parlevel.model.task --project P --table P.parlevel.features_weekly --model-dir gs://... [--params JSON]

Writes model.joblib, metrics.json and parity.json (rows and the predictions the training side
makes for them) to the model directory. In a tuning trial it reports val_wape to the tuner.
"""

from __future__ import annotations

import argparse
import json
import os
import tempfile
from pathlib import Path
from typing import Any

import numpy as np

from parlevel.model import core


def load_features(project: str, table: str) -> Any:
    from google.cloud import bigquery

    client = bigquery.Client(project=project)
    sql = f"SELECT * FROM `{table}` WHERE week_start >= '2019-01-01'"
    job = client.query(sql, job_config=bigquery.QueryJobConfig(maximum_bytes_billed=2 * 1024**3))
    return job.result().to_dataframe()


def upload_dir(local: Path, gcs_dir: str) -> None:
    from google.cloud import storage

    bucket_name, _, prefix = gcs_dir.removeprefix("gs://").partition("/")
    bucket = storage.Client().bucket(bucket_name)
    for path in local.iterdir():
        bucket.blob(f"{prefix.rstrip('/')}/{path.name}").upload_from_filename(str(path))


def main(argv: list[str] | None = None) -> dict[str, Any]:
    import joblib
    import sklearn

    parser = argparse.ArgumentParser()
    parser.add_argument("--project", required=True)
    parser.add_argument("--table", required=True)
    parser.add_argument("--model-dir", default=os.environ.get("AIP_MODEL_DIR", ""))
    parser.add_argument("--params", default="{}")
    parser.add_argument("--learning_rate", type=float)
    parser.add_argument("--max_leaf_nodes", type=int)
    parser.add_argument("--min_samples_leaf", type=int)
    args = parser.parse_args(argv)
    params = json.loads(args.params)
    tuned = {
        k: getattr(args, k)
        for k in ("learning_rate", "max_leaf_nodes", "min_samples_leaf")
        if getattr(args, k) is not None
    }
    if tuned:
        params["gbm"] = {**params.get("gbm", {}), **tuned}

    frame = load_features(args.project, args.table)
    splits = core.time_splits(frame)
    fitted = core.fit_and_evaluate(splits, params)
    results = fitted["results"]
    best = results["best"]
    model = fitted["models"][best]
    test = core.prepare(splits.test)
    test_pred = np.clip(model.predict(test[core.FEATURES]), 0, None)
    metrics = {
        "best": best,
        "validation": {k: results[k] for k in ("ridge", "gbm", "baselines")},
        "test": {
            "model": core.report(test, test_pred),
            "baselines": {k: core.report(test, v) for k, v in core.baselines(test).items()},
        },
        "rows": {"train": len(splits.train), "validation": len(splits.validation), "test": len(splits.test)},
        "params": params,
        "sklearn_version": sklearn.__version__,
    }
    parity_rows = test[core.FEATURES].head(3)
    parity = {
        "instances": json.loads(parity_rows.to_json(orient="records")),
        "predictions": [float(x) for x in np.clip(model.predict(parity_rows), 0, None)],
    }
    try:
        import hypertune

        hypertune.HyperTune().report_hyperparameter_tuning_metric(
            hyperparameter_metric_tag="val_wape", metric_value=results["gbm"]["wape"]
        )
    except ImportError:
        pass
    with tempfile.TemporaryDirectory() as tmp:
        out = Path(tmp)
        joblib.dump(model, out / "model.joblib")
        (out / "metrics.json").write_text(json.dumps(metrics, indent=2, default=str), "utf-8")
        (out / "parity.json").write_text(json.dumps(parity, indent=2, default=str), "utf-8")
        if args.model_dir.startswith("gs://"):
            upload_dir(out, args.model_dir)
    print(
        json.dumps(
            {"best": best, "val_wape": results[best]["wape"], "test_wape": metrics["test"]["model"]["wape"]}
        )
    )
    return metrics


if __name__ == "__main__":
    main()
