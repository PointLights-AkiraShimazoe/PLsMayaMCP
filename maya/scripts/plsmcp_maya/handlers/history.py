# -*- coding: utf-8 -*-
"""history: Undo/Redo。各 mutating ツールは1チャンク=1手で戻せる。"""
from maya import cmds

from ..registry import command


@command()
def history_undo(steps=1):
    names = []
    for _ in range(max(1, int(steps))):
        names.append(cmds.undoInfo(q=True, undoName=True))
        cmds.undo()
    return {"undone": names}


@command()
def history_redo(steps=1):
    names = []
    for _ in range(max(1, int(steps))):
        names.append(cmds.undoInfo(q=True, redoName=True))
        cmds.redo()
    return {"redone": names}


@command()
def history_status():
    return {"undo_enabled": cmds.undoInfo(q=True, state=True),
            "next_undo": cmds.undoInfo(q=True, undoName=True),
            "next_redo": cmds.undoInfo(q=True, redoName=True),
            "queue_length": cmds.undoInfo(q=True, length=True)}
