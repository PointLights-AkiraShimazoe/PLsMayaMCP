# -*- coding: utf-8 -*-
"""指定フォルダの画像等を 127.0.0.1 で一時的に配信する（ブラウザから社内 Wiki へ添付するための受け渡し用）。

main(root, port=8765, seconds=600, stop=False)
  root    : 配信するフォルダ（この中のファイルだけ。サブフォルダ・上位は不可）
  port    : 待受ポート（127.0.0.1 のみ。外部からは届かない）
  seconds : 自動停止までの秒数
  stop    : True なら起動中のサーバを止める
GET のみ。CORS と Private Network Access のヘッダを付けるので、https のページの fetch から読める。
"""
import os
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

_SERVER = {"httpd": None, "timer": None}
_TYPES = {".png": "image/png", ".jpg": "image/jpeg", ".jpeg": "image/jpeg", ".gif": "image/gif",
          ".json": "application/json", ".html": "text/html; charset=utf-8", ".txt": "text/plain; charset=utf-8"}


def _stop():
    """このスクリプトが立てたサーバを全部止める（スクリプトが読み直されて _SERVER が空でも止まるよう gc で探す）。"""
    import gc
    for o in gc.get_objects():
        if isinstance(o, ThreadingHTTPServer) and getattr(o, "_plsmcp_serve", False):
            try:
                o.shutdown()
                o.server_close()
            except Exception:
                pass
    _SERVER["httpd"] = None


def main(root, port=8765, seconds=600, stop=False):
    if stop:
        _stop()
        return {"stopped": True}
    root = os.path.abspath(root)
    if not os.path.isdir(root):
        raise RuntimeError("フォルダがありません: {}".format(root))
    _stop()

    class Handler(BaseHTTPRequestHandler):
        def _cors(self):
            self.send_header("Access-Control-Allow-Origin", "*")
            self.send_header("Access-Control-Allow-Methods", "GET, OPTIONS")
            self.send_header("Access-Control-Allow-Headers", "*")
            self.send_header("Access-Control-Allow-Private-Network", "true")

        def do_OPTIONS(self):
            self.send_response(204)
            self._cors()
            self.end_headers()

        def do_GET(self):
            name = os.path.basename(self.path.split("?")[0].lstrip("/"))
            path = os.path.join(root, name)
            if not name or not os.path.isfile(path):
                self.send_response(404)
                self._cors()
                self.end_headers()
                return
            with open(path, "rb") as f:
                data = f.read()
            self.send_response(200)
            self._cors()
            self.send_header("Content-Type", _TYPES.get(os.path.splitext(name)[1].lower(), "application/octet-stream"))
            self.send_header("Content-Length", str(len(data)))
            self.end_headers()
            self.wfile.write(data)

        def log_message(self, *args):
            pass

    httpd = ThreadingHTTPServer(("127.0.0.1", int(port)), Handler)
    httpd._plsmcp_serve = True
    _SERVER["httpd"] = httpd
    threading.Thread(target=httpd.serve_forever, daemon=True).start()
    t = threading.Timer(float(seconds), _stop)
    t.daemon = True
    t.start()
    _SERVER["timer"] = t
    return {"url": "http://127.0.0.1:{}/".format(port), "root": root,
            "files": sorted(os.listdir(root)), "seconds": seconds}
