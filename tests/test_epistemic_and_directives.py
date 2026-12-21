import hashlib
import json
import subprocess
import sys
from unittest.mock import patch

import pytest

import labtree
from labtree import sdk
from labtree.importers import import_runs
from labtree.paths import hash_repo_data_file, open_repo_data_file
from labtree.schema import normalize_state, prepare_state_for_disk, would_create_cycle
from labtree.store import CockpitStore, ConflictError, ValidationError


@pytest.fixture
def store(tmp_path):
    root = tmp_path / ".experiments"
    root.mkdir()
    return CockpitStore(root)


def branch(store, name, *parents):
    return store.create_branch({"id": name, "title": name, "parent_ids": list(parents)}, include_data=False)["branch"]


def test_repo_files(tmp_path):
    d = tmp_path / "reports"
    d.mkdir()
    (d / "in").write_bytes(b"abc")
    (tmp_path / "dir").symlink_to(d)
    (d / "link").symlink_to(d / "in")
    assert hash_repo_data_file(tmp_path, "reports/in", max_bytes=3) == "ba7816bf8f01"
    with pytest.raises(FileNotFoundError):
        open_repo_data_file(tmp_path, "in")
    for p in ("../in", "/in", "", "reports/../in", "reports", "dir/in", "reports/link", "reports/in"):
        with pytest.raises(ValueError):
            open_repo_data_file(tmp_path, p, max_bytes=2 if p == "reports/in" else 3)


def test_context_and_seal(store, tmp_path):
    branch(store, "a")
    (tmp_path / "data").write_bytes(b"abc")
    with patch("subprocess.Popen", side_effect=AssertionError("no git")):
        with sdk.run("r", dir=store.base_dir, branch="a", tier="raw", dataset_path="data",
                     params={"x": 1}, expected_branch_rev=1, auto_git=False) as run:
            run.log(score=1, flush=True)
            assert not run.last_result["node"]["fact_sealed"]
        n = run.last_result["node"]
        assert n["tier"] == "raw" and n["fact_sealed"]
        snapshot = n["fact_snapshot"]
        assert snapshot["input_fingerprint"]["dataset_hash"] == "ba7816bf8f01"
        sdk.log_run("r", auto_git=False, dir=store.base_dir, metrics={"score": 2})
    store.update_node({"id": "r", "hyperparams": {"y": 2}, "metrics": {"score": 2}})
    n = store.update_node({"id": "r", "metrics": {"score": 3}})["node"]
    assert n["fact_mutated"] and n["fact_mutation_count"] == 2
    assert n["fact_snapshot"] == snapshot and snapshot["metrics"] == {"score": 1}
    assert n["params_hash"] == store.log_run({"id": "s", "params": {"y": 2, "x": 1}})["node"]["params_hash"]
    events = [json.loads(line) for line in store.events_path.read_text().splitlines()]
    assert len([e for e in events if "score" in e.get("fact_mutated_keys", {})]) == 2
    for method in (store.log_run, store.update_node):
        for bad in ({"dataset_path": "missing"}, {"item_results_path": "../data"}, {"tier": "other"},
                    {"git_diff_status": "unknown"}):
            with pytest.raises(ValidationError):
                method({"id": "r", **bad})


def test_restore_sealed_metrics_is_audited(store):
    store.log_run({"id": "r", "metrics": {"score": 1}})
    for score in (2, 1):
        node = store.update_node({"id": "r", "metrics": {"score": score}})["node"]
    assert node["fact_mutated"] is True and node["fact_mutation_count"] == 2
    assert node["fact_snapshot"]["metrics"] == {"score": 1}
    events = map(json.loads, store.events_path.read_text().splitlines())
    assert [e["fact_mutated_keys"]["score"] for e in events if "fact_mutated_keys" in e] == [
        {"before": "1", "after": "2"}, {"before": "2", "after": "1"}]


def test_sealed_metric_added_as_none_is_audited(store):
    store.log_run({"id": "r", "metrics": {"score": 1}})
    node = store.update_node({"id": "r", "metrics": {"latency": None}})["node"]
    assert node["fact_mutation_count"] == 1
    event = json.loads(store.events_path.read_text().splitlines()[-1])
    assert event["fact_mutated_keys"]["latency"] == {"before": "<missing>", "after": "None"}


def test_claim_ghost_seals_completed_metrics(store):
    node = store.update_node({"action": "claim_ghost", "ghost_id": "g1", "node_id": "G1",
                              "status": "completed", "metrics": {"score": 0.8}})["node"]
    assert node["fact_sealed"] is True and node["fact_snapshot"]["metrics"] == {"score": 0.8}
    store.live_path.write_text(json.dumps({"node_updates": {"G1": {"metrics": {"score": 9}}}}))
    assert store.get_merged_payload()["nodes"][0]["metrics"]["score"] == 0.8
    assert store.update_node({"id": "G1", "metrics": {"score": 1}})["node"]["fact_mutated"] is True


@pytest.mark.parametrize("overflow", [{}, {"overflow_tier": "raw"}])
def test_withdrawn_frees_adoption_slot(store, overflow):
    store.log_run({"id": "old", "branch_id": "b", "status": "withdrawn"})
    store.live_path.write_text(json.dumps({"discovered_nodes": [{"id": "new", "metrics": {"score": 1}}]}))
    result = store.adopt_all_discovered({"branch_id": "b", "max_branch_nodes": 1, **overflow})
    assert result["adopted_ids"] == ["new"]
    assert store.read_state()["nodes"][-1]["tier"] == "milestone"


def test_adopt_and_import(store, tmp_path):
    (tmp_path / "items").write_bytes(b"abc")
    n = store.update_node({"action": "adopt_discovered", "id": "r", "status": "done",
                           "item_results_path": "items", "metrics": {"score": 1}})["node"]
    assert n["fact_snapshot"]["item_results_hash"] == "ba7816bf8f01"
    source = tmp_path / "runs.jsonl"
    source.write_text('{"id":"r","metrics":{"score":2}}\n')
    assert import_runs(store, source, tier="raw")["updated"] == 1
    n = store.read_state()["nodes"][0]
    assert n["tier"] == "raw" and n["fact_mutation_count"] == 1


def test_dag(store):
    state = normalize_state({"branches": [{"id": "child", "parent_id": "x", "parent_ids": ["y", "x"]}]})
    assert state["branches"][0]["parent_ids"] == ["x", "y"]
    assert "branch_rev_high_water" not in prepare_state_for_disk(state)
    for name in "abc":
        branch(store, name)
    assert branch(store, "d", "a", "b", "a")["parent_ids"] == ["a", "b"]
    assert store.update_branch({"id": "d", "parent_id": "c"})["branch"]["parent_ids"] == ["c", "b"]
    branch(store, "e", "d", "c")
    assert would_create_cycle(store.read_state()["branches"], "b", ["a", "e"])
    for pid in ("e", "missing"):
        with pytest.raises(ValidationError):
            store.update_branch({"id": "b", "parent_ids": ["a", pid]})
    assert "d" in store.recall(branch_id="b")["graph_context"]["children"]
    assert set(store.recall(branch_id="e")["graph_context"]["ancestors"]) == {"b", "c", "d"}
    store.delete_branch({"id": "d"})
    assert store.read_state()["branches"][-1]["parent_ids"] == ["c", "b"]
    branch(store, "f", "b")
    branch(store, "g", "b", "f")
    store.add_directive({"target_kind": "branch", "target_id": "f", "kind": "park", "text": "wait"})
    assert store.delete_branch({"id": "b", "mode": "cascade"})["deleted_ids"] == ["b", "f", "g"]
    assert store.read_state()["branches"][-1]["parent_id"] == "c"
    assert store.list_directives(status="resolved")["directives"][0]["resolution_note"] == "Target branch deleted"
    assert branch(store, "f")["branch_rev"] == 3
    with pytest.raises(ConflictError):
        store.add_branch_finding("f", "stale", expected_branch_rev=2)


def test_merge_recall_shows_parallel_parents(store):
    branch(store, "A")
    branch(store, "B")
    branch(store, "C", "A", "B")
    text = store.recall("", branch_id="C")["rendered"]
    assert "(A + B) -> C" in text and "A -> B" not in text


def test_public_cycle_keyword():
    branches = [{"id": "A"}, {"id": "B"}, {"id": "C", "parent_ids": ["A", "B"]}]
    assert not labtree.would_create_cycle(branches, branch_id="C", new_parent_id="A")
    assert not labtree.would_create_cycle(branches, branch_id="C", new_parent_id=["A", "B"])
    assert labtree.would_create_cycle(branches, branch_id="B", new_parent_id=["A", "C"])


def test_cas(store):
    branch(store, "a")
    branch(store, "b")
    store.add_branch_finding("a", "ok", expected_branch_rev=1)
    with pytest.raises(ConflictError) as err:
        store.update_branch({"id": "a", "title": "bad", "expected_branch_rev": 1})
    assert err.value.current_branch_rev == 2
    with pytest.raises(ConflictError):
        store.update_branch({"id": "a", "expected_rev": 1, "expected_branch_rev": 2})
    store.log_run({"id": "r", "branch_id": "b", "expected_branch_rev": 1})
    for method, body in [(store.update_branch, {"id": "a", "node_ids": ["r"]}),
                         (store.update_branch, {"id": "a", "parent_id": "b"}),
                         (store.log_run, {"branch_id": "b", "is_baseline": True}),
                         (store.update_node, {"id": "r"})]:
        with pytest.raises(ValidationError):
            method(dict(body, expected_branch_rev=2))
    store.update_branch({"id": "a", "node_ids": ["r"]})
    with pytest.raises(ValidationError):
        store.log_run({"branch_id": "b", "id": "r", "expected_branch_rev": 2})
    before = [b["branch_rev"] for b in store.read_state()["branches"]]
    store.log_run({"id": "r", "metrics": {"acc": 1}})
    store.update_node({"id": "r", "metrics": {"acc": 0}})
    assert [b["branch_rev"] for b in store.read_state()["branches"]] == [v + 2 for v in before]
    assert store.reflect()["fact_mutated_nodes"][0]["id"] == "r"


@pytest.mark.parametrize("resolve", [False, True])
def test_directive_conflict_returns_committed_state(store, resolve):
    branch(store, "a")
    target = dict(target_kind="branch", target_id="a")
    saved = store.add_directive(dict(target, text="keep open"))["directive"]
    secret = "sk-1234567890abcdef123456"
    with pytest.raises(ConflictError) as exc:
        if resolve:
            store.resolve_directive(dict(id=saved["id"], resolution_note=secret, expected_branch_rev=1))
        else:
            store.add_directive(dict(target, text=secret, expected_branch_rev=1))
    data = exc.value.to_dict()["data"]
    assert data["state"]["directives"] == data["open_directives"] == [saved]
    assert secret not in json.dumps(data)


def test_directive(store):
    branch(store, "a")
    secret = "sk-" + "a" * 30
    d = store.add_directive({"kind": "approve", "target_kind": "branch", "target_id": "a",
                             "text": "calibration " + secret, "expected_branch_rev": 1})["directive"]
    assert secret not in d["text"]
    assert store.list_directives(target_kind="branch", target_id="a")["directives"] == [d]
    rec = store.recall("calibration")
    assert rec["open_directives"] == store.reflect()["open_directives"] == [d]
    assert any(h["kind"] == "directive" for h in rec["hits"])
    store.resolve_directive({"id": d["id"], "resolution_note": secret, "expected_branch_rev": 2})
    assert not store.list_directives(status="open")["directives"]
    assert secret not in store.state_path.read_text() + store.events_path.read_text()
    assert store.read_state()["branches"][0]["branch_rev"] == 3
    for bad in ({"kind": "unknown"}, {"target_kind": "node", "target_id": "absent"},
                {"target_kind": "project", "expected_branch_rev": 3}):
        with pytest.raises(ValidationError):
            store.add_directive({"text": "wait", **bad})


@pytest.mark.parametrize("status,script,expected", [
    (b"", "", "clean"), (b"?? file\n", "", "incomplete_untracked"),
    (b" M f", "print('patch')", "ok"), (b"M  f", "print('x' * 4194304)", "truncated"),
    (b" M f", "import time; time.sleep(4)", "unavailable"), (b" M f", "exit(1)", "unavailable"),
])
def test_git_fingerprint(tmp_path, status, script, expected):
    popen = subprocess.Popen

    def diff(cmd, **kwargs):
        assert cmd == ["git", "diff", "HEAD", "--", ":(exclude).experiments"]
        return popen([sys.executable, "-c", script], **kwargs)

    with patch("subprocess.run", side_effect=[subprocess.CompletedProcess([], 0, b"abcdef\n"),
                                              subprocess.CompletedProcess([], 0, status)]) as run, \
            patch("subprocess.Popen", side_effect=diff):
        fp = sdk.detect_git_fingerprint(tmp_path)
        assert run.call_args.args[0] == ["git", "status", "--porcelain", "--", ":(exclude).experiments"]
    assert fp["git_diff_status"] == expected and fp["git_dirty"] == bool(status)
    assert fp["git_diff_hash"] == (hashlib.sha256(b"patch\n").hexdigest()[:12] if expected == "ok" else None)


def test_explicit_commit_skips_local_fingerprint(store, tmp_path):
    subprocess.run(["git", "init", "-q"], cwd=tmp_path, check=True)
    (tmp_path / "untracked").write_text("dirty")
    with patch.object(sdk, "detect_git_fingerprint", wraps=sdk.detect_git_fingerprint) as detect:
        sdk.log_run("r", dir=store.base_dir, git_commit="deadbeef", metrics={"score": 1})
        ctx = sdk.run("ctx", dir=store.base_dir)
        ctx.git_commit = "deadbeef"
        with ctx:
            ctx.log(score=1)
        detect.assert_not_called()
    for node in store.read_state()["nodes"]:
        assert node["git_commit"] == "deadbeef"
        assert node.get("git_dirty") is node["git_diff_hash"] is node["git_diff_status"] is None


@pytest.mark.parametrize("method", ["log_run", "update_node"])
def test_changed_commit_clears_dirty_fingerprint(tmp_path, method):
    repo = tmp_path / "repo"
    subprocess.run(["git", "clone", "-q", "--shared", ".", str(repo)], check=True)
    with (repo / "labtree/store.py").open("a") as f:
        f.write("\n")
    exp = repo / ".experiments"
    exp.mkdir()
    running = sdk.log_run("R1", dir=exp, status="running")["node"]
    assert running["git_commit"] and running["git_dirty"] and running["git_diff_hash"]
    fields = dict(status="completed", git_commit="deadbeef", metrics={"score": 1})
    if method == "log_run":
        node = sdk.log_run("R1", dir=exp, **fields)["node"]
    else:
        node = CockpitStore(exp).update_node(dict(id="R1", **fields))["node"]
    reloaded = next(n for n in CockpitStore(exp).read_state()["nodes"] if n["id"] == "R1")
    for record in (node, reloaded, node["fact_snapshot"]["input_fingerprint"]):
        assert record["git_commit"] == "deadbeef"
        assert record.get("git_dirty") is record["git_diff_status"] is record["git_diff_hash"] is None


def test_auto_branch_and_doctor(store):
    for name in "ab":
        branch(store, name)
    fp = dict(git_commit="abcdef", git_dirty=True, git_diff_hash="123456789abc", git_diff_status="ok")
    with patch.object(sdk, "detect_git_fingerprint", return_value=fp):
        n = sdk.log_run("r", dir=store.base_dir, branch="c", parent_ids=["a", "b"], metrics={"m": 1})["node"]
    assert n["fact_snapshot"]["input_fingerprint"]["git_diff_hash"] == fp["git_diff_hash"]
    state = store.read_state()
    assert state["branches"][-1]["parent_ids"] == ["a", "b"]
    state["branches"][1]["parent_ids"] = ["a", "c", "missing"]
    store.state_path.write_text(json.dumps(state))
    check = next(c for c in store.diagnose()["checks"] if c["name"] == "branch_dag")
    assert check["status"] == "error" and "cycles" in str(check) and "missing" in str(check)


def test_legacy_node_and_derived_fields(store):
    store.state_path.write_text(json.dumps({"nodes": [{"id": "r"}]}))
    n = store.update_node({"id": "r", "fact_sealed": "yes", "fact_snapshot": "forged"})["node"]
    assert not n["fact_sealed"] and n["fact_snapshot"] is None
    assert not store.log_run({"id": "r", "status": "completed"})["node"]["fact_sealed"]
    n = store.update_node({"id": "r", "metrics": {"m": 1}})["node"]
    assert n["fact_sealed"] and n["params_hash"] is None
