import json
import math
import threading
from urllib.error import HTTPError
from urllib.request import Request, urlopen

import pytest

from labtree.handoff_audit import compute_paired_diff
from labtree.hub import project_uid
from labtree.paths import hash_repo_data_file
from labtree.server import create_server
from labtree.store import CockpitStore, ValidationError
from tests.test_cli_and_server import _run_cli


def test_paired_results(tmp_path):
    def write(name, rows, wrapper=None):
        text = json.dumps({wrapper: rows}) if wrapper else "\n".join(map(json.dumps, rows))
        (tmp_path / name).write_text(text)
        return dict(id=name, item_results_path=name, item_results_hash=hash_repo_data_file(tmp_path, name))

    rows = [dict(id=i, passed=False) for i in range(28)]
    a = write("a", rows, "items")
    b = write("b", [dict(id=str(i), passed=True) for i in range(26)] + rows[26:27])
    r = compute_paired_diff(a, b, tmp_path)
    assert (r["shared_items"], r["both_fail"], r["b_only_pass"], len(r["fixed_ids"])) == (27, 1, 26, 20)
    assert r["test_kind"] == "mcnemar_chi2_cc" and r["p_value"] == pytest.approx(math.erfc(25 / math.sqrt(52)))
    assert r["delta"] == round(26 / 27, 6) and not r["file_drifted"]
    write("b", [dict(id=i, passed=True) for i in range(25)], "results")
    r = compute_paired_diff(b, a, tmp_path)
    assert r["file_drifted_a"] and not r["file_drifted_b"]
    assert (r["test_kind"], r["p_value"], r["verdict"]) == ("mcnemar_exact", 2 / 2**25, "a_better")
    blocked = compute_paired_diff(dict(a, dataset_hash="x"), dict(b, dataset_hash="y"), tmp_path)
    assert blocked["comparability_blocked"] and blocked["verdict"] == "blocked_incomparable"
    assert blocked["blockers"] and blocked["shared_items"] == 25
    assert blocked["delta"] is blocked["p_value"] is blocked["test_kind"] is None
    assert compute_paired_diff(a, a, tmp_path)["p_value"] == 1
    assert compute_paired_diff(a, write("b", [dict(id=30, passed=True)]), tmp_path)["verdict"] == "no_shared_items"
    for invalid in [dict(id="0", passed=True), dict(id="", passed=True), dict(id=True, passed=True),
                    dict(id=1, passed=1), dict(id=1, passed="true"), {}]:
        with pytest.raises(ValidationError):
            compute_paired_diff(a, write("b", [rows[0], invalid]), tmp_path)


def test_summary_and_directive_budget(tmp_path):
    exp = tmp_path / ".experiments"
    exp.mkdir()
    (exp / "project.json").write_text(json.dumps(dict(adapter="local_json", small_sample_threshold=10,
        primary_metric=dict(kind="scalar", key="loss", higher_is_better=False))))
    store = CockpitStore(exp)
    for name, score, fields in [
        ("base", 5, dict(is_baseline=True)), ("best", 3, {}), ("raw", 1, dict(tier="raw")),
        ("probe", 2, dict(sample_size=2)), ("live", 0, dict(status="running")), ("bad", 0, {}),
    ]:
        store.log_run(dict(id=name, metrics={"loss": score}, branch_id="br", **fields), include_data=False)
    store.invalidate_node(dict(id="bad", reason="invalid"))
    for i in range(5):
        store.add_directive(dict(text=f"request{i}" + "x" * 150), include_data=False)
    store.live_path.write_text(json.dumps(dict(node_updates={"best": {"metrics": {"loss": 99}}},
                                                queues=[dict(queue_id="q", status="running")])))
    payload = store.get_merged_payload()
    summary = payload["executive_summary"]
    assert summary["baseline"]["id"] == "base"
    assert summary["champion"]["id"] == "best" and summary["champion"]["score"] == 3
    assert summary["champion"]["comparability_status"] == "caution"
    assert summary["running"]["queue_count"] == summary["running"]["node_count"] == summary["graveyard_count"] == 1
    assert len(summary["open_directives"]) == 3 and summary["open_directives_count"] == 5
    branch = next(b for b in payload["state"]["branches"] if b["id"] == "br")
    assert branch["raw_node_count"] == 1
    assert "raw" not in [row["node_id"] for row in branch["comparison_table"]["rows"]]
    for budget in (600, 1600):
        for text in (store.brief(budget), store.recall("", max_chars=budget)["rendered"]):
            assert len(text) <= budget and "Graveyard" in text and "bad" in text
            assert "Human Directives (5 open)" in text and "request4" in text and "+2 more" in text


@pytest.mark.parametrize("base, challengers, winner, status, delta", [
    (90, [], "base", "baseline_only", None),
    (90, [("cand", 80)], None, "incomparable", None),
    (80, [("B", 95), ("A", 85)], "A", "verified_comparable", "+5"),
    (90, [("B", 95), ("A", 85)], "base", "verified_comparable", None),
])
def test_summary_baseline_comparability(tmp_path, base, challengers, winner, status, delta):
    exp = tmp_path / ".experiments"
    exp.mkdir()
    (exp / "project.json").write_text(json.dumps(dict(adapter="local_json",
        primary_metric=dict(kind="scalar", key="score", higher_is_better=True))))
    store = CockpitStore(exp)
    for name in ("A", "B", "cand"):
        (tmp_path / name).write_text(name)
    for name, score in [("base", base), *challengers]:
        store.log_run(dict(id=name, is_baseline=name == "base", metrics={"score": score},
                           dataset_path="A" if name == "base" else name, sample_size=100,
                           cohort="test", eval_method="exact"), include_data=False)
    summary = store.get_merged_payload()["executive_summary"]
    if status == "incomparable":
        assert summary["champion"] is None
        candidate = summary["incomparable_candidate"]
        assert candidate["id"] == "cand" and candidate["comparability_status"] == "incomparable"
        assert "dataset" in candidate["comparability_note"]["en"]
        return
    assert summary["incomparable_candidate"] is None
    champ = summary["champion"]
    assert champ["comparability_status"] == status
    assert champ["id"] == winner and champ["delta_text"] == delta


def test_graveyard_ids_take_priority_over_directives(tmp_path):
    exp = tmp_path / ".experiments"
    exp.mkdir()
    store = CockpitStore(exp)
    ids = [ch * 44 for ch in "abc"]
    for nid in ids:
        store.log_run(dict(id=nid, status="invalidated"), include_data=False)
    store.add_directive(dict(text="pending"))
    for text in (store.recall("", max_chars=256)["rendered"], store.brief(256)):
        assert len(text) <= 256 and all(nid in text for nid in ids)


def test_cli_and_http(tmp_path, monkeypatch):
    def cli(*args):
        rc, out, err = _run_cli(["--dir", str(tmp_path), "--json", *args])
        assert rc == 0, (out, err)
        return json.loads(out)

    monkeypatch.setenv("LABTREE_NO_REGISTRY", "1")
    assert cli("init")["detail_level"] == "lite"
    monkeypatch.setattr("labtree.cli.detect_git_fingerprint", lambda _: pytest.fail("auto git"))
    for key in ("a", "b"):
        (tmp_path / key).write_text(json.dumps([dict(id=0, passed=key == "b")]))
        cli("log", key, "--no-auto-git", "--item-results-path", key, "--tier", "raw")
    diff = cli("diff", "a", "b")
    assert diff["verdict"] == "b_better"
    d = cli("directive", "add", "--text", "pause", "--kind", "park")["directive"]
    assert cli("directive", "list", "--status", "open")["directives"] == [d]
    cli("directive", "resolve", "--id", d["id"])
    exp = tmp_path / ".experiments"
    server, port = create_server(exp, port=0)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    base = f"http://127.0.0.1:{port}/p/{server.hub.default_slug}/api/"

    def request(route, body=None):
        headers = {"X-LabTree-Request": "1", "X-LabTree-Project-Uid": project_uid(exp)}
        with urlopen(Request(base + route, json.dumps(body).encode() if body else None, headers)) as resp:
            assert resp.headers["Cross-Origin-Resource-Policy"] == "same-origin"
            return json.load(resp)

    try:
        assert request("diff/paired?a=a&b=b") == diff
        d = request("directives", dict(text="stop", target_kind="node", target_id="a"))["directive"]
        assert request("directives?status=open&target_kind=node&target_id=a")["directives"] == [d]
        with pytest.raises(HTTPError) as exc:
            request("directives/resolve", dict(id=d["id"], expected_rev=1))
        assert exc.value.code == 409
        assert request("directives/resolve", dict(id=d["id"]))["directive"]["status"] == "resolved"
    finally:
        server.shutdown()
        server.server_close()
