"""Dataset level BigQuery grants, so no runtime identity needs project wide data access."""

from __future__ import annotations

import sys

from google.cloud import bigquery

from parlevel.config import settings

# identity -> (dataset suffix, role)
DATASET_GRANTS: dict[str, list[tuple[str, str]]] = {
    "parlevel-bq-reader": [("", "READER")],
    "parlevel-pipeline": [("", "READER")],
    "parlevel-dataflow": [("", "WRITER")],
}


def grant_bigquery() -> None:
    cfg = settings()
    client = bigquery.Client(project=cfg.project_id)
    for identity, grants in DATASET_GRANTS.items():
        email = f"{identity}@{cfg.project_id}.iam.gserviceaccount.com"
        for suffix, role in grants:
            dataset = client.get_dataset(f"{cfg.dataset_ref}{suffix}")
            entries = list(dataset.access_entries)
            entry = bigquery.AccessEntry(role=role, entity_type="userByEmail", entity_id=email)
            if any(e.entity_id == email and e.role == role for e in entries):
                continue
            entries.append(entry)
            dataset.access_entries = entries
            client.update_dataset(dataset, ["access_entries"])
            print(f"granted {role} on {dataset.dataset_id} to {identity}")


if __name__ == "__main__":
    if sys.argv[1:] == ["bigquery"]:
        grant_bigquery()
    else:
        sys.exit("usage: python -m parlevel.infra.grants bigquery")
