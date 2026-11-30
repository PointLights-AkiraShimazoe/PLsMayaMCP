# 機能を増やす

[← ドキュメント一覧](README.md)

サーバのコードを触らずに、AI ができることを増やす方法が 2 つあります。

| 方法 | 置く場所 | 向いているもの |
|---|---|---|
| plugins（コマンド） | `maya/scripts/plsmcp_maya/plugins/` | 引数と戻り値がはっきりした、繰り返し使う操作 |
| 承認済みスクリプト | `approved_scripts/`（`PLSMCP_SCRIPT_DIRS`） | スタジオの定型処理。任意コード実行を止めた環境でも使える |

---

## plugins（コマンド）を足す

`plugins/` に `.py` を置き、関数に `@command` を付けます。

```python
# maya/scripts/plsmcp_maya/plugins/studio_export.py
from plsmcp_maya.registry import command


@command(mutating=True)
def studio_export_anim(character, path):
    """社内のアニメ書き出し規約に沿って FBX を書き出す。"""
    from maya import cmds
    # ...
    return {"path": path}
```

- `mutating=True` を付けると、変更系のツールと同じく 1 回の呼び出しが Undo 1 回分になり、失敗時は巻き戻されます
- docstring の 1 行目が、`maya_list_commands` に出る説明になります。AI が読んで使い方を判断するので、何をするかを具体的に書きます
- 戻り値は JSON にできる値（dict・list・文字列・数値）にします

### 読み込む

| 方法 | 再起動 |
|---|---|
| `maya_reload_plugins(session=…)` を呼ぶ | 不要 |
| Maya を起動し直す | — |

`maya_reload_plugins` は plugins 全体を読み直します。計測中の処理などがあれば、先に終わらせてください。

### AI から呼ぶ

```text
maya_list_commands(pattern="studio_*")          → 追加したコマンドと引数が見える
maya_call(command_name="studio_export_anim", params={"character": "…", "path": "…"})
```

`maya_call` も、引数の検査と Undo の扱いは通常のツールと同じです。サンプルは `plugins/example_pls_tools.py.sample`、同梱のコマンドは [tools.md](tools.md#plugins-に同梱しているコマンドmaya_call-で呼ぶ) にあります。

### 別のフォルダに置く

`PLSMCP_PLUGIN_DIRS`（`;` 区切り）に書いたフォルダも読み込みます。Maya 側で読む環境変数なので、Maya の起動環境（`Maya.env` など）に設定します。社内専用・案件専用のコマンドは、リポジトリの外のフォルダに置くと、リポジトリを共有する時に混ざりません。

---

## 承認済みスクリプトを置く

```python
# approved_scripts/playblast_all.py
"""全カメラでプレイブラストを書き出す。"""


def main(output_dir, width=1920, height=1080):
    from maya import cmds
    # ...
    return {"files": [...]}
```

AI からは次のように使います。

```text
script_list_approved(session=…)                                    → 一覧と main() の引数（実行はしない）
script_run_approved(name="playblast_all", params={"output_dir": "…"}, session=…)
```

- 任意コード実行を止めた環境（`PLSMCP_EXEC=0`）でも使えます
- AI が書いたコードを `script_write_module` で保存し、人が中身を確かめてから承認済みスクリプトとして残す、という使い方もできます

### 探索先

| Maya | 探索先 |
|---|---|
| 専用 Maya（`maya_launch`） | MCP サーバの `PLSMCP_SCRIPT_DIRS`。`setup.bat` は `<REPO>\approved_scripts` を登録します |
| 人の Maya | Maya の起動環境の `PLSMCP_SCRIPT_DIRS`。無ければ `~/plsmcp_scripts` |

---

## 共有する時の注意

`plugins/` と `approved_scripts/` に置いたファイルは、リポジトリに入ります。案件名・社内のパス・独自の命名規則が入ったものは、`.gitignore` に追記するか、`PLSMCP_PLUGIN_DIRS` で指す別フォルダへ置いてください。
