# 構成と設計判断

[← ドキュメント一覧](README.md)

## 全体

![PLsMayaMCP のつながり](images/architecture.svg)

```
AI クライアント ──stdio（MCP / JSON-RPC）──> server/（plsmaya-mcp。外部の Python）
                                                │ TCP 127.0.0.1:7890〜7899（長さ付き JSON）
                                                ▼
                                           maya/scripts/plsmcp_maya（Maya 内のリスナー）
                                                │ executeInMainThreadWithResult
                                                ▼
                                           maya.cmds（メインスレッド）
```

| 部分 | 場所 | 役割 |
|---|---|---|
| MCP サーバ | `server/src/plsmaya_mcp/` | AI クライアントとの MCP 通信、ツールの定義、専用 Maya の起動、安全検査、外部 API 連携 |
| ブリッジ | `server/src/plsmaya_mcp/bridge.py` | Maya リスナーとの TCP 通信、ポート走査、使用権の札の受け渡し |
| 安全層 | `server/src/plsmaya_mcp/safety.py` | 任意コードの静的検査、ファイルの範囲制限 |
| Maya リスナー | `maya/scripts/plsmcp_maya/listener.py` | Maya の中で待ち受け、依頼をメインスレッドで実行する。使用権を管理する |
| ハンドラ | `maya/scripts/plsmcp_maya/handlers/` | Maya 側の 93 コマンドの実体 |
| plugins | `maya/scripts/plsmcp_maya/plugins/` | 置くだけで増える追加コマンド |
| 状態アイコン | `maya/scripts/plsmcp_maya/indicator.py` | 状態別のプラグ表示・リスナーの開始／停止 |
| セットアップ | `setup.bat` / `install.py` | 依存の解決、Maya と AI クライアントへの登録 |

MCP サーバは AI クライアントが会話のたびに起動・終了します。人が手で起動する必要はありません。

---

## 通信

| 項目 | 内容 |
|---|---|
| 形式 | 4 バイトの長さ（ビッグエンディアン）＋ UTF-8 の JSON |
| 依頼 | `{"id", "method", "params", "deadline", "token", "lease"}` |
| 応答 | `{"id", "ok", "result" または "error", "elapsed_ms"}` |
| 期限 | `deadline` を過ぎた依頼は Maya 側で実行せずに捨てる |
| 認証 | `PLSMCP_TOKEN` を両方に設定すると、一致しない依頼を断る |
| 使用権 | `lease` に札を付ける。札の不一致は `SessionBusy`、失効は `LeaseLost` |

### スレッド

- 接続の受け付けと受信は別スレッドで行い、Maya を止めない
- `maya.cmds` は必ず `executeInMainThreadWithResult` でメインスレッドへ回す
- `maya_ping` だけはメインスレッドを通らずに答える。Maya が重い処理で固まっていても、「生きているが busy（何の処理中か）」を返せる

---

## 設計判断

| 判断 | 理由 |
|---|---|
| Maya の中に専用のリスナーを置く（commandPort だけに頼らない） | メインスレッドの扱い、Undo のまとまり、期限、使用権、busy の応答を Maya 側で確実に行うため。commandPort しか開いていない Maya にも `maya_bootstrap` でリスナーを入れられる |
| MCP サーバは Maya の外で動かす | MCP の SDK と依存を Maya の Python に入れずに済む。Maya の版ごとに Python が違っても、サーバは 1 つで済む |
| 専用 Maya を起動できるようにする | 人の作業中の Maya と AI の作業を分けるため。複数の AI が同時に作業できる |
| 専用 Maya は人のプリファレンスの写しで起動する | 人の環境（シェルフ・プラグイン）をそのまま使いつつ、人の設定ファイルを書き換えないため。プリファレンスが無い版は、移行画面で止まるので起動しない |
| 使用権はリスナーで管理する | 複数のサーバ（複数の AI クライアント）から同じ Maya に来る呼び出しを、1 か所で判定するため |
| 1 呼び出し = 1 Undo、失敗時は自分のまとまりだけ巻き戻す | 途中まで変わった中途半端な状態を残さないため。他人の操作を巻き戻さないよう、まとまりの名前が一致した時だけ戻す |
| 未保存シーンの破棄は MCP elicitation で確認する | `force` を付け直して再送する方式より、人が確かに見て判断できるため。非対応のクライアントでは止まる |
| 生のトレースバックは既定で返さない | AI の文脈を無駄に消費せず、内部のパスなども出さないため。全文は `PLSMCP_DEBUG=1` |
| コード実行を 3 段階に分ける | 定型処理は承認済みスクリプトにして、任意コードは最終手段にするため |
| ツールをプロファイルで絞る | ツールが多すぎると AI の選択が不安定になるため。既定は 92 個の standard |
| `mcp` を 1.x に固定する | 2.x は FastMCP の名前と場所が変わり、起動できなくなるため |
| 入れなかったもの | 強制的な自動更新、テレメトリ、非同期ジョブ |

---

## テスト

`tests/fake_maya` のモック Maya で、サーバとリスナーの往復を試験します。Maya が無い環境でも実行できます。

```powershell
cd <REPO>
uv run --directory server --with pytest pytest ..\tests -q
```

コード構造図（構成・処理の流れ）は [diagrams/](diagrams/README.md) にあります。
