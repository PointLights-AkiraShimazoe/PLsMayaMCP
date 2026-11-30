# -*- coding: utf-8 -*-
from plsmcp_maya.registry import command


@command()
def test_plugin_echo(text="hi"):
    """テスト用: 受け取った文字列をそのまま返すスタジオ追加コマンド。"""
    return {"echo": text}
