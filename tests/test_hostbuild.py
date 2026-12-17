# -*- coding: utf-8 -*-
u"""0.3.8: ホストでビルドを回す口。"""
import json
import os
import sys
import time

import pytest


@pytest.fixture
def hb(tmp_path, monkeypatch):
    from plsmaya_mcp import hostbuild
    script = tmp_path / "plugin" / "build_versions.ps1"
    script.parent.mkdir()
    script.write_text("# dummy\n")
    cfg = tmp_path / "host_builds.json"
    cfg.write_text(json.dumps({"builds": [{
        "name": "myPlugin", "script": str(script), "description": "test",
        "args": {"-Versions": {"type": "choice", "choices": ["2024", "2025", "2026", "2027"]},
                 "-NoPause": {"type": "switch"}},
        "timeout_minutes": 1}]}), encoding="utf-8")
    monkeypatch.setenv("PLSMCP_HOST_BUILDS", str(cfg))
    monkeypatch.setenv("PLSMCP_HOST_BUILD_LOGS", str(tmp_path / "logs"))
    return hostbuild, script


def _wait(hostbuild, job, states=("done", "failed", "stopped", "timeout"), sec=20):
    end = time.time() + sec
    st = None
    while time.time() < end:
        st = hostbuild.status(job, 20)
        if st["state"] in states:
            return st
        time.sleep(0.2)
    return st


def test_args_only_allowed(hb):
    hostbuild, script = hb
    builds, path = hostbuild.load_builds()
    b = builds["myPlugin"]
    assert b["script"] == str(script)
    assert hostbuild.build_argv(b, {"-Versions": "2027", "-NoPause": True}) == ["-Versions", "2027", "-NoPause"]
    assert hostbuild.build_argv(b, {"-NoPause": False}) == []
    assert hostbuild.command_line(b, ["-Versions", "2027"])[:6] == [
        "powershell", "-NoProfile", "-ExecutionPolicy", "Bypass", "-File", str(script)]
    for bad in ({"-Versions": "2023"}, {"-Versions": ["2026", "2027"]}, {"-Command": "calc"},
                {"-NoPause": "yes"}, {"-Versions": "2027; calc"}):
        with pytest.raises(ValueError):
            hostbuild.build_argv(b, bad)


def test_job_runs_and_logs(hb, monkeypatch):
    hostbuild, _script = hb
    b = hostbuild.load_builds()[0]["myPlugin"]
    monkeypatch.setattr(hostbuild, "command_line",
                        lambda b, argv: [sys.executable, "-c", "print('== build =='); print('RESULT: ALL-OK')"])
    job = hostbuild.start_job(b, [], u"テスト担当（札 abc）")
    st = _wait(hostbuild, job["job"])
    assert st["state"] == "done" and st["exit_code"] == 0
    assert "RESULT: ALL-OK" in st["summary"]
    log = open(st["log"], encoding="utf-8").read()
    assert u"テスト担当" in log and "# done exit code: 0" in log


def test_failed_exit_code(hb, monkeypatch):
    hostbuild, _script = hb
    b = hostbuild.load_builds()[0]["myPlugin"]
    monkeypatch.setattr(hostbuild, "command_line", lambda b, argv: [sys.executable, "-c", "import sys; sys.exit(3)"])
    st = _wait(hostbuild, hostbuild.start_job(b, [], "t")["job"])
    assert st["state"] == "failed" and st["exit_code"] == 3


def test_no_double_and_stop(hb, monkeypatch):
    hostbuild, _script = hb
    b = hostbuild.load_builds()[0]["myPlugin"]
    monkeypatch.setattr(hostbuild, "command_line",
                        lambda b, argv: [sys.executable, "-c", "import time; print('start', flush=True); time.sleep(60)"])
    j1 = hostbuild.start_job(b, [], "a")
    _wait(hostbuild, j1["job"], states=("running",), sec=10)
    j2 = hostbuild.start_job(b, [], "b")
    assert j2["job"] == j1["job"] and j2.get("already_running")
    assert hostbuild.running_job("myPlugin")["job"] == j1["job"]
    res = hostbuild.stop_job(j1["job"], u"止めた担当")
    assert res["state"] == "stopped"
    log = open(res["log"], encoding="utf-8").read()
    assert u"止めた担当" in log
    assert hostbuild.running_job("myPlugin") is None


def test_bad_job_name(hb):
    hostbuild, _script = hb
    for bad in ("../x", "a\\b", "", "x" * 100):
        with pytest.raises(ValueError):
            hostbuild.status(bad)


def test_gate_rules(monkeypatch):
    u"""人の Maya がある → 始めない。ほかの担当が使用中 → 始めない。空き・自分の専用 Maya → 閉じて始める。"""
    from plsmaya_mcp import server
    me = "L7893-0123456789abcdef"
    tid = server._token_id(me)
    sessions = [{"port": 7891, "pid": 11, "dedicated": True, "lease": None},
                {"port": 7893, "pid": 13, "dedicated": True, "lease": {"token_id": tid, "label": "me"}}]
    monkeypatch.setattr(server.bridge, "scan", lambda *a: sessions)
    monkeypatch.setattr(server, "_maya_processes", lambda: [(11, "maya.exe"), (13, "maya.exe")])
    ok, close, why = server._host_build_gate(me)
    assert ok and sorted(c[1] for c in close) == [11, 13] and not why
    monkeypatch.setattr(server, "_maya_processes", lambda: [(11, "maya.exe"), (13, "maya.exe"), (99, "maya.exe")])
    ok, close, why = server._host_build_gate(me)
    assert not ok and why["human_maya"][0]["pid"] == 99 and not close
    sessions.append({"port": 7890, "pid": 20, "dedicated": False, "lease": None})           # 人の Maya（リスナーあり）
    monkeypatch.setattr(server, "_maya_processes", lambda: [(20, "maya.exe")])
    ok, _c, why = server._host_build_gate(me)
    assert not ok and why["human_maya"][0]["port"] == 7890
    sessions.append({"port": 7895, "pid": 15, "dedicated": True, "lease": {"token_id": "other", "label": u"他担当"}})
    monkeypatch.setattr(server, "_maya_processes", lambda: [(11, "maya.exe"), (15, "maya.exe")])
    ok, _c, why = server._host_build_gate(None)
    assert not ok and u"他担当" in why["reason"]
    monkeypatch.setattr(server, "_maya_processes", lambda: [])
    assert server._host_build_gate(None) == (True, [], {})


def test_maya_closed_flag(tmp_path, monkeypatch):
    from plsmaya_mcp import hostbuild
    s = tmp_path / "a.ps1"
    s.write_text("#")
    cfg = tmp_path / "h.json"
    cfg.write_text(json.dumps({"builds": [{"name": "img", "script": str(s), "maya_closed": False},
                                          {"name": "bld", "script": str(s)}]}), encoding="utf-8")
    monkeypatch.setenv("PLSMCP_HOST_BUILDS", str(cfg))
    b = hostbuild.load_builds()[0]
    assert b["img"]["maya_closed"] is False and b["bld"]["maya_closed"] is True


def test_config_search_order(tmp_path, monkeypatch):
    u"""0.3.11: 環境変数 → 利用者ごと → <REPO> の順。版を入れ直しても利用者ごとの一覧が読まれる。"""
    from plsmaya_mcp import config, hostbuild
    monkeypatch.delenv("PLSMCP_HOST_BUILDS", raising=False)
    user = tmp_path / "user"
    repo = tmp_path / "repo"
    repo.mkdir()
    monkeypatch.setattr(config, "REPO_ROOT", str(repo))
    monkeypatch.setattr(hostbuild, "user_config_path", lambda: str(user / "host_builds.json"))
    # どれも無い: 利用者ごとの場所を返す（そこに作れば読まれる）
    assert hostbuild.config_path() == str(user / "host_builds.json")
    # <REPO> だけある: <REPO> を読む（今までどおり）
    (repo / "host_builds.json").write_text('{"builds": []}', encoding="utf-8")
    assert hostbuild.config_path() == str(repo / "host_builds.json")
    # 利用者ごとの物があれば、そちらが先
    user.mkdir()
    (user / "host_builds.json").write_text('{"builds": []}', encoding="utf-8")
    assert hostbuild.config_path() == str(user / "host_builds.json")
    # 環境変数は、ファイルが無くても最優先（他は探さない）
    monkeypatch.setenv("PLSMCP_HOST_BUILDS", str(tmp_path / "none.json"))
    assert hostbuild.config_path() == str(tmp_path / "none.json")
    assert [w for w, _ in hostbuild.config_candidates()] == ["env", "user", "repo"]
