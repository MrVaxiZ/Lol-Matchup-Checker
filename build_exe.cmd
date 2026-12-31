@echo off
rem Builds "dist\Peel.exe" (one file you can give to anyone).
cd /d "%~dp0"
echo Installing build tools...
python -m pip install --upgrade pyinstaller || goto :error
python -m pip install -e . || goto :error
echo Building the exe (takes a few minutes)...
python -m PyInstaller --noconfirm --clean --distpath dist --workpath build packaging\Peel.spec || goto :error
echo Checking the exe...
if exist "dist\selftest.txt" del /q "dist\selftest.txt"
start /wait "" "dist\Peel.exe" --selftest
type "dist\selftest.txt"
findstr /C:"ALL OK" "dist\selftest.txt" >nul || goto :selftest_failed
echo.
echo Done: dist\Peel.exe
pause
exit /b 0
:selftest_failed
echo.
echo THE EXE IS BROKEN: some checks above say FAIL. Do not share it. Send the FAIL lines to get it fixed.
pause
exit /b 1
:error
echo Build failed, see the messages above.
pause
exit /b 1
