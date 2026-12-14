# -*- coding: utf-8 -*-
"""plugins/voice2key.py: Voice2Key が無い Maya でも読み込めて、未導入として答える。"""
import importlib.util
import os
import sys

from plsmcp_maya import registry

PLUGIN = os.path.join(os.path.dirname(__file__), "..", "maya", "scripts", "plsmcp_maya", "plugins", "voice2key.py")


def _load():
    before = dict(registry.COMMANDS)
    spec = importlib.util.spec_from_file_location("plsmcp_plugin_voice2key_test", PLUGIN)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    added = {n for n, c in registry.COMMANDS.items() if c.fn.__module__ == spec.name}
    return mod, added, before


def test_voice2key_plugin_registers_and_reports_not_installed():
    sys.modules.pop("plsVoice2Key", None)
    mod, added, before = _load()
    try:
        assert {"voice2key_status", "voice2key_character_create", "voice2key_controllers_add",
                "voice2key_pose_register", "voice2key_analyze", "voice2key_auto_keys",
                "voice2key_live", "voice2key_live_merge"} <= added
        # 名前が全部 voice2key_ で始まる（開発用の v2k_ と混ざらない）
        assert all(n.startswith("voice2key_") for n in added)
        # 書き換える操作は Undo 付き
        for n in ("voice2key_controllers_add", "voice2key_pose_register", "voice2key_auto_keys"):
            assert registry.COMMANDS[n].mutating, n
        r = registry.COMMANDS["voice2key_status"].fn()
        assert r["installed"] is False and "plsVoice2Key" in r["reason"]
        assert mod._LANES["mouth"] == "ph" and mod._KIND_ALIAS["感情"] == "emo"
    finally:
        for n in added:
            if n in before:
                registry.COMMANDS[n] = before[n]
            else:
                registry.COMMANDS.pop(n, None)
