@echo off
chcp 65001 >nul
cd /d "%~dp0"
echo 正在使用 PyInstaller 打包 SignForge3D.exe ...
python -m PyInstaller --noconfirm --clean --windowed --name SignForge3D ^
  --collect-all manifold3d --collect-all pathops --collect-all mapbox_earcut ^
  --collect-all shapely --collect-all fontTools --collect-all PIL --collect-all ezdxf ^
  --add-data "assets;assets" --icon "assets\signforge.ico" ^
  --version-file "installer\version_info.txt" ^
  main.py
if errorlevel 1 (
    echo 打包失败
    exit /b 1
)
echo 打包完成：dist\SignForge3D\SignForge3D.exe
