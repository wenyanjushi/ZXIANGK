@echo off
chcp 65001 >nul
REM ============================================================
REM  光影框 LightFrame 一键打包脚本（Windows）
REM  产出：dist\LightFrame.exe（单文件，约 60-80MB）
REM  依赖：pip install -r requirements.txt pyinstaller
REM ============================================================
cd /d %~dp0

where python >nul 2>nul
if errorlevel 1 (
    echo [错误] 找不到 python，请先安装 Python 3.10+ 并加入 PATH
    pause
    exit /b 1
)

echo [1/2] 检查依赖...
python -c "import PyQt6, qfluentwidgets, PIL, piexif" 2>nul
if errorlevel 1 (
    echo 正在安装依赖...
    python -m pip install -r requirements.txt pyinstaller
    if errorlevel 1 (
        echo [错误] 依赖安装失败
        pause
        exit /b 1
    )
)

echo [2/2] 开始打包（需要几分钟）...
python -m PyInstaller --noconfirm --clean --windowed --onefile ^
    --name LightFrame ^
    --icon "assets\icon.ico" ^
    --add-data "assets;assets" ^
    --collect-submodules qfluentwidgets ^
    --collect-data qfluentwidgets ^
    --collect-all pillow_heif ^
    main.py

if errorlevel 1 (
    echo.
    echo [错误] 打包失败，请把上面的错误信息发给我
    pause
    exit /b 1
)

echo.
echo ============================================================
echo  打包完成：dist\LightFrame.exe
echo  直接双击就能用，可以把整个 exe 放桌面或任何文件夹
echo ============================================================
pause
