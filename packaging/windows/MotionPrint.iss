; Inno Setup 6 script - compiled by build_windows.bat  ->  dist\packages\MotionPrint-Setup.exe
#ifndef AppVer
#define AppVer "1.2.0"
#endif
[Setup]
AppId={{6D0F3B7A-3E54-4B7B-9F7A-4D6F0C7A1E11}
AppName=Motion Print
AppVersion={#AppVer}
AppPublisher=Motion Print
DefaultDirName={autopf}\Motion Print
DefaultGroupName=Motion Print
OutputBaseFilename=MotionPrint-Setup
OutputDir=..\..\dist\packages
SetupIconFile=..\..\assets\icon.ico
UninstallDisplayIcon={app}\MotionPrint.exe
Compression=lzma2
SolidCompression=yes
ArchitecturesAllowed=x64compatible
ArchitecturesInstallIn64BitMode=x64compatible
CloseApplications=yes
; same AppId => running the new Setup upgrades in place; user data in %APPDATA%\MotionPrint is never touched
[Files]
Source: "..\..\dist\MotionPrint\*"; DestDir: "{app}"; Flags: recursesubdirs ignoreversion
[Icons]
Name: "{group}\Motion Print"; Filename: "{app}\MotionPrint.exe"
Name: "{autodesktop}\Motion Print"; Filename: "{app}\MotionPrint.exe"; Tasks: desktopicon
[Tasks]
Name: "desktopicon"; Description: "Create a desktop icon"
[Run]
Filename: "{app}\MotionPrint.exe"; Description: "Start Motion Print"; Flags: nowait postinstall skipifsilent
