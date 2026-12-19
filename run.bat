@echo off
chcp 65001 >nul
cd /d "%~dp0"
if exist "dist\SignForge3D\SignForge3D.exe" (
    echo 已找到打包版本 dist\SignForge3D\SignForge3D.exe
)
python main.py %*
