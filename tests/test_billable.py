from parlevel.infra import billable


def test_endpoint_with_a_deployed_model_bills() -> None:
    eps = [
        {
            "displayName": "demand",
            "deployedModels": [{"id": "1", "dedicatedResources": {"minReplicaCount": 1}}],
        }
    ]
    assert [b.kind for b in billable.endpoints_billing(eps)] == ["endpoint"]


def test_empty_endpoint_does_not_bill() -> None:
    assert billable.endpoints_billing([{"displayName": "demand", "deployedModels": []}]) == []


def test_free_trial_spanner_and_alloydb_do_not_bill() -> None:
    assert (
        billable.spanner_billing(
            [{"name": "a", "labels": {"app": "parlevel"}, "instanceType": "FREE_INSTANCE"}]
        )
        == []
    )
    assert (
        billable.alloydb_billing([{"name": "c", "labels": {"app": "parlevel"}, "subscriptionType": "TRIAL"}])
        == []
    )


def test_provisioned_spanner_bills() -> None:
    found = billable.spanner_billing(
        [{"name": "a", "labels": {"app": "parlevel"}, "instanceType": "PROVISIONED"}]
    )
    assert found and found[0].kind == "spanner"


def test_cloud_run_with_zero_min_instances_does_not_bill() -> None:
    svc = {
        "metadata": {"name": "toolbox-read", "labels": {"app": "parlevel"}},
        "spec": {"template": {"metadata": {"annotations": {"autoscaling.knative.dev/minScale": "0"}}}},
    }
    assert billable.run_billing([svc]) == []
    svc["spec"]["template"]["metadata"]["annotations"]["autoscaling.knative.dev/minScale"] = "1"
    assert len(billable.run_billing([svc])) == 1


def test_running_dataflow_job_bills() -> None:
    assert billable.dataflow_billing([{"name": "stream", "currentState": "JOB_STATE_RUNNING"}])
    assert not billable.dataflow_billing([{"name": "old", "currentState": "JOB_STATE_DONE"}])
