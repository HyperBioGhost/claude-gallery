@echo off
:: Opens the gallery in the browser, starting it first if it is not running.
:: The server finds its own address (7477, or the next free port if another
:: program holds it), so this shortcut never needs to know the port.
"%LOCALAPPDATA%\ClaudeGallery\claude-gallery-server.exe" open
if %errorlevel%==0 exit

echo.
echo The gallery did not start.
echo Details are in "%USERPROFILE%\Documents\ClaudeGallery\gallery.log"
echo.
pause
