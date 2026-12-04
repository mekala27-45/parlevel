# Identities and roles

One service account per component. Each holds the smallest roles that worked. Project level
grants are made by scripts/bootstrap.sh (run once by the owner). Resource level grants are made
by infra/up.sh.

| Identity | Used by | Roles and scope | Why |
|---|---|---|---|
| parlevel-deployer | GitHub Actions, through workload identity federation | run.admin, bigquery.admin, spanner.admin, aiplatform.user, artifactregistry.admin, secretmanager.admin, pubsub.admin, dataflow.admin, storage.admin, alloydb.admin, cloudbuild.builds.editor, logging.viewer, monitoring.viewer, cloudtrace.user, serviceusage.serviceUsageConsumer, compute.networkAdmin, servicenetworking.networksAdmin, iam.serviceAccountUser, iam.serviceAccountViewer (project); billing.viewer (billing account) | Creates and removes every resource. It is the only identity GitHub can use, and only from this repository. It cannot change project IAM. |
| parlevel-toolbox-read | Cloud Run service toolbox-read | spanner.databaseReader (database); secretmanager.secretAccessor (its tools file secret); cloudtrace.agent; token creator on parlevel-bq-reader | Runs the read tools. Spanner reads run in read only transactions. |
| parlevel-bq-reader | impersonated by toolbox-read for BigQuery | bigquery.jobUser, bigquery.connectionUser (project); READER on the parlevel dataset | BigQuery reads only. The BigQuery source in Toolbox is also set to readOnly with a byte cap. It cannot see the private vendor map dataset. |
| parlevel-toolbox-write | Cloud Run service toolbox-write | spanner.databaseUser (database); secretmanager.secretAccessor (its tools file secret); cloudtrace.agent | Runs the single write tool, create_draft_order. Its tools file holds nothing else. |
| parlevel-agent | Agent Runtime | aiplatform.user, cloudtrace.agent, logging.logWriter (project); run.invoker (both Toolbox services); spanner.databaseUser (database); AlloyDB IAM user | Calls Gemini and the Toolbox services. The Spanner role is for the approval code, which is application code and not a model tool. |
| parlevel-pipeline | pipeline runs and training jobs | aiplatform.user, bigquery.jobUser (project); READER on the parlevel dataset | Reads features, trains and registers models. |
| parlevel-dataflow | Dataflow workers | dataflow.worker, bigquery.jobUser, aiplatform.user (project); WRITER on the parlevel dataset; spanner.databaseUser (database); pubsub.subscriber (subscription) | Reads the order stream, calls the endpoint, writes scores and risk signals. |
| BigQuery connection parlevel-vertex | BigQuery remote embedding model | aiplatform.user (project) | Lets AI.GENERATE_EMBEDDING call the embedding model. |

No identity has a key. infra/project.env holds only ids, and the workload identity provider
accepts tokens from github.com/mekala27-45/parlevel and nothing else.
