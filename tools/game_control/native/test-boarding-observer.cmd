@echo off
setlocal
if "%~2"=="" (
    echo Usage: test-boarding-observer.cmd path-to-staged-lifted fresh-output-directory
    exit /b 2
)
set "STAGED=%~f1"
set "FIXTURE=%~f2"
if not exist "%STAGED%\boarding_observer.inc" exit /b 2
if exist "%FIXTURE%" exit /b 2
mkdir "%FIXTURE%"
if errorlevel 1 exit /b 1
set "TEMP=%FIXTURE%"
set "TMP=%FIXTURE%"
clang-cl /nologo /std:c++20 /EHsc /W4 /WX /I"%STAGED%" "%~dp0test_boarding_observer.cpp" /Fo"%FIXTURE%\test.obj" /Fe"%FIXTURE%\test.exe"
if errorlevel 1 exit /b 1
"%FIXTURE%\test.exe" "%FIXTURE%\fixture.jsonl" >"%FIXTURE%\stdout.txt"
if errorlevel 1 exit /b 1
python -B "%~dp0verify_boarding_output.py" "%FIXTURE%\fixture.jsonl" "%FIXTURE%\stdout.txt"
exit /b %errorlevel%
