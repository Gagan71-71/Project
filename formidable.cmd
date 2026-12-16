@echo off
rem Windows launcher for formidable.sh. Double-click it, or run: formidable.cmd
rem It needs Git for Windows (which includes Git Bash), Python and Claude Code.
rem The review itself still needs the Squid proxy setting in .env, as on the Mac.
setlocal
cd /d "%~dp0"
set "GITBASH="
if exist "%ProgramFiles%\Git\bin\bash.exe" set "GITBASH=%ProgramFiles%\Git\bin\bash.exe"
if not defined GITBASH if exist "%LocalAppData%\Programs\Git\bin\bash.exe" set "GITBASH=%LocalAppData%\Programs\Git\bin\bash.exe"
if not defined GITBASH (
  echo STOP: Git Bash was not found. Install Git for Windows from git-scm.com, then try again.
  pause
  exit /b 3
)
"%GITBASH%" ./formidable.sh %*
set "RC=%ERRORLEVEL%"
echo.
pause
exit /b %RC%
