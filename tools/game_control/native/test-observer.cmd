@echo off
setlocal
if "%~1"=="" (
  echo Usage: test-observer.cmd new-test-output-directory
  exit /b 2
)
set "TEST=%~f1"
if exist "%TEST%" (
  echo Choose a new test output directory.
  exit /b 2
)
where clang-cl.exe >nul
if errorlevel 1 exit /b 1
where python.exe >nul
if errorlevel 1 exit /b 1
mkdir "%TEST%"
if errorlevel 1 exit /b 1
set "TEMP=%TEST%"
set "TMP=%TEST%"
set "PORT_SPLIT_OBSERVER="
clang-cl /nologo /std:c++20 /EHsc /W4 /WX /c /Fo"%TEST%\observer-prod.obj" "%~dp0port_split_observer.cpp"
if errorlevel 1 exit /b 1
clang-cl /nologo /std:c++20 /EHsc /W4 /WX /Fo"%TEST%\observer-test.obj" /Fe"%TEST%\observer-test.exe" "%~dp0test_observer.cpp"
if errorlevel 1 exit /b 1
"%TEST%\observer-test.exe" "%TEST%\synthetic.jsonl"
if errorlevel 1 exit /b 1
python -B "%~dp0verify_test_output.py" "%TEST%\synthetic.jsonl"
exit /b %errorlevel%
