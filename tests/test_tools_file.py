import yaml

from parlevel.tools import paths
from scripts import check_security


def _docs(path):  # type: ignore[no-untyped-def]
    return [d for d in yaml.safe_load_all(path.read_text(encoding="utf-8")) if d]


def _tools(path):  # type: ignore[no-untyped-def]
    return {d["name"]: d for d in _docs(path) if d["kind"] == "tool"}


def test_security_rules_hold() -> None:
    assert check_security.main() == 0


def test_every_parameter_is_bounded() -> None:
    for path in (paths.READ_TOOLS, paths.WRITE_TOOLS):
        for name, tool in _tools(path).items():
            for p in tool.get("parameters", []):
                if p.get("secure"):
                    continue
                if p["type"] in ("integer", "float"):
                    assert "minValue" in p and "maxValue" in p, f"{name}.{p['name']} has no range"
                elif p["type"] == "string":
                    assert p.get("allowedValues"), f"{name}.{p['name']} has no allowed pattern"
                else:
                    raise AssertionError(f"{name}.{p['name']}: unexpected type {p['type']}")


def test_planner_scoped_tools_take_planner_id_as_a_secure_parameter() -> None:
    for path in (paths.READ_TOOLS, paths.WRITE_TOOLS):
        for name, tool in _tools(path).items():
            if "planner_id" in tool["statement"]:
                secure = {p["name"] for p in tool["parameters"] if p.get("secure")}
                assert "planner_id" in secure, name


def test_read_tools_on_spanner_are_read_only_transactions() -> None:
    for name, tool in _tools(paths.READ_TOOLS).items():
        if tool["type"] == "spanner-sql":
            assert tool.get("readOnly") is True, name
            assert not any(w in tool["statement"].upper() for w in ("INSERT", "UPDATE ", "DELETE")), name


def test_policy_agent_can_reach_search_policy_and_nothing_else() -> None:
    sets = {d["name"]: d["tools"] for d in _docs(paths.READ_TOOLS) if d["kind"] == "toolset"}
    assert sets["policy"] == ["search_policy"]


def test_write_service_holds_exactly_one_tool() -> None:
    assert list(_tools(paths.WRITE_TOOLS)) == ["create_draft_order"]
    assert "create_draft_order" not in _tools(paths.READ_TOOLS)


def test_bigquery_tools_are_annotated_read_only_or_toolbox_hides_them() -> None:
    # A readOnly BigQuery source suppresses bigquery-sql tools without readOnlyHint at startup.
    for name, tool in _tools(paths.READ_TOOLS).items():
        if tool["type"] == "bigquery-sql":
            assert (tool.get("annotations") or {}).get("readOnlyHint") is True, name


def test_bigquery_source_is_read_only_and_capped() -> None:
    bq = next(d for d in _docs(paths.READ_TOOLS) if d.get("type") == "bigquery")
    assert bq["readOnly"] is True and bq["maximumBytesBilled"] <= 2 * 1024**3
