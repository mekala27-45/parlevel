"""Identity tokens for calling the private Cloud Run services.

On Google infrastructure (Agent Runtime, Cloud Shell) the default credentials mint one directly.
In a GitHub workflow the credentials are federated: the federated principal asks IAM for an
identity token for the deployer, which its workload identity binding allows. No key is involved.
"""

from __future__ import annotations

import json
import os
from pathlib import Path


def identity_token(audience: str) -> str:
    import google.auth.transport.requests
    from google.auth.transport.requests import AuthorizedSession

    path = os.environ.get("GOOGLE_APPLICATION_CREDENTIALS", "")
    info = json.loads(Path(path).read_text(encoding="utf-8")) if path and os.path.exists(path) else {}
    if info.get("type") == "external_account":
        from google.auth import identity_pool

        target = info.get("service_account_impersonation_url", "").split("serviceAccounts/")[-1].split(":")[0]
        info.pop("service_account_impersonation_url", None)
        federated = identity_pool.Credentials.from_info(
            info, scopes=["https://www.googleapis.com/auth/cloud-platform"]
        )
        response = AuthorizedSession(federated).post(
            f"https://iamcredentials.googleapis.com/v1/projects/-/serviceAccounts/{target}:generateIdToken",
            json={"audience": audience, "includeEmail": True},
            timeout=30,
        )
        response.raise_for_status()
        return str(response.json()["token"])
    from google.oauth2 import id_token

    return str(id_token.fetch_id_token(google.auth.transport.requests.Request(), audience))
