# 12 Portability: what moves to AWS or Azure

| Part | Moves as is | Changes | Effort |
|---|---|---|---|
| Verifier, scoring, golden set, preprocessing, features logic | yes, plain Python | none | none |
| MCP Toolbox tools file | the tool shape moves; Toolbox supports Postgres, MySQL and others | sources change to the target databases | days |
| Agents (Agent Development Kit) | the code runs anywhere Python runs | model calls go to Bedrock or Azure OpenAI through a model adapter; sessions need a store | one to two weeks |
| Agent Runtime | no | ECS or Lambda on AWS, Container Apps on Azure, plus a session store | one to two weeks |
| BigQuery, vector search | no | Redshift or Athena, OpenSearch vectors; Synapse or Fabric, Azure AI Search | weeks |
| Spanner | no | Aurora Postgres or DynamoDB; Azure SQL or Cosmos DB | weeks |
| Dataflow with RunInference | Beam pipelines run on Flink | Kinesis or Event Hubs in, a SageMaker or Azure ML endpoint | weeks |
| Workload identity federation | the idea moves | IAM roles for GitHub OIDC; Azure federated credentials | a day |
