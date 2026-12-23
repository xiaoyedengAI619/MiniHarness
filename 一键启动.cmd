@echo off
chcp 65001 >nul
setlocal EnableExtensions DisableDelayedExpansion
title MiniHarness 一键启动

pushd "%~dp0" >nul 2>&1
if errorlevel 1 goto :err_cd

set "PYTHONUTF8=1"
set "PYTHONIOENCODING=utf-8"
set "VENV_DIR=%CD%\.venv"
set "VENV_PY=%VENV_DIR%\Scripts\python.exe"
set "REQ=%CD%\requirements.txt"
set "STAMP=%VENV_DIR%\.requirements.installed"

if exist "%VENV_PY%" goto :check_venv
py -3 -c "import sys; raise SystemExit(0 if sys.version_info >= (3, 11) else 1)" >nul 2>&1
if errorlevel 1 goto :try_python
set "VENV_BOOT=py -3"
goto :create_venv

:try_python
python -c "import sys; raise SystemExit(0 if sys.version_info >= (3, 11) else 1)" >nul 2>&1
if errorlevel 1 goto :err_no_python
set "VENV_BOOT=python"
goto :create_venv

:create_venv
echo 正在创建独立运行环境 .venv，请稍候...
%VENV_BOOT% -m venv "%VENV_DIR%"
if errorlevel 1 goto :err_venv
if not exist "%VENV_PY%" goto :err_venv
goto :check_deps

:check_venv
"%VENV_PY%" -c "import sys; raise SystemExit(0 if sys.version_info >= (3, 11) else 1)" >nul 2>&1
if errorlevel 1 goto :err_venv_python

:check_deps
if not exist "%REQ%" goto :err_missing
if not exist "%STAMP%" goto :install
fc /b "%REQ%" "%STAMP%" >nul 2>&1
if errorlevel 1 goto :install
"%VENV_PY%" -c "import flask, httpx, pydantic, openai, dotenv, tzdata" >nul 2>&1
if errorlevel 1 goto :install
goto :run

:install
echo 正在安装或更新运行依赖，可能需要联网，请稍候...
set "PIP_DISABLE_PIP_VERSION_CHECK=1"
"%VENV_PY%" -m pip install -r "%REQ%"
if errorlevel 1 goto :err_install
copy /y "%REQ%" "%STAMP%" >nul 2>&1
if errorlevel 1 echo [提示] 依赖已安装，但无法保存版本标记。下次启动可能会再次检查依赖。
goto :run

:run
echo 正在启动 MiniHarness...
"%VENV_PY%" -X utf8 main.py
set "EXIT_CODE=%ERRORLEVEL%"
if "%EXIT_CODE%"=="0" goto :success
echo.
echo [错误] MiniHarness 未能正常退出（退出码 %EXIT_CODE%）。请查看上方错误信息。
echo.
pause
popd
exit /b %EXIT_CODE%

:success
popd
exit /b 0

:err_cd
echo [错误] 无法进入脚本所在目录。请确认脚本位于可访问的本地文件夹中。
goto :fail

:err_no_python
echo [错误] 未找到 Python 3.11 或更高版本。请先安装 Python 3.11+，安装时勾选“Add python.exe to PATH”，然后重新双击本脚本。
goto :fail

:err_venv_python
echo [错误] 现有 .venv 中的 Python 不可用或版本低于 3.11。请删除或重命名本目录下的 .venv 后重试。
goto :fail

:err_venv
echo [错误] 创建独立运行环境 .venv 失败。请确认本目录可写、磁盘空间充足，并确认 Python 安装包含 venv 组件。
goto :fail

:err_missing
echo [错误] 找不到 requirements.txt，请先解压完整的 MiniHarness 文件夹。
goto :fail

:err_install
echo [错误] 依赖安装失败。请检查网络连接后重试；如仍失败，请查看上方 pip 输出的具体原因。
goto :fail

:fail
echo.
pause
popd
exit /b 1
