"""在隔离的发布目录中运行入口，避免修改开发环境的依赖和日志。"""

import shutil
import subprocess
import sys
from pathlib import Path
from zipfile import ZipFile

import pytest


@pytest.fixture
def run_agent(tmp_path):
    agent = tmp_path / "agent"
    agent.mkdir()
    shutil.copy(Path(__file__).parents[1] / "agent/main.py", agent)
    (agent / "utils.py").write_text("import logging as logger\n")
    (agent / "agent_allfile.py").touch()
    (tmp_path / "interface.json").write_text('{"version":"test"}')
    (tmp_path / "config").mkdir()
    (tmp_path / "config/pip_config.json").write_text('{"enable_pip_install":false}')

    def run(*args):
        # 模拟 Windows 包，MFA 已清理根目录的重复 DLL。
        return subprocess.run(
            [
                sys.executable,
                "-X",
                "utf8",
                "-S",
                "-c",
                "import sys, platform, runpy; sys.platform = 'win32'; "
                "platform.machine = lambda: 'AMD64'; "
                "runpy.run_path('agent/main.py', run_name='__main__')",
                *args,
            ],
            cwd=tmp_path,
            capture_output=True,
            encoding="utf-8",
            timeout=10,
        )

    return run


@pytest.mark.parametrize("args", [(), ("",)])
def test_missing_socket_id_fails_before_loading_agent(run_agent, args):
    result = run_agent(*args)
    assert result.returncode != 0
    assert "缺少 socket_id" in result.stderr


@pytest.mark.parametrize("socket_id", ["abc123", "12345", "fail"])
def test_upgrade_uses_matching_bindings_and_native_library(
    tmp_path, run_agent, socket_id
):
    native = tmp_path / "runtimes/win-x64/native"
    native.mkdir(parents=True)
    (native / "MaaAgentServer.dll").touch()
    (tmp_path / "requirements.txt").write_text("maafw==5.14.3\n")
    (tmp_path / "agent/maa.py").write_text("raise RuntimeError('stale installation')")
    deps = tmp_path / "deps"
    deps.mkdir()
    (deps / "maafw-5.10.5-py3-none-win_amd64.whl").touch()
    with ZipFile(deps / "maafw-5.14.3-py3-none-win_amd64.whl", "w") as wheel:
        wheel.writestr("maa/__init__.py", "")
        wheel.writestr("maa/agent/__init__.py", "")
        wheel.writestr(
            "maa/library.py", "class Library:\n    version = lambda: 'v5.14.3'"
        )
        wheel.writestr(
            "maa/tasker.py", "class Tasker:\n    set_log_dir = lambda path: True"
        )
        wheel.writestr(
            "maa/agent/agent_server.py",
            """
import os
class AgentServer:
    def start_up(identifier):
        print(os.environ['MAAFW_BINARY_PATH'], identifier)
        return identifier != 'fail'
    def join():
        print('joined')
    def shut_down():
        print('shutdown')
""",
        )

    result = run_agent(socket_id)
    assert f"{native} {socket_id}" in result.stdout, result.stderr
    if socket_id == "fail":
        assert result.returncode != 0
        assert "AgentServer 启动失败" in result.stderr
        assert "joined" not in result.stdout
    else:
        assert result.returncode == 0, result.stderr
        assert result.stdout.endswith("joined\nshutdown\n")
