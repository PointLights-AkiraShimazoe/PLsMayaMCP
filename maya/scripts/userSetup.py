# -*- coding: utf-8 -*-
"""Maya モジュールの読込時に、待受の状態にかかわらずボタンを配置する。"""
def _plsmcp_install_button():
    from plsmcp_maya import indicator
    indicator.install()


from maya import cmds as _plsmcp_cmds, utils as _plsmcp_utils
if not _plsmcp_cmds.about(batch=True):
    _plsmcp_utils.executeDeferred(_plsmcp_install_button)
