# コード図

[← ドキュメント一覧](../README.md)

[Archify](https://github.com/tt-a1i/archify) で作った、PLsMayaMCP の中の作りの図です（開発者向け）。各図の左側に、関わるファイルの一覧が出ます。

| 図 | 中身 |
|---|---|
| [PLs プラグの切替](listener-toggle.html) | ステータスラインの PLs プラグ：起動時の表示、クリックでの開始・停止、使用中の確認 |
| [セットアップの流れ](setup.html) / [構成](setup-architecture.html) | `setup.bat` と `install.py` がすること |
| [専用 Maya の起動と終了](dedicated-launch.html) / [構成](dedicated-launch-architecture.html) | `maya_launch` から専用 Maya が使えるまで、閉じた後の片付け、応答しない時の強制終了、GPU メモリの受け渡し |
| [ホストでビルドを回す](host-build.html) / [構成](host-build-architecture.html) | `host_build_start` から結果を読むまで |
| [Voice2Key の流れ](voice2key.html) / [構成](voice2key-architecture.html) | `plugins/voice2key.py`：人物登録・ポーズ登録から、解析・キー・統合まで |

編集できる元の JSON は同じフォルダの `*.json`、図のカードとファイルの対応は `*-paths.json` です。Archify の画面の固定の文字は英語です。

## 作り直し方

リポジトリのルートから実行します。`<archify>` は Archify を取得した場所です（このリポジトリには入れていません）。

```powershell
node <archify>/bin/archify.mjs validate workflow docs/diagrams/setup.json --quality showcase --json
node <archify>/bin/archify.mjs deliver  workflow docs/diagrams/setup.json docs/diagrams/setup.html --quality showcase --json
node <archify>/bin/archify.mjs deliver  architecture docs/diagrams/setup-architecture.json docs/diagrams/setup-architecture.html --quality showcase --json
```

ほかの図も同じで、流れの図は `workflow`、構成の図は `architecture` を指定します。左側のファイルの一覧は、deliver の後に `inject-paths.mjs <図の HTML> <*-paths.json>` で付け直します（deliver が HTML を上書きするため）。
