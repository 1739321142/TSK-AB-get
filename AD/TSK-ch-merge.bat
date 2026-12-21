@echo off
setlocal
cd /d "%~dp0"
echo 正在运行 TSK-ch-merge.py...
where py >nul 2>&1
if %errorlevel%==0 (
    py -3 TSK-ch-merge.py
) else (
    python TSK-ch-merge.py
)
set "EXIT_CODE=%errorlevel%"
if not "%EXIT_CODE%"=="0" (
    echo 合并失败，未覆盖已有 combined_model.atlas / combined_model.skel。错误码: %EXIT_CODE%
)
endlocal & exit /b %EXIT_CODE%