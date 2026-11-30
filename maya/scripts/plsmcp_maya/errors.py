# -*- coding: utf-8 -*-
"""AIが自己修正できる「行動可能なエラー」を返すための例外クラス群。

設計方針:
    エラーメッセージは「何が起きたか」だけでなく「次に何をすればよいか(hint)」を含める。
    MCP経由のAIは画面を見られないため、エラー文そのものが唯一のフィードバックになる。
"""


class MCPError(Exception):
    """ハンドラから投げる標準エラー。hint はAIへの次アクション提案。"""

    def __init__(self, message, hint=None, data=None):
        super().__init__(message)
        self.message = message
        self.hint = hint
        self.data = data or {}


class NodeNotFound(MCPError):
    pass


class InvalidParams(MCPError):
    pass


class Forbidden(MCPError):
    pass


class Expired(MCPError):
    """MCPサーバ側でタイムアウト済みのリクエスト。遅延実行による事故を防ぐため破棄する。"""
    pass
