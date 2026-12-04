# -*- coding: utf-8 -*-
"""Maya メインメニューに「PLs MCP」を追加する。"""
from maya import cmds

MENU = "PLsMayaMCPMenu"


def _refresh(*_):
    import plsmcp_maya as pm
    st = pm.status()
    cmds.menuItem("PLsMCP_status", e=True,
                  label="状態: {}  port={}  clients={}".format(
                      "起動中" if st["running"] else "停止", st["port"], st["clients"]))
    cmds.menuItem("PLsMCP_exec", e=True, checkBox=st["allow_exec"])


def install_menu():
    import plsmcp_maya as pm
    from . import indicator
    if cmds.menu(MENU, exists=True):
        cmds.deleteUI(MENU)
    cmds.menu(MENU, label="PLs MCP", parent="MayaWindow", tearOff=True, postMenuCommand=_refresh)
    cmds.menuItem("PLsMCP_status", label="状態", enable=False)
    cmds.menuItem(divider=True)
    cmds.menuItem(label="Start Listener", command=lambda *_: pm.start())
    cmds.menuItem(label="Stop Listener", command=indicator.stop_listener)
    cmds.menuItem(divider=True)
    cmds.menuItem("PLsMCP_exec", label="Allow Script Exec (任意コード実行)", checkBox=False,
                  command=lambda v: pm.set_allow_exec(v))
