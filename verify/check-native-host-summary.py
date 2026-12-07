#!/usr/bin/env python3
"""Bounded host-summary controls; optional preserved FAILED-job native replay."""
import argparse
import copy
import importlib.util
import json
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
spec = importlib.util.spec_from_file_location("host_summary_runtime_fixture", ROOT / "verify/check-large-runtime-audit.py")
fixture = importlib.util.module_from_spec(spec); spec.loader.exec_module(fixture)
tool, audit = fixture.tool, fixture.audit


def synthetic():
    hosts = ["cn001", "cn002"]
    submission = dict(schema_version=1, platform="szcs", status="submitted", submission_exit=0, job_id="12345",
        requested_ranks=256, requested_nodes=2, ranks_per_node=128, reserved_cores_per_rank=1,
        resource_kind="core", exclusive=True, memory_mb_per_rank=3072,
        submission_command=["dsub", "-N", "256", "-nn", "2", "-rpn", "128", "-R", "core=1,mem=3072MB", "--exclusive", "job"])
    native = dict(code="success", data=dict(successData=[dict(jobId="12345", state="RUNNING",
        exclusive=True, taskExecNodesCount=2, taskExecNodes="cn[001,002]", hasResourceAffinityReq=True,
        resGroups=[dict(replica=256, nnodes="2", ntasksPerNode=128, affinityRequest=["core[count=1]"],
            resReq=dict(mem=3072), resAlloc=dict(cpu=1, mem=3072),
            nodeResUsages=[dict(execNode=host) for host in hosts])])]))
    return submission, native, hosts


def actual(args):
    names = ("native", "submission", "observation", "allocation", "failed_terminal", "failed_execution")
    paths = {name: getattr(args, "actual_" + name) for name in names}
    if not any(paths.values()):
        return None
    assert all(paths.values()), "Supply all six preserved actual inputs"
    refs = {key: audit.fingerprint(path) for key, path in paths.items()}
    values = {key: audit.read(path) for key, path in paths.items() if key != "allocation"}
    raw, submission, observation = (values[k] for k in ("native", "submission", "observation"))
    hosts = observation["hosts"]; p, n, job = observation["ranks"], observation["nodes"], observation["job_id"]
    assert (p, n, job) == (256, 2, "2187551")
    assert refs["native"]["sha256"] == "2037ec9f139ff442468728c742539a9322e7bacb510ef4f433804be7a5777fb3"
    assert refs["submission"]["sha256"] == "fd423481c41cb1deaf013cebb0fa2381c188dae306802cc8e992f45df818e107"
    assert refs["observation"]["sha256"] == "1b5a2d78466a0fe062773554acd1ebc569efe0b0084f1165ffc66194f7492a8d"
    assert refs["allocation"]["sha256"] == "c438e2d9d19947a04f4d273efd86dd27fc098fb9f8b8bb075a04c7b55c27abe5"
    expanded = tool.native_allocation(submission, raw, p, n, job, hosts,
        terminal_required=False, allow_running_core_omission=True)
    assert expanded["taskExecNodes"] == "cn[12162,12172]"
    allocation = {}
    for line in paths["allocation"].read_text().splitlines():
        h, slots, replicas = line.split()
        assert h not in allocation and int(slots) == int(replicas) == 128
        allocation[h] = int(replicas)
    assert allocation == observation["ranks_per_host"] == {host: 128 for host in hosts}
    terminal = values["failed_terminal"]["data"]["successData"][0]
    execution = values["failed_execution"]
    assert str(terminal["jobId"]) == job and terminal["state"] == "FAILED" and terminal["exitCode"] == 10001 and terminal["jobExitCode"] == 1
    assert execution["passed"] is False and len(execution["commands"]) == 1 and execution["commands"][0]["passed"]
    assert execution["error"] == "ValueError: Native exclusive actual hosts differ" and not execution.get("main_launch")
    try:
        tool.native_allocation(submission, values["failed_terminal"], p, n, job, hosts, allow_running_core_omission=True)
    except ValueError:
        pass
    else:
        raise AssertionError("Original FAILED terminal must not pass")
    assert all(tool.content(audit.fingerprint(paths[k]), ref) for k, ref in refs.items())
    return dict(scope="Preserved RUNNING native allocation only; original FAILED controller and terminal retained. No CPU/main/PDE promotion.",
        inputs=refs, native_allocation_reconstructed=True, compressed_summary=expanded["taskExecNodes"], hosts=hosts,
        original_native_state="FAILED", original_controller_passed=False, main_attempted=False, PDE_passed=None, performance_qualified=False)


def main():
    parser = argparse.ArgumentParser(description=__doc__); parser.add_argument("--output", type=Path, required=True)
    for name in ("native", "submission", "observation", "allocation", "failed-terminal", "failed-execution"):
        parser.add_argument("--actual-" + name, type=Path)
    args = parser.parse_args(); assert not args.output.exists()
    checks = []
    def good(label, expression, expected):
        assert tool.native_task_hosts(expression, len(expected)) == sorted(expected), label
        checks.append(dict(name=label, passed=True))
    def reject(label, action):
        try:
            action()
        except (ValueError, TypeError):
            checks.append(dict(name=label, passed=True))
        else:
            raise AssertionError(label)
    for label, expr, expected in [
        ("legacy one host", "synthetic-host", ["synthetic-host"]),
        ("legacy flat commas", "cn001,cn002", ["cn001", "cn002"]),
        ("legacy flat whitespace", "cn002 cn001", ["cn001", "cn002"]),
        ("observed explicit bracket", "cn[12162,12172]", ["cn12162", "cn12172"]),
        ("leading zero suffix retained", "cn[001,002]", ["cn001", "cn002"]),
        ("bounded integer interval", "cn[001-002]", ["cn001", "cn002"]),
        ("integer interval plus member", "cn[001-002,005]", ["cn001", "cn002", "cn005"])]:
        good(label, expr, expected)
    invalid = [None, [], True, "", "cn[]", "cn[1,]", "cn[,1]", "cn[1,,2]", "cn[[1,2]]",
        "cn[1,2", "cn1,cn1", "cn[1,1]", "cn[1,2,3]", "cn[1]", "cn[1,x]", "cn[01-2]",
        "cn[002-001]", "cn[1-999999999999]", "cn[01-02,02]", "cn[1,2],other3",
        "cn[1, 2]", "cn[1.0,2]", "cn[$(x),2]", "cn[1:2]", "cn[1-2-3]", "cn1;cn2"]
    for i, expr in enumerate(invalid):
        reject("malformed/ambiguous/oversized summary %d" % i, lambda expr=expr: tool.native_task_hosts(expr, 2))
    reject("boolean declared count", lambda: tool.native_task_hosts("cn001", True))
    submission, native, hosts = synthetic()
    tool.native_allocation(submission, native, 256, 2, "12345", hosts, terminal_required=False, allow_running_core_omission=True)
    checks.append(dict(name="two-host compressed native resources retained", passed=True))
    mutations = [
        ("summary-count mismatch", lambda j: j.update(taskExecNodesCount=1)),
        ("boolean summary count", lambda j: j.update(taskExecNodesCount=True)),
        ("foreign summary host", lambda j: j.update(taskExecNodes="cn[001,003]")),
        ("duplicate resource host", lambda j: j["resGroups"][0]["nodeResUsages"][1].update(execNode="cn001")),
        ("missing resource host", lambda j: j["resGroups"][0]["nodeResUsages"].pop()),
        ("foreign resource host", lambda j: j["resGroups"][0]["nodeResUsages"][1].update(execNode="cn003")),
        ("not exclusive", lambda j: j.update(exclusive=False)),
        ("contradictory core request", lambda j: j["resGroups"][0]["resReq"].update(affResource=dict(core=2))),
        ("wrong allocated CPU", lambda j: j["resGroups"][0]["resAlloc"].update(cpu=2)),
        ("wrong allocated memory", lambda j: j["resGroups"][0]["resAlloc"].update(mem=1)),
        ("wrong job", lambda j: j.update(jobId="99999")),
        ("failed is not running proof", lambda j: j.update(state="FAILED"))]
    for label, mutate in mutations:
        changed = copy.deepcopy(native); mutate(changed["data"]["successData"][0])
        reject(label, lambda changed=changed: tool.native_allocation(submission, changed, 256, 2, "12345", hosts,
            terminal_required=False, allow_running_core_omission=True))
    replay = actual(args)
    report = dict(schema_version=1, kind="ns_exo_native_host_summary_controls", passed=True, checks=checks,
        actual_native_replay=replay, source=audit.fingerprint(Path(tool.__file__)), new_MPI=0, new_native_queries=0, new_native_submissions=0,
        scope="Bounded parser/resource contradiction controls and optional original native-only cold replay; no PDE result or old job promotion.")
    fixture.save(args.output, report)
    print(json.dumps(dict(passed=True, checks=len(checks), actual_native_replay=bool(replay))))


if __name__ == "__main__":
    main()
