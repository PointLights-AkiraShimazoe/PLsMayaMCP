import threading

_main = threading.Lock()


def executeInMainThreadWithResult(fn, *args, **kwargs):
    # 実 Maya と同様に「メインスレッドは1本」= 直列実行を再現
    with _main:
        return fn(*args, **kwargs)


_deferred = []


def executeDeferred(fn, *args, **kwargs):
    # 試験では実行せず記録だけ（Maya の終了などを試験中に起こさない）
    _deferred.append((fn, args, kwargs))
