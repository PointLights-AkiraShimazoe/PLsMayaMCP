# userSetup.py に追記する例(Maya 起動時にリスナー自動起動+メニュー追加)
import maya.utils


def _plsmcp_boot():
    try:
        import plsmcp_maya
        plsmcp_maya.install_menu()
        plsmcp_maya.start()          # 127.0.0.1:7890〜 / 任意コード実行は既定で有効(PLSMCP_EXEC=0 で無効)
    except Exception as e:
        print("[PLsMayaMCP] boot failed:", e)


maya.utils.executeDeferred(_plsmcp_boot)
