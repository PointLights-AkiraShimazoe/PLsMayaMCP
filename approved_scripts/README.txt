承認済みスクリプト置き場（PLSMCP_SCRIPT_DIRS）。

ここに置いた .py の main(**kwargs) は、任意コード実行の許可なしで
script_run_approved から呼べます。定型作業はここに昇格させてください。

例: playblast_all.py
    \"\"\"全カメラでプレイブラストを書き出す。\"\"\"
    def main(output_dir, width=1920, height=1080):
        ...
        return {"files": [...]}
