"""実Mayaを起動せず、Windows標準環境の復元と専用起動への受け渡しを確認する。"""
import os
import sys
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "server" / "src"))
from plsmaya_mcp import server


class LaunchEnvironmentTests(unittest.TestCase):
    @unittest.skipUnless(os.name == "nt", "Windows標準APIの試験")
    def test_restores_synthesized_variables_from_filtered_parent(self):
        keys = ("ALLUSERSPROFILE", "COMMONPROGRAMFILES", "COMMONPROGRAMFILES(X86)",
                "COMPUTERNAME", "OS", "SYSTEMROOT", "USERPROFILE", "PATH")
        minimal = {key: os.environ[key] for key in ("SYSTEMROOT", "SYSTEMDRIVE", "WINDIR")
                   if key in os.environ}
        with patch.dict(os.environ, minimal, clear=True):
            env = server._user_env()
        self.assertFalse([key for key in keys if not env.get(key)])
        self.assertTrue(all(key == key.upper() for key in env))
        self.assertEqual(len(env), len({key.upper() for key in env}))

    def test_launch_receives_standard_environment_and_keeps_isolation(self):
        with tempfile.TemporaryDirectory() as work:
            app = str(Path(work) / "dedicated")
            native = {"PATH": "native-path", "COMMONPROGRAMFILES": "native-common",
                      "MAYA_MODULE_PATH": "native-modules"}
            process = SimpleNamespace(pid=123456789)
            with patch.object(server, "_port_free", return_value=True), \
                 patch.object(server, "_reserve_port", return_value=True), \
                 patch.object(server, "_user_env", return_value=native), \
                 patch.object(server, "_maya_exe", return_value="C:/Maya2027/bin/maya.exe"), \
                 patch.object(server, "_prepare_app_dir", return_value=(app, work)), \
                 patch.object(server, "_session_file", return_value=str(Path(work) / "session.json")), \
                 patch.object(server, "_pref_engine", return_value=None), \
                 patch.object(server.subprocess, "Popen", return_value=process) as launch:
                result = server._launch("環境試験", 7)
            env = launch.call_args.kwargs["env"]
            self.assertEqual(env["PATH"], "native-path")
            self.assertNotIn("Path", env)
            self.assertEqual(env["COMMONPROGRAMFILES"], "native-common")
            self.assertEqual(env["MAYA_APP_DIR"], app)
            self.assertEqual(env["PLSMCP_DEDICATED"], "1")
            self.assertEqual(env["PLSMCP_LEASE_TOKEN"], result["session"])
            self.assertEqual(env["PLSMCP_LEASE_TTL"], "420.0")
            # 0.3.6: 専用の導入先を人の導入版より先に読む
            self.assertEqual(env["MAYA_MODULE_PATH"].split(";"),
                             [os.path.join(app, "2027", "modules"), os.path.join(app, "modules"), "native-modules"])
            self.assertIn(app.replace("\\", "/"), env["PLSMCP_TRUSTED_PATHS"])
            self.assertEqual(launch.call_count, 1)
            server._LAUNCHED.pop(result["session"], None)

    def test_environment_failure_does_not_launch_or_leave_reservation(self):
        with patch.object(server, "_port_free", return_value=True), \
             patch.object(server, "_reserve_port", return_value=True), \
             patch.object(server, "_unreserve_port") as release, \
             patch.object(server, "_user_env", side_effect=OSError("環境取得失敗")), \
             patch.object(server.subprocess, "Popen") as launch:
            with self.assertRaisesRegex(OSError, "環境取得失敗"):
                server._launch("失敗試験")
            release.assert_called_once()
            launch.assert_not_called()


if __name__ == "__main__":
    unittest.main()
