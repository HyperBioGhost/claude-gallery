; Claude Gallery — Windows Installer
; Requires Inno Setup 6+ (https://jrsoftware.org/isinfo.php)

#define AppName "Claude Gallery"
; AppVersion comes from CI as /DAppVersion=<tag>. The fallback marks a
; build that did not come from the release pipeline.
#ifndef AppVersion
  #define AppVersion "0.0.0-dev"
#endif
#define AppPublisher "Claude Gallery"
#define AppURL "https://github.com/HyperBioGhost/claude-gallery"
#define AppExeName "claude-gallery-server.exe"
#define ServicePort "7477"

[Setup]
AppId={{A3F2E1D0-4B5C-6D7E-8F9A-0B1C2D3E4F5A}
AppName={#AppName}
AppVersion={#AppVersion}
AppPublisher={#AppPublisher}
AppPublisherURL={#AppURL}
DefaultDirName={localappdata}\ClaudeGallery
DefaultGroupName={#AppName}
AllowNoIcons=yes
OutputDir=dist
OutputBaseFilename=ClaudeGallery-Setup
Compression=lzma2/ultra64
SolidCompression=yes
WizardStyle=modern
PrivilegesRequired=lowest
DisableProgramGroupPage=yes
CloseApplications=no
UninstallDisplayIcon={app}\{#AppExeName}
SetupIconFile=..\..\assets\icon.ico

[Languages]
Name: "english"; MessagesFile: "compiler:Default.isl"

[CustomMessages]
FinishedHeadingLabel=Claude Gallery is successfully installed.
FinishedLabel=Claude Code is set up to send its artifacts here. Other AI tools can too; the README shows how.%nOpen the gallery any time at http://localhost:7477.

[Files]
Source: "dist\{#AppExeName}";          DestDir: "{app}";                  Flags: ignoreversion
Source: "..\..\src\gallery.html";      DestDir: "{userdocs}\ClaudeGallery"; Flags: ignoreversion
Source: "..\..\src\inject-claude.ps1"; DestDir: "{app}";                  Flags: ignoreversion
Source: "..\..\src\claude-instructions.md"; DestDir: "{app}";             Flags: ignoreversion
Source: "..\..\src\remove-claude.ps1"; DestDir: "{app}";                  Flags: ignoreversion
Source: "..\..\src\register-task.ps1"; DestDir: "{app}";                  Flags: ignoreversion
Source: "..\..\src\unregister-task.ps1"; DestDir: "{app}";                Flags: ignoreversion
Source: "..\..\src\start-gallery.bat"; DestDir: "{app}";                  Flags: ignoreversion

[Dirs]
Name: "{userdocs}\ClaudeGallery\artifacts"

[Icons]
Name: "{userdesktop}\Gallery Server Starter"; Filename: "{app}\start-gallery.bat"; IconFilename: "{app}\{#AppExeName}"; Comment: "Start Claude Gallery server and open in browser"
Name: "{userstartmenu}\Gallery Server Starter"; Filename: "{app}\start-gallery.bat"; IconFilename: "{app}\{#AppExeName}"; Comment: "Start Claude Gallery server and open in browser"

[Tasks]
Name: "startupentry"; Description: "Start Claude Gallery automatically when Windows starts"; GroupDescription: "Startup:"

[Run]
; skipifsilent: CI runs /VERYSILENT and handles these steps manually.
; Real user installs (non-silent) get all three behaviours.
Filename: "powershell.exe"; Parameters: "-ExecutionPolicy Bypass -File ""{app}\inject-claude.ps1"""; Flags: runhidden nowait skipifsilent
Filename: "powershell.exe"; Parameters: "-ExecutionPolicy Bypass -File ""{app}\register-task.ps1"""; Flags: runhidden nowait skipifsilent; Tasks: startupentry
Filename: "{app}\{#AppExeName}"; Flags: nowait runhidden skipifsilent

[UninstallRun]
Filename: "taskkill"; Parameters: "/F /IM {#AppExeName}"; Flags: runhidden
Filename: "powershell.exe"; Parameters: "-ExecutionPolicy Bypass -File ""{app}\remove-claude.ps1"""; Flags: runhidden waituntilterminated
Filename: "powershell.exe"; Parameters: "-ExecutionPolicy Bypass -File ""{app}\unregister-task.ps1"""; Flags: runhidden waituntilterminated

[Code]
function PrepareToInstall(var NeedsRestart: Boolean): String;
var
  ResultCode: Integer;
begin
  Exec('taskkill', '/F /IM claude-gallery-server.exe', '', SW_HIDE, ewWaitUntilTerminated, ResultCode);
  Result := '';
end;

// Gallery does not support OneDrive folders, by design. Say so once, before
// installing, and leave the choice to the person. Silent installs skip it.
procedure CurPageChanged(CurPageID: Integer);
begin
  if (CurPageID = wpReady) and (Pos('onedrive', Lowercase(ExpandConstant('{userdocs}'))) > 0) then
    SuppressibleMsgBox('Your Documents folder is inside OneDrive (' + ExpandConstant('{userdocs}') + ').' + #13#10#13#10 +
      'Gallery does not support OneDrive folders, and using one may cause unexpected issues.',
      mbInformation, MB_OK, IDOK);
end;
