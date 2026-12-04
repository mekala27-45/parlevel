# 007 Identity tokens from the federated principal

Date: 2026-12-04.

Context: calling the private Toolbox services from a workflow needs an identity token. Two first
attempts failed: google.oauth2.id_token cannot use federated credentials, and gcloud with
--impersonate-service-account, run as the already impersonated deployer, needs token creator on
itself (permission iam.serviceAccounts.getAccessToken denied).

Decision: parlevel/infra/idtoken.py builds the federated credentials without the impersonation
step and calls iamcredentials generateIdToken for the deployer. The workload identity binding
already allows that, so no new role was granted.
