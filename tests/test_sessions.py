# -*- coding: utf-8 -*-
"""0.3.0 複数 Maya・使用権（lease）の試験（モック Maya）。"""
import asyncio
import os
import socket
import time

import pytest

os.environ.setdefault("PLSMCP_PROFILE", "full")
os.environ.setdefault("PLSMCP_AUTO_BOOTSTRAP", "0")

import plsmcp_maya  # noqa: E402
from plsmcp_maya import listener as L  # noqa: E402
from plsmaya_mcp import bridge as BR  # noqa: E402
from plsmaya_mcp.bridge import MayaBridge, MayaError  # noqa: E402


_PORTS = iter(range(17931, 17999, 2))


@pytest.fixture()
def two():
    p = next(_PORTS)
    a, b = L.Listener(port=p), L.Listener(port=p + 1)
    a.start(); b.start()
    yield a, b
    a.stop(); b.stop()


def test_claim_blocks_others_and_renews(two):
    a, _b = two
    m = MayaBridge(port=a.port)
    tok = m.call("session_claim", {"label": "SdfMaker"})["lease"]
    assert tok.startswith("L%d-" % a.port)
    with pytest.raises(MayaError) as e:                     # 札なし → 使用中
        MayaBridge(port=a.port).call("node_create", {"kind": "cube", "name": "x1"})
    assert "SessionBusy" in e.value.format() and "SdfMaker" in e.value.format()
    with pytest.raises(MayaError):                          # 違う札 → 使用中
        MayaBridge(port=a.port).call("node_create", {"kind": "cube", "name": "x2"}, lease="L%d-bad" % a.port)
    before = a._lease["expires"]
    time.sleep(0.01)
    assert m.call("node_create", {"kind": "cube", "name": "ok1"}, lease=tok)["node"] == "|ok1"
    assert a._lease["expires"] > before                     # 使うたびに延長
    ping = MayaBridge(port=a.port).ping()["result"]
    assert ping["lease"]["label"] == "SdfMaker" and ping["port"] == a.port


def test_other_maya_is_independent(two):
    a, b = two
    m1, m2 = MayaBridge(port=a.port), MayaBridge(port=b.port)
    t1 = m1.call("session_claim", {"label": "A"})["lease"]
    t2 = m2.call("session_claim", {"label": "B"})["lease"]
    assert t1 != t2
    with pytest.raises(MayaError):                          # A の札は B の Maya では使えない
        m2.call("maya_info", {}, lease=t1)
    assert m2.call("session_status", {})["lease"]["label"] == "B"


def test_second_claim_refused_force_takes(two):
    m = MayaBridge(port=two[0].port)
    tok = m.call("session_claim", {"label": "A"})["lease"]
    with pytest.raises(MayaError) as e:
        m.call("session_claim", {"label": "B"})
    assert "A" in e.value.format()
    t2 = m.call("session_claim", {"label": "B", "force": True})["lease"]
    with pytest.raises(MayaError) as e:                     # 奪われた側は LeaseLost ではなく使用中で止まる
        m.call("maya_info", {}, lease=tok)
    assert "SessionBusy" in e.value.format()
    assert m.call("session_claim", {"label": "B"}, lease=t2)["renewed"] is True


def test_release_and_lease_lost(two):
    m = MayaBridge(port=two[0].port)
    tok = m.call("session_claim", {"label": "A"})["lease"]
    with pytest.raises(MayaError):
        m.call("session_release", {}, lease="L%d-wrong" % two[0].port)
    assert m.call("session_release", {}, lease=tok)["released"] is True
    assert m.call("maya_info", {})                         # 空いたので札なしで通る
    with pytest.raises(MayaError) as e:                     # 古い札は LeaseLost（気づかず触らない）
        m.call("maya_info", {}, lease=tok)
    assert "LeaseLost" in e.value.format()


def test_expiry_frees(two):
    a, _b = two
    m = MayaBridge(port=a.port)
    m.call("session_claim", {"label": "A", "ttl": 0.2})
    time.sleep(0.3)
    assert a.lease_info() is None
    assert m.call("session_claim", {"label": "B"})["lease"]


def test_quit_refused_unless_dedicated(two):
    a, _b = two
    m = MayaBridge(port=a.port)
    tok = m.call("session_claim", {"label": "A"})["lease"]
    with pytest.raises(MayaError) as e:
        m.call("session_quit_dedicated", {}, lease=tok)
    assert "NotDedicated" in e.value.format()
    a.dedicated = True
    from maya import utils as U
    n = len(U._deferred)
    assert m.call("session_quit_dedicated", {"discard_unsaved": True}, lease=tok)["quitting"]
    assert len(U._deferred) == n + 1                        # 終了は予約だけ（試験では実行しない）


def test_auto_port_skips_busy(monkeypatch):
    monkeypatch.setattr(plsmcp_maya, "PORT_RANGE", (17921, 17923))
    busy = socket.socket(); busy.bind(("127.0.0.1", 17921)); busy.listen(1)
    try:
        assert plsmcp_maya._free_port() == 17922
    finally:
        busy.close()


def test_lease_port_and_routing():
    assert BR.lease_port("L7893-abcd") == 7893
    with pytest.raises(ValueError):
        BR.lease_port("7893")
    assert BR.bridge_for_port(7893) is BR.bridge_for_port(7893)


def test_server_tools_have_session_and_route(two):
    from plsmaya_mcp import server
    tools = {t.name: t for t in asyncio.run(server.mcp.list_tools())}
    for name in ("maya_info", "node_create", "scene_new", "viewport_capture", "maya_ping"):
        assert "session" in tools[name].inputSchema["properties"], name
    for name in ("maya_claim", "maya_release", "maya_launch", "maya_quit_dedicated"):
        assert name in tools
    port = two[1].port
    tok = asyncio.run(server.maya_claim(label="T", port=port))["lease"]
    res = asyncio.run(server.call("node_create", {"kind": "cube", "name": "via_session"}, session=tok))
    assert res["node"] == "|via_session"
    with pytest.raises(RuntimeError):                       # 札なしの既定接続では使用中の Maya に届かない
        asyncio.run(server.call("node_create", {"kind": "cube"}, session="L%d-nope" % port))
    out = asyncio.run(server.mcp.call_tool("node_create", {"kind": "cube", "name": "via_tool", "session": tok}))
    assert "via_tool" in str(out)
    asyncio.run(server.maya_release(session=tok))


def test_stop_protects_inflight_work_and_closes_idle_connections(two, monkeypatch):
    import threading
    from concurrent.futures import ThreadPoolExecutor
    listener, _ = two
    entered, finish = threading.Event(), threading.Event()
    def work(req, method, params, rid):
        entered.set()
        assert finish.wait(5)
        return {"id": rid, "ok": True, "result": {}}
    monkeypatch.setattr(listener, "_dispatch_request", work)
    with ThreadPoolExecutor(max_workers=1) as executor:
        request = executor.submit(MayaBridge(port=listener.port).call, "scene_info", {})
        try:
            assert entered.wait(5) and listener.active_calls == 1
            assert not listener.stop(if_idle=True)
        finally:
            finish.set()
        request.result(timeout=5)
    assert listener.active_calls == 0
    with socket.create_connection(("127.0.0.1", listener.port), timeout=3) as client:
        L._send(client, {"id": 1, "method": "maya_ping"})
        import struct, json
        size, = struct.unpack(">I", L._recv_exact(client, 4))
        assert json.loads(L._recv_exact(client, size))["ok"]
        assert listener.stop(if_idle=True)
        assert client.recv(1) == b""


def test_indicator_classify_and_icons():
    from pathlib import Path
    from plsmcp_maya import indicator
    state = {"running": True, "port": 7891, "last_call": [995, "node_create", None]}
    kind, tip = indicator.classify(state, now=1000)
    assert kind == "idle" and "node_create" in tip
    state["active_calls"] = 1
    assert indicator.classify(state, now=2000)[0] == "busy"
    state.update(active_calls=0, lease={"label": "担当A", "remaining_seconds": 1500})
    kind, tip = indicator.classify(state)
    assert kind == "busy" and "担当A" in tip and "25 分" in tip
    state["running"] = False
    assert indicator.classify(state)[0] == "off"
    for kind in ("off", "idle", "busy"):
        assert Path(indicator.icon_path(kind)).read_bytes().startswith(b"\x89PNG")


def test_indicator_toggle(monkeypatch):
    import plsmcp_maya as pm
    from maya import cmds
    from plsmcp_maya import indicator
    from plsmcp_maya.listener import Listener
    listener = Listener(port=7891)
    listener._running = True
    monkeypatch.setattr(pm, "_listener", listener)
    monkeypatch.setattr(indicator, "refresh", lambda: None)
    monkeypatch.setattr(pm.outputs, "uninstall", lambda: None)
    monkeypatch.setattr(pm, "_safe_session", lambda enable: None)
    dialogs = []
    answers = iter(["取消", "停止"])
    def confirm(**options):
        dialogs.append(options)
        return next(answers)
    monkeypatch.setattr(cmds, "confirmDialog", confirm, raising=False)
    listener.active_calls = 1
    indicator.toggle()
    assert listener.running and dialogs[-1]["defaultButton"] == "取消"
    indicator.toggle()
    assert not listener.running and pm._listener is None
    starts = []
    monkeypatch.setattr(pm, "start", lambda **options: starts.append(options))
    indicator.toggle()
    assert starts == [{"safe_session": False}]
    listener = Listener()
    listener._running = True
    monkeypatch.setattr(pm, "_listener", listener)
    indicator.toggle()
    assert not listener.running and len(dialogs) == 2


def test_launch_prefs_copy_and_refusal(tmp_path, monkeypatch):
    from plsmaya_mcp import server, config
    user = tmp_path / "maya"
    (user / "2027" / "prefs").mkdir(parents=True)
    (user / "2027" / "prefs" / "userPrefs.mel").write_text("// prefs")
    (user / "2027" / "Maya.env").write_text("X=1")
    monkeypatch.setattr(config, "USER_MAYA_APP_DIR", str(user))
    monkeypatch.setattr(config, "DEDICATED_APP_ROOT", str(tmp_path / "ded"))
    assert server._maya_version(r"C:\Program Files\Autodesk\Maya2027\bin\maya.exe") == "2027"
    app, src = server._prepare_app_dir("2027", 7893)
    assert src == str(user)
    assert (tmp_path / "ded" / "port7893" / "2027" / "prefs" / "userPrefs.mel").read_text() == "// prefs"
    assert (tmp_path / "ded" / "port7893" / "2027" / "Maya.env").exists()
    (tmp_path / "ded" / "port7893" / "2027" / "prefs" / "userPrefs.mel").write_text("changed")
    assert (user / "2027" / "prefs" / "userPrefs.mel").read_text() == "// prefs"   # 元は書き換わらない
    monkeypatch.setattr(config, "USER_MAYA_APP_DIR", str(tmp_path / "none"))
    monkeypatch.setenv("USERPROFILE", str(tmp_path / "nohome"))
    monkeypatch.delenv("MAYA_APP_DIR", raising=False)
    with pytest.raises(RuntimeError) as e:
        server._prepare_app_dir("2027", 7894)
    assert "プリファレンスが見つかりません" in str(e.value)


def test_preset_lease_from_launch_env(monkeypatch):
    monkeypatch.setenv("PLSMCP_DEDICATED", "1")
    monkeypatch.setenv("PLSMCP_LABEL", u"スレッドA")
    monkeypatch.setenv("PLSMCP_LEASE_TOKEN", "L17997-abc")
    lst = L.Listener(port=17997)
    assert lst.lease_info()["label"] == u"スレッドA"
    assert lst._lease_check("maya_info", "L17997-abc") is None
    assert lst._lease_check("maya_info", None)["type"] == "SessionBusy"
    monkeypatch.setenv("PLSMCP_LEASE_TOKEN", "L1-zzz")          # 別ポートの札は受け付けない
    assert L.Listener(port=17998).lease_info() is None


def test_pref_engine(tmp_path):
    from plsmaya_mcp import server
    p = tmp_path / "2027" / "prefs"
    p.mkdir(parents=True)
    (p / "userPrefs.mel").write_text('optionVar -sv "vp2RenderingEngine" "DirectX11";\n')
    assert server._pref_engine(str(tmp_path), "2027") == "DirectX11"
    assert server._pref_engine(str(tmp_path), "2026") is None
    assert server._user_env() == {} or isinstance(server._user_env(), dict)


def test_port_reservation_blocks_parallel_launch(tmp_path, monkeypatch):
    u"""0.3.1: 同時起動で同じポートを選ばない（待受前の予約）。期限切れは取り直す。閉じたら外す。"""
    from plsmaya_mcp import server, config
    monkeypatch.setattr(config, "DEDICATED_APP_ROOT", str(tmp_path / "ded"))
    assert server._reserve_port(7894, "L7894-aaa") is True
    assert server._reserve_port(7894, "L7894-bbb") is False          # 別の起動は同じポートを取れない
    f = tmp_path / "ded" / "port7894.reserve"
    old = time.time() - server.RESERVE_SECONDS - 5
    os.utime(str(f), (old, old))
    assert server._reserve_port(7894, "L7894-ccc") is True           # 期限切れは取り直す
    server._unreserve_port(7894)
    assert not f.exists()


def test_session_mismatch_detected(two):
    u"""0.3.1: session のポートで別の担当の Maya が応答したら alive=False・session_mismatch。"""
    from plsmaya_mcp import server
    a, _b = two
    mine = "L%d-1111" % a.port
    other = MayaBridge(port=a.port).call("session_claim", {"label": "他の担当"})["lease"]
    res = asyncio.run(server.maya_ping(session=mine))
    assert res["alive"] is False and res["session_mismatch"] is True and u"他の担当" in res["error"]
    ok = asyncio.run(server.maya_ping(session=other))
    assert ok["alive"] is True and ok["lease"]["token_id"] == server._token_id(other)
    server._LAUNCHED[other] = 999999                                   # 起動した pid と違う Maya
    try:
        res = asyncio.run(server.maya_ping(session=other))
        assert res["session_mismatch"] is True and "999999" in res["error"]
    finally:
        server._LAUNCHED.pop(other, None)
    MayaBridge(port=a.port).call("session_release", {}, lease=other)


def test_dedicated_moves_port_and_routes_by_session_file(tmp_path, monkeypatch):
    u"""0.3.2: 専用 Maya は指定ポートを取られていたら別の空きへ移り、session ファイルで宛先が追従する。"""
    from plsmaya_mcp import server, config
    monkeypatch.setattr(config, "DEDICATED_APP_ROOT", str(tmp_path / "ded"))
    busy = L.Listener(port=17981)
    busy.start()                                            # 他の担当の Maya が先に取ったポート
    tok = "L17981-feed"
    sf = server._session_file(tok)
    os.makedirs(os.path.dirname(sf))
    for k, v in {"PLSMCP_DEDICATED": "1", "PLSMCP_PORT_MOVE": "1", "PLSMCP_LEASE_TOKEN": tok,
                 "PLSMCP_LABEL": u"移った担当", "PLSMCP_SESSION_FILE": sf, "PLSMCP_PORT_RANGE": "17981-17985"}.items():
        monkeypatch.setenv(k, v)
    monkeypatch.setattr(plsmcp_maya, "_listener", None)
    monkeypatch.setattr(plsmcp_maya, "_safe_session", lambda *_a: None)
    try:
        lst = plsmcp_maya.start(port=17981)
        assert lst.port != 17981 and 17982 <= lst.port <= 17985
        assert lst.lease_info()["label"] == u"移った担当"      # 移った先でも札が有効
        assert server._session_port(tok) == lst.port
        res = asyncio.run(server.maya_ping(session=tok))
        assert res["alive"] is True and res["port"] == lst.port
        res = asyncio.run(server.call("node_create", {"kind": "cube", "name": "moved"}, session=tok))
        assert res["node"] == "|moved"
    finally:
        plsmcp_maya.stop()
        busy.stop()


def test_app_dir_per_launch(tmp_path, monkeypatch):
    u"""0.3.2: 起動ごとに別のプリファレンスフォルダ（前の Maya が残っていても取り合わない）。"""
    from plsmaya_mcp import server, config
    user = tmp_path / "maya"
    (user / "2027" / "prefs").mkdir(parents=True)
    (user / "2027" / "prefs" / "userPrefs.mel").write_text("// prefs")
    monkeypatch.setattr(config, "USER_MAYA_APP_DIR", str(user))
    monkeypatch.setattr(config, "DEDICATED_APP_ROOT", str(tmp_path / "ded"))
    a, _ = server._prepare_app_dir("2027", 7892, tag="aaa")
    b, _ = server._prepare_app_dir("2027", 7892, tag="bbb")
    assert a != b and os.path.isfile(os.path.join(a, "2027", "prefs", "userPrefs.mel"))
    old = time.time() - server.APP_DIR_KEEP_SECONDS - 10
    os.utime(a, (old, old))
    server._prepare_app_dir("2027", 7893, tag="ccc")
    assert not os.path.isdir(a) and os.path.isdir(b)        # 古いものだけ片付く


def test_launch_version_selection(tmp_path, monkeypatch):
    u"""0.3.5: maya_launch(version=...) の版の選び方と、起動できない時の理由。"""
    import pytest
    from plsmaya_mcp import server, config
    exes = {v: r"C:\Program Files\Autodesk\Maya{}\bin\maya.exe".format(v) for v in ("2023", "2024", "2027")}
    monkeypatch.setattr(server.glob, "glob", lambda pat: list(exes.values()))
    monkeypatch.setattr(config, "MAYA_EXE", None)
    user = tmp_path / "maya"
    for v in ("2024", "2027"):
        (user / v / "prefs").mkdir(parents=True)
    monkeypatch.setattr(config, "USER_MAYA_APP_DIR", str(user))
    monkeypatch.setenv("USERPROFILE", str(tmp_path / "nohome"))
    monkeypatch.delenv("MAYA_APP_DIR", raising=False)
    assert server._maya_exe() == exes["2027"]                     # 省略時は一番新しい版
    assert server._maya_exe("2024") == exes["2024"]
    assert server._maya_exe("Maya2024") == exes["2024"]
    assert server._maya_exe(2023) == exes["2023"]
    with pytest.raises(RuntimeError) as e:
        server._maya_exe("2026")
    assert "入っていません" in str(e.value) and "2024（起動できる）" in str(e.value) and "2023（プリファレンス無し）" in str(e.value)
    with pytest.raises(RuntimeError, match="4 桁"):
        server._maya_exe("24")
    with pytest.raises(RuntimeError) as e:
        server._prepare_app_dir("2023", 7895)
    assert "プリファレンスが見つかりません" in str(e.value) and "2027（起動できる）" in str(e.value)
    monkeypatch.setattr(config, "MAYA_EXE", exes["2024"])           # PLSMCP_MAYA_EXE は省略時だけ効く
    assert server._maya_exe() == exes["2024"]
    assert server._maya_exe("2027") == exes["2027"]


def test_launch_version_passed_and_reservation_released(tmp_path, monkeypatch):
    u"""0.3.5: 指定した版で起動し、起動できない版ではポートの予約を残さない。"""
    import pytest
    from types import SimpleNamespace
    from plsmaya_mcp import server, config
    exes = {v: r"C:\Program Files\Autodesk\Maya{}\bin\maya.exe".format(v) for v in ("2024", "2027")}
    monkeypatch.setattr(server.glob, "glob", lambda pat: list(exes.values()))
    monkeypatch.setattr(config, "MAYA_EXE", None)
    user = tmp_path / "maya"
    (user / "2024" / "prefs").mkdir(parents=True)
    monkeypatch.setattr(config, "USER_MAYA_APP_DIR", str(user))
    monkeypatch.setattr(config, "DEDICATED_APP_ROOT", str(tmp_path / "ded"))
    monkeypatch.setenv("USERPROFILE", str(tmp_path / "nohome"))
    monkeypatch.delenv("MAYA_APP_DIR", raising=False)
    monkeypatch.setattr(server, "_port_free", lambda p: True)
    monkeypatch.setattr(server, "_user_env", lambda: {})
    monkeypatch.setattr(server, "_session_file", lambda t: str(tmp_path / "s" / "x.json"))
    calls = []
    monkeypatch.setattr(server.subprocess, "Popen", lambda cmd, **kw: calls.append(cmd) or SimpleNamespace(pid=4242))
    res = server._launch("版試験", 5, version="2024")
    assert res["version"] == "2024" and calls[0][0] == exes["2024"]
    server._LAUNCHED.pop(res["session"], None)
    server._unreserve_port(res["port"])
    with pytest.raises(RuntimeError, match="プリファレンスが見つかりません"):
        server._launch("版試験", 5, version="2027")
    with pytest.raises(RuntimeError, match="入っていません"):
        server._launch("版試験", 5, version="2025")
    assert not [n for n in os.listdir(tmp_path / "ded") if n.endswith(".reserve")]   # 予約は残らない
    assert len(calls) == 1



# ---------------------------------------------------------------- 0.3.6 V2K-MCP-SAFEMODE
def _launch_env(tmp_path, monkeypatch):
    from types import SimpleNamespace
    from plsmaya_mcp import server, config
    exe = r"C:\Program Files\Autodesk\Maya2027\bin\maya.exe"
    monkeypatch.setattr(server.glob, "glob", lambda pat: [exe])
    monkeypatch.setattr(config, "MAYA_EXE", None)
    user = tmp_path / "maya"
    (user / "2027" / "prefs").mkdir(parents=True)
    (user / "2027" / "prefs" / "userPrefs.mel").write_text('optionVar -iv "TrustCenterPathAction" 1;\n')
    (user / "modules").mkdir()
    monkeypatch.setattr(config, "USER_MAYA_APP_DIR", str(user))
    monkeypatch.setattr(config, "DEDICATED_APP_ROOT", str(tmp_path / "ded"))
    monkeypatch.setenv("USERPROFILE", str(tmp_path / "nohome"))
    monkeypatch.delenv("MAYA_APP_DIR", raising=False)
    monkeypatch.setattr(server, "_port_free", lambda p: True)
    monkeypatch.setattr(server, "_user_env", lambda: {})
    monkeypatch.setattr(server, "_session_file", lambda t: str(tmp_path / "s" / "x.json"))
    calls = []
    monkeypatch.setattr(server.subprocess, "Popen",
                        lambda cmd, **kw: calls.append((cmd, kw)) or SimpleNamespace(pid=5150))
    return server, user, calls


def test_launch_trusts_own_modules_and_denies_prompts(tmp_path, monkeypatch):
    u"""0.3.6: 写しの安全確認は確認→拒否、専用の導入先と module_paths を信頼し、人の導入版より先に読む。"""
    import json
    server, user, calls = _launch_env(tmp_path, monkeypatch)
    dev = tmp_path / "dev_module"
    dev.mkdir()
    res = server._launch("安全確認", 5, module_paths=[str(dev)])
    app = res["prefs"]
    env = calls[0][1]["env"]
    order = env["MAYA_MODULE_PATH"].split(";")
    assert order[:3] == [str(dev), os.path.join(app, "2027", "modules"), os.path.join(app, "modules")]
    assert order[3] == str(user / "modules")                      # 人の導入版は後ろ
    assert res["modules"] == os.path.join(app, "modules") and os.path.isdir(res["modules"])
    prefs = open(os.path.join(app, "2027", "prefs", "userPrefs.mel"), encoding="ascii").read()
    tail = prefs[prefs.index(server.PREFS_MARK):]
    for name in server.SAFE_ASK_TO_DENY:
        assert 'optionVar -iv "{}" 2;'.format(name) in tail
    assert 'optionVar -iv "SafeModeUserSetupHashOption" 0;' in tail
    assert 'optionVar -sva "SafeModeAllowedlistPaths" "{}";'.format(app.replace("\\", "/")) in tail
    assert str(dev).replace("\\", "/") in tail
    assert prefs.index('"TrustCenterPathAction" 1') < prefs.index('"TrustCenterPathAction" 2')   # 後の値が勝つ
    assert env["PLSMCP_TRUSTED_PATHS"].split(";") == res["trusted"]
    assert json.load(open(os.path.join(app, server.APP_DIR_MARKER)))["pid"] == 5150
    server._LAUNCHED.pop(res["session"], None)
    server._unreserve_port(res["port"])


def test_launch_missing_module_path_refused(tmp_path, monkeypatch):
    import pytest
    server, _user, calls = _launch_env(tmp_path, monkeypatch)
    with pytest.raises(RuntimeError, match="module_paths のフォルダがありません"):
        server._launch("安全確認", 5, module_paths=[str(tmp_path / "nothing")])
    assert not calls
    assert not os.path.isdir(tmp_path / "ded") or not [n for n in os.listdir(tmp_path / "ded") if n.endswith(".reserve")]


def test_sweep_removes_finished_copies(tmp_path, monkeypatch):
    u"""0.3.6: 印のある写しは Maya が終わっていれば消す。印の無い写しは 2 日ルールのまま。"""
    import json
    import time as _t
    from plsmaya_mcp import server, config
    root = tmp_path / "ded"
    monkeypatch.setattr(config, "DEDICATED_APP_ROOT", str(root))
    alive = {111}
    monkeypatch.setattr(server, "_pid_is_maya", lambda pid: pid in alive)

    def mk(name, pid=None, marker=True, age=0):
        d = root / name
        (d / "2027" / "prefs").mkdir(parents=True)
        if marker:
            (d / server.APP_DIR_MARKER).write_text(json.dumps({"pid": pid}))
        if age:
            os.utime(d, (_t.time() - age, _t.time() - age))
        return d
    running = mk("s-running", pid=111)
    finished = mk("s-finished", pid=222)
    nopid_young = mk("s-nopid", pid=None)
    legacy_young = mk("s-legacy", marker=False, age=3600)
    legacy_old = mk("s-legacyold", marker=False, age=3 * 24 * 3600)
    (root / "sessions").mkdir()
    stale = root / "sessions" / "dead.json"
    stale.write_text(json.dumps({"pid": 333}))
    os.utime(stale, (_t.time() - 7200, _t.time() - 7200))
    removed = server._sweep_app_dirs()
    assert sorted(removed) == ["s-finished", "s-legacyold"]
    assert running.is_dir() and nopid_young.is_dir() and legacy_young.is_dir()
    assert not finished.exists() and not legacy_old.exists() and not stale.exists()


def test_force_quit_rules(tmp_path, monkeypatch):
    u"""0.3.6: force は使用権の札を持つ担当（使用権が空いていれば起動した担当）だけ。応答が無くても記録の pid で閉じる。"""
    import json
    import pytest
    from types import SimpleNamespace
    from plsmaya_mcp import server, config
    root = tmp_path / "ded"
    monkeypatch.setattr(config, "DEDICATED_APP_ROOT", str(root))
    (root / "sessions").mkdir(parents=True)
    tok = "L7895-abcdef0123456789"
    tid = server._token_id(tok)
    app = root / ("s-" + tid)
    app.mkdir()
    (app / server.APP_DIR_MARKER).write_text(json.dumps({"pid": 4321}))
    (root / "port7895.reserve").write_text("x")
    alive = {4321}
    killed = []
    monkeypatch.setattr(server, "_pid_is_maya", lambda pid: int(pid) in alive)
    monkeypatch.setattr(server, "_kill_pid", lambda pid: killed.append(pid) or alive.discard(int(pid)))
    removed = []
    monkeypatch.setattr(server, "_remove_app_dir", lambda d, pid=None, wait=0: removed.append(d))
    pings = {}
    monkeypatch.setattr(server, "bridge_for_port", lambda port: SimpleNamespace(
        ping=lambda timeout=3.0: pings["v"] if "v" in pings else (_ for _ in ()).throw(OSError("down"))))
    server._LAUNCHED.pop(tok, None)

    pings["v"] = {"result": {"dedicated": False, "pid": 4321, "lease": None}}        # 人の Maya
    with pytest.raises(RuntimeError, match="人が使っている"):
        server._force_quit(tok)
    pings["v"] = {"result": {"dedicated": True, "pid": 4321, "lease": {"token_id": "other", "label": "他担当"}}}
    with pytest.raises(RuntimeError, match="使用権を持っていません"):
        server._force_quit(tok)
    assert not killed
    pings["v"] = {"result": {"dedicated": True, "pid": 4321, "lease": {"token_id": tid, "label": "自分"}}}
    res = server._force_quit(tok)
    assert res["forced"] and res["quit"] and killed == [4321]
    assert not (root / "port7895.reserve").exists() and removed == [str(app)]

    alive.add(4321); killed.clear(); removed.clear()
    pings.pop("v")                                                                    # リスナーも応答しない
    res = server._force_quit(tok)
    assert res["forced"] and killed == [4321]
    res = server._force_quit(tok)                                                     # 既に終わっている
    assert res["forced"] is False and killed == [4321]
    server._LAUNCHED.pop(tok, None)


def test_dedicated_apply_safety_and_prefer_dev(tmp_path, monkeypatch):
    import sys
    from maya import cmds
    from plsmcp_maya import dedicated as D
    store = {"SafeModeAllowedlistPaths": ["C:/Users/x/trusted"]}

    def optionVar(exists=None, q=None, iv=None, sva=None):
        if exists:
            return exists in store
        if q:
            return store[q]
        if iv:
            store[iv[0]] = iv[1]
        if sva:
            store.setdefault(sva[0], []).append(sva[1])
    monkeypatch.setattr(cmds, "optionVar", optionVar, raising=False)
    app = tmp_path / "s-x"
    monkeypatch.setenv("MAYA_APP_DIR", str(app))
    monkeypatch.setenv("PLSMCP_TRUSTED_PATHS", "{};{}".format(str(app).replace("\\", "/"), tmp_path / "dev"))
    res = D.apply_safety()
    assert all(store[n] == 2 for n in D.SAFE_ASK_TO_DENY) and store["SafeModeUserSetupHashOption"] == 0
    assert len(res["trusted_added"]) == 2 and len(store["SafeModeAllowedlistPaths"]) == 3   # 重複は足さない
    assert D.apply_safety()["trusted_added"] == []
    pkg = tmp_path / "scripts" / "v2kfake"
    pkg.mkdir(parents=True)
    (pkg / "__init__.py").write_text("WHERE = 'dev'\n")
    sys.modules["v2kfake"] = type(sys)("v2kfake")
    sys.modules["v2kfake.sub"] = type(sys)("v2kfake.sub")
    out = D.prefer_dev(str(tmp_path / "scripts"), packages=["v2kfake"])
    try:
        import v2kfake
        assert v2kfake.WHERE == "dev" and sorted(out["purged"]) == ["v2kfake", "v2kfake.sub"]
        assert sys.path[0] == str(tmp_path / "scripts")
    finally:
        sys.path.remove(str(tmp_path / "scripts"))
        sys.modules.pop("v2kfake", None)
        D._DEV.pop("v2kfake", None)


def test_prefer_modules_overrides_panel_restore(tmp_path, monkeypatch):
    u"""0.3.6: パネル復元が人の導入版を先に import していても、module_paths の検証版に差し替える。"""
    import sys
    from maya import cmds
    from plsmcp_maya import dedicated as D
    dev = tmp_path / "devmod" / "toolX"
    (dev / "scripts" / "toolxpkg").mkdir(parents=True)
    (dev / "scripts" / "toolxpkg" / "__init__.py").write_text("WHERE = 'dev'\n")
    human = tmp_path / "human" / "scripts" / "toolxpkg"
    human.mkdir(parents=True)
    (human / "__init__.py").write_text("WHERE = 'human'\n")
    monkeypatch.syspath_prepend(str(human.parent))            # パネル復元が先頭に入れた状態
    import toolxpkg
    assert toolxpkg.WHERE == "human"

    def moduleInfo(listModules=False, path=False, moduleName=None):
        if listModules:
            return ["toolX", "other"]
        return {"toolX": str(dev), "other": str(tmp_path / "elsewhere")}[moduleName]
    monkeypatch.setattr(cmds, "moduleInfo", moduleInfo, raising=False)
    try:
        out = D.prefer_modules([str(tmp_path / "devmod")])
        assert [m["name"] for m in out["modules"]] == ["toolX"]
        assert out["conflicts"][0]["package"] == "toolxpkg" and "toolxpkg" in out["purged"]
        import toolxpkg as again
        assert again.WHERE == "dev"
        # 後からパネル復元が人の導入版を先頭に入れ直して import しても、検証版のまま
        sys.path.insert(0, str(human.parent))
        sys.modules.pop("toolxpkg", None)
        import toolxpkg as third
        assert third.WHERE == "dev"
        assert D.prefer_modules([])["modules"] == []
    finally:
        sys.modules.pop("toolxpkg", None)
        D._DEV.pop("toolxpkg", None)
        if str(dev / "scripts") in sys.path:
            sys.path.remove(str(dev / "scripts"))


def test_env_module_paths_fallback(tmp_path, monkeypatch):
    from plsmcp_maya import dedicated as D
    app = tmp_path / "s-1"
    monkeypatch.setenv("MAYA_APP_DIR", str(app))
    monkeypatch.delenv("PLSMCP_MODULE_PATHS", raising=False)
    monkeypatch.setenv("PLSMCP_TRUSTED_PATHS", "{};{}".format(app, tmp_path / "dev"))
    assert D._env_module_paths() == [str(tmp_path / "dev")]
    monkeypatch.setenv("PLSMCP_MODULE_PATHS", "")
    assert D._env_module_paths() == [""]


def test_remove_app_dir_retries_until_gone(tmp_path, monkeypatch):
    u"""0.3.6: 終了直後に残ったファイルがあっても、やり直して消す。"""
    from plsmaya_mcp import server
    d = tmp_path / "s-x"
    (d / "2027").mkdir(parents=True)
    calls = {"n": 0}
    import shutil
    orig = shutil.rmtree

    def flaky(path, ignore_errors=False):
        calls["n"] += 1
        if calls["n"] >= 3:
            orig(path, ignore_errors=True)
    monkeypatch.setattr(shutil, "rmtree", flaky)
    monkeypatch.setattr(server, "RMTREE_INTERVAL", 0.01)
    th = server._remove_app_dir(str(d), pid=None)
    th.join(5)
    assert calls["n"] == 3 and not d.exists()


def test_gpu_memory_env_rules(monkeypatch):
    u"""0.3.7: 専用 Maya に GPU の専用メモリを最低値として渡す。人の指定があれば触らない。"""
    from plsmaya_mcp import server, config
    monkeypatch.setattr(server, "_gpu_dedicated_mb", lambda: 32187)
    monkeypatch.setattr(config, "GPU_MEMORY_MB", None)
    env = {}
    assert server._gpu_memory_env(env) == 32187 and env["MAYA_OGS_GPU_MINIMUM_MEMORY"] == "32187"
    env = {"MAYA_OGS_GPU_MEMORY_LIMIT": "8000"}
    assert server._gpu_memory_env(env) is None and "MAYA_OGS_GPU_MINIMUM_MEMORY" not in env
    env = {"MAYA_OGS_GPU_MINIMUM_MEMORY": "4096"}
    assert server._gpu_memory_env(env) is None and env["MAYA_OGS_GPU_MINIMUM_MEMORY"] == "4096"
    monkeypatch.setattr(config, "GPU_MEMORY_MB", "off")
    env = {}
    assert server._gpu_memory_env(env) is None and not env
    monkeypatch.setattr(config, "GPU_MEMORY_MB", "12000")
    env = {}
    assert server._gpu_memory_env(env) == 12000
    monkeypatch.setattr(config, "GPU_MEMORY_MB", None)
    monkeypatch.setattr(server, "_gpu_dedicated_mb", lambda: None)     # 測れない時は渡さない
    env = {}
    assert server._gpu_memory_env(env) is None and not env
    monkeypatch.setattr(server, "_gpu_dedicated_mb", lambda: 256)      # 512 以下なら Maya の最低値のまま
    assert server._gpu_memory_env({}) is None


def test_launch_passes_gpu_memory(tmp_path, monkeypatch):
    server, _user, calls = _launch_env(tmp_path, monkeypatch)
    monkeypatch.setattr(server, "_gpu_dedicated_mb", lambda: 24564)
    res = server._launch("GPU", 5)
    assert calls[0][1]["env"]["MAYA_OGS_GPU_MINIMUM_MEMORY"] == "24564" and res["gpu_memory_mb"] == 24564
    server._LAUNCHED.pop(res["session"], None)
    server._unreserve_port(res["port"])


def test_launch_turns_off_official_mcp(tmp_path, monkeypatch):
    u"""0.3.9: 人が公式の Maya MCP Server を入れていても、専用 Maya の写しでは止める（keep の時は触らない）。"""
    from plsmaya_mcp import config
    server, user, calls = _launch_env(tmp_path, monkeypatch)
    (user / "2027" / "prefs" / "userPrefs.mel").write_text(
        'optionVar -iv "mcpBridgeEnabled" 1;\noptionVar -sv "mcpBridgeSavedToken" "secret";\n')
    res = server._launch("公式MCP", 5)
    prefs = open(os.path.join(res["prefs"], "2027", "prefs", "userPrefs.mel"), encoding="ascii").read()
    assert prefs.rindex('"mcpBridgeEnabled" 0') > prefs.index('"mcpBridgeEnabled" 1')          # 後の値が勝つ
    assert 'optionVar -sv "mcpBridgeSavedToken" "";' in prefs
    assert calls[0][1]["env"]["PLSMCP_DEDICATED_OFFICIAL_MCP"] == "off"
    server._LAUNCHED.pop(res["session"], None)
    server._unreserve_port(res["port"])
    monkeypatch.setattr(config, "DEDICATED_OFFICIAL_MCP", "keep")
    assert "mcpBridgeEnabled" not in server._dedicated_prefs_mel([])
