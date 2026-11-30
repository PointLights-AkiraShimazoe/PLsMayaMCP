このフォルダに .py を置くと、Maya 起動時(plsmcp_maya.start / reload_plugins)に自動で読み込まれます。
スタジオ固有のコマンドを、コア側を一切変更せずに追加するための場所です。

例:
    from plsmcp_maya.registry import command

    @command(mutating=True)
    def pls_export_anim(character, path):
        \"\"\"社内アニメ書き出し規約に沿って FBX を出す。\"\"\"
        ...
        return {"path": path}

追加したコマンドは MCP サーバ側の maya_list_commands に現れ、maya_call から呼べます
(サーバ側のコード変更は不要)。
