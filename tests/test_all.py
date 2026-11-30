# -*- coding: utf-8 -*-
"""モック Maya を使った結合テスト(プロトコル・Undo巻き戻し・期限切れ・ハング検知・サーバ登録)。"""
import asyncio
import ast
import glob
import os
import threading
import time

import pytest

os.environ["PLSMCP_PORT"] = "17890"
os.environ["PLSMCP_PROFILE"] = "full"
os.environ["PLSMCP_EXEC"] = "1"
os.environ["PLSMCP_ENABLE_EXTERNAL"] = "1"
os.environ["PLSMCP_AUTO_BOOTSTRAP"] = "0"
os.environ["PLSMCP_PLUGIN_DIRS"] = os.path.join(os.path.dirname(__file__), "fixtures", "plugins")
os.environ["PLSMCP_SCRIPT_DIRS"] = os.path.join(os.path.dirname(__file__), "fixtures", "scripts")

from maya import cmds  # noqa: E402  (fake)
import plsmcp_maya  # noqa: E402
from plsmcp_maya import registry  # noqa: E402
from plsmaya_mcp import safety  # noqa: E402
from plsmaya_mcp.bridge import MayaBridge, MayaError  # noqa: E402


@pytest.fixture(scope="module", autouse=True)
def listener():
    lst = plsmcp_maya.start(port=17890)
    yield lst
    plsmcp_maya.stop()


@pytest.fixture(autouse=True)
def clean():
    cmds.reset()


def test_ping():
    r = MayaBridge(port=17890).ping()["result"]
    assert r["alive"] and not r["busy"] and r["commands"] > 60


def test_create_move_verify():
    b = MayaBridge(port=17890)
    n = b.call("node_create", {"kind": "cube", "name": "box"})
    assert n["node"] == "|box"
    b.call("scene_snapshot", {})
    b.call("node_set_transform", {"node": "box", "translate": [0, 2, 0]})
    diff = b.call("scene_compare_snapshot", {})
    assert diff["summary"]["changed"] == 1
    res = b.call("assert_checks", {"checks": [
        {"type": "exists", "node": "box"},
        {"type": "attr_equals", "node": "box", "attr": "translateY", "value": 2},
        {"type": "bbox_min_y_gte", "node": "box", "value": 1.4},
        {"type": "not_exists", "node": "ghost"},
    ]})
    assert res["all_passed"], res


def test_unknown_param_is_actionable():
    with pytest.raises(MayaError) as e:
        MayaBridge(port=17890).call("node_create", {"kind": "cube", "colour": "red"})
    msg = e.value.format()
    assert "未知の引数" in msg and "受け付ける引数" in msg


def test_node_not_found_suggests_candidates():
    b = MayaBridge(port=17890)
    b.call("node_create", {"kind": "cube", "name": "wheel_L"})
    with pytest.raises(MayaError) as e:
        b.call("node_get_transform", {"node": "wheel_l"})
    assert "wheel_L" in e.value.format()


def test_failed_mutation_rolls_back():
    b = MayaBridge(port=17890)
    with pytest.raises(MayaError) as e:
        # cube は作られるが parent が存在せず失敗 → cube も巻き戻るべき
        b.call("node_create", {"kind": "cube", "name": "orphan", "parent": "no_such_grp"})
    assert "巻き戻し" in e.value.format()
    assert cmds.ls("orphan") == []


def test_expired_request_is_discarded():
    r = registry.dispatch("node_create", {"kind": "cube"}, deadline=time.time() - 1)
    assert not r["ok"] and r["error"]["type"] == "Expired"
    assert cmds.ls("pCube1") == []


def test_busy_detection_and_timeout_diagnosis():
    @registry.command(name="_test_sleep")
    def _sleep(sec):
        time.sleep(sec)
        return {"slept": sec}

    b = MayaBridge(port=17890)
    t = threading.Thread(target=lambda: b.call("_test_sleep", {"sec": 1.5}, timeout=5))
    t.start()
    time.sleep(0.3)
    st = MayaBridge(port=17890).ping()["result"]
    assert st["busy"] and st["busy_method"] == "_test_sleep"
    t.join()
    # タイムアウト時は ping で busy を判別して返す
    b2 = MayaBridge(port=17890)
    t2 = threading.Thread(target=lambda: MayaBridge(port=17890).call("_test_sleep", {"sec": 1.5}, timeout=5))
    t2.start()
    time.sleep(0.2)
    with pytest.raises(MayaError) as e:
        b2.call("scene_info", {}, timeout=0.5)
    assert e.value.err["type"] == "Timeout" and "処理中" in e.value.err["message"]
    t2.join()
    time.sleep(1.0)
    del registry.COMMANDS["_test_sleep"]


def test_exec_gate():
    plsmcp_maya.set_allow_exec(False)
    with pytest.raises(MayaError) as e:
        MayaBridge(port=17890).call("script_exec_mel", {"code": "ls"})
    assert e.value.err["type"] == "Forbidden"
    plsmcp_maya.set_allow_exec(True)
    assert MayaBridge(port=17890).call("script_exec_mel", {"code": "ls"})["result"] == "mel:ls"
    plsmcp_maya.set_allow_exec(False)


def test_safety_checker():
    for bad in ["import subprocess", "import os\nos.remove('x')", "open('a','w')", "eval('1')",
                "().__class__.__subclasses__()", "from urllib import request"]:
        with pytest.raises(safety.UnsafeCode):
            safety.check_python(bad)
    safety.check_python("result = cmds.ls(type='mesh')\nprint(open('a').read())")
    with pytest.raises(safety.UnsafeCode):
        safety.check_mel('system("del x")')
    # 0.3.4: importlib.reload と cmds.rename だけ許可。抜け道は塞いだまま
    safety.check_python("import importlib\nimport mymod\nimportlib.reload(mymod)")
    safety.check_python("from importlib import reload")
    safety.check_python("cmds.rename('a', 'b')\nmc.rename('a', 'b')")
    for bad in ["import importlib\nimportlib.import_module('subprocess')", "from importlib import import_module",
                "import importlib.util", "from importlib.util import spec_from_file_location",
                "import os\nos.rename('a', 'b')", "x.rename('a', 'b')"]:
        with pytest.raises(safety.UnsafeCode):
            safety.check_python(bad)


def test_server_tools_match_maya_commands():
    from plsmaya_mcp import server
    tools = asyncio.run(server.mcp.list_tools())
    names = {t.name for t in tools}
    server_only = {"maya_ping", "maya_bootstrap", "maya_sessions", "maya_use_session",
                   "maya_claim", "maya_release", "maya_launch", "maya_quit_dedicated",
                   "polyhaven_search", "polyhaven_download", "sketchfab_search",
                   "sketchfab_download", "rodin_generate", "rodin_status", "rodin_import",
                       "host_build_list", "host_build_start", "host_build_status", "host_build_stop"}
    missing = sorted(n for n in names - server_only if n not in registry.COMMANDS)
    assert not missing, missing
    # Maya側にあってサーバで公開していないコマンドが無いか
    # （plugins/ のコマンドは maya_call 経由で呼ぶ設計なので、サーバのツール一覧には出ない）
    from_plugins = {n for n, c in registry.COMMANDS.items()
                    if getattr(c.fn, "__module__", "").startswith("plsmcp_plugin_")}
    unexposed = sorted(set(registry.COMMANDS) - names - from_plugins - {"_test_sleep", "test_plugin_echo"})
    assert not unexposed, unexposed
    # 全ツールに説明とアノテーションがある
    for t in tools:
        assert t.description, t.name
        assert t.annotations is not None, t.name
    print("\nTOOLS:", len(names))


def test_server_call_through_mcp():
    from plsmaya_mcp import server
    server.bridge.port = 17890
    res = asyncio.run(server.mcp.call_tool("node_create", {"kind": "cube", "name": "viaMcp",
                                                           "translate": [1, 2, 3]}))
    text = str(res)
    assert "viaMcp" in text
    assert cmds.xform("viaMcp", q=True, translation=True) == [1, 2, 3]


def test_all_maya_handlers_parse():
    for f in glob.glob(os.path.join(os.path.dirname(__file__), "..", "maya", "scripts", "**", "*.py"),
                       recursive=True):
        ast.parse(open(f, encoding="utf-8").read(), f)


# ---------------------------------------------------------------- Maya実装から取り込んだ機能
def test_plugin_folder_and_maya_call():
    """plugins/ に置いたコマンドが登録され、サーバ改修なしで maya_call から呼べる。"""
    b = MayaBridge(port=17890)
    names = [c["name"] for c in b.call("maya_list_commands", {"pattern": "test_*"})["commands"]]
    assert "test_plugin_echo" in names
    res = b.call("maya_call", {"command_name": "test_plugin_echo", "params": {"text": "yo"}})
    assert res["result"]["echo"] == "yo"
    with pytest.raises(MayaError) as e:
        b.call("maya_call", {"command_name": "maya_call", "params": {}})
    assert "再帰" in e.value.format()


def test_any_thread_command_answers_while_busy():
    """thread="any" のコマンドは、Mayaメインスレッドが塞がっていても即答する。"""
    @registry.command(name="_test_sleep2")
    def _sleep(sec):
        time.sleep(sec)
        return {"slept": sec}

    t = threading.Thread(target=lambda: MayaBridge(port=17890).call("_test_sleep2", {"sec": 1.2}, timeout=5))
    t.start()
    time.sleep(0.3)
    started = time.time()
    res = MayaBridge(port=17890).call("maya_list_commands", {"limit": 5}, timeout=2)
    assert res["total"] > 60 and time.time() - started < 1.0
    t.join()
    del registry.COMMANDS["_test_sleep2"]


def test_approved_script_runs_without_exec_permission():
    plsmcp_maya.set_allow_exec(False)
    b = MayaBridge(port=17890)
    listed = b.call("script_list_approved", {})
    assert any(s["name"] == "hello_script" and s["main_params"] == ["times"] for s in listed["scripts"])
    out = b.call("script_run_approved", {"name": "hello_script", "params": {"times": 2}})
    assert out["result"]["greeting"].strip() == "hello hello"
    # 書き込みは allow_exec が必要
    with pytest.raises(MayaError) as e:
        b.call("script_write_module", {"name": "tmp_mod", "code": "def main():\n    return 1\n"})
    assert e.value.err["type"] == "Forbidden"


def test_write_module_then_run(tmp_path):
    plsmcp_maya.set_allow_exec(True)
    registry.SETTINGS["script_dirs"] = [str(tmp_path)]
    b = MayaBridge(port=17890)
    b.call("script_write_module", {"name": "made_by_ai", "code": "def main(x=1):\n    return x * 3\n"})
    assert (tmp_path / "made_by_ai.py").exists()
    assert b.call("script_run_approved", {"name": "made_by_ai", "params": {"x": 4}})["result"] == 12
    plsmcp_maya.set_allow_exec(False)
    registry.SETTINGS["script_dirs"] = [os.path.join(os.path.dirname(__file__), "fixtures", "scripts")]


def test_maya_safety_patterns():
    for bad, word in [("cmds.delete()", "絞らない"), ("cmds.undoInfo(state=False)", "巻き戻し"),
                      ("cmds.file(new=True, force=True)", "scene_new"),
                      ("cmds.unloadPlugin('mtoa')", "unloadPlugin")]:
        with pytest.raises(safety.UnsafeCode) as e:
            safety.check_python(bad)
        assert word in str(e.value)
    safety.check_python("cmds.delete('pCube1')")


def test_bootstrap_payload_via_commandport():
    """commandPort に送る内容が Maya 側リスナーを起動する Python になっている。"""
    import socket as sk
    got = []
    srv = sk.socket(); srv.setsockopt(sk.SOL_SOCKET, sk.SO_REUSEADDR, 1)
    srv.bind(("127.0.0.1", 17001)); srv.listen(1)

    def serve():
        c, _ = srv.accept()
        got.append(c.recv(4096).decode("utf-8"))
        c.sendall(b"1\n"); c.close()

    th = threading.Thread(target=serve); th.start()
    b = MayaBridge(port=17999)  # リスナーは居ないポート
    with pytest.raises(MayaError) as e:
        b.bootstrap(commandport=17001, wait=0.5)
    th.join(); srv.close()
    payload = got[0]
    assert payload.startswith("python(") and "import plsmcp_maya" in payload
    assert "plsmcp_maya.start(port=17999)" in payload
    assert e.value.err["type"] == "BootstrapFailed"


def test_session_scan():
    found = MayaBridge(port=17890).scan(count=1)
    assert any(f["port"] == 17890 and f["alive"] for f in found)


def test_elicitation_fallback_on_unsaved_scene():
    """未保存のままシーンを作り直そうとすると、確認が取れない環境では明確なエラーで止まる。"""
    from plsmaya_mcp import server
    server.bridge.use_port(17890)
    MayaBridge(port=17890).call("node_create", {"kind": "cube"})  # modified=True にする
    with pytest.raises(Exception) as e:
        asyncio.run(server.mcp.call_tool("scene_new", {}))
    msg = str(e.value)
    assert "未保存" in msg and "確認ダイアログに対応していません" in msg


def test_no_raw_traceback_by_default():
    with pytest.raises(MayaError) as e:
        MayaBridge(port=17890).call("node_get_transform", {"node": "nope"})
    assert "Traceback" not in e.value.format()
