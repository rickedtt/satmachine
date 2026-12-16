; Inno Setup script for SATMACHINE (receive-only satellite SSTV station).
; Build after PyInstaller:  iscc /DAppVersion=0.3.0 packaging\windows\satmachine.iss
#ifndef AppVersion
  #define AppVersion "0.3.0"
#endif
[Setup]
AppId={{6F1C2A64-5B0E-4E7C-9C55-3A8D2E7B5A10}
AppName=SATMACHINE
AppVersion={#AppVersion}
AppPublisher=SATMACHINE contributors
AppPublisherURL=https://github.com/rickedtt/satmachine
DefaultDirName={autopf}\SATMACHINE
DefaultGroupName=SATMACHINE
PrivilegesRequired=lowest
PrivilegesRequiredOverridesAllowed=dialog
LicenseFile=..\..\LICENSE
InfoAfterFile=after-install.txt
OutputDir=..\..\dist
OutputBaseFilename=SATMACHINE-Setup-{#AppVersion}
SetupIconFile=satmachine.ico
UninstallDisplayIcon={app}\SATMACHINE.exe
ArchitecturesAllowed=x64compatible
ArchitecturesInstallIn64BitMode=x64compatible
Compression=lzma2
SolidCompression=yes
WizardStyle=modern

[Tasks]
Name: "desktopicon"; Description: "Create a desktop icon"; Flags: unchecked
Name: "autostart"; Description: "Start the station at login (background engine)"

[Files]
Source: "..\..\dist\SATMACHINE\*"; DestDir: "{app}"; Flags: recursesubdirs ignoreversion

[Icons]
Name: "{group}\SATMACHINE"; Filename: "{app}\SATMACHINE.exe"
Name: "{group}\SATMACHINE checks"; Filename: "{app}\satmachine-cli.exe"; Parameters: "doctor"
Name: "{group}\Uninstall SATMACHINE"; Filename: "{uninstallexe}"
Name: "{autodesktop}\SATMACHINE"; Filename: "{app}\SATMACHINE.exe"; Tasks: desktopicon

[Registry]
Root: HKCU; Subkey: "Software\Microsoft\Windows\CurrentVersion\Run"; ValueType: string; ValueName: "SATMACHINE"; ValueData: """{app}\SATMACHINE.exe"" engine"; Tasks: autostart; Flags: uninsdeletevalue

[Run]
Filename: "{app}\SATMACHINE.exe"; Description: "Open SATMACHINE"; Flags: nowait postinstall skipifsilent

[UninstallRun]
Filename: "{app}\satmachine-cli.exe"; Parameters: "stop"; Flags: runhidden; RunOnceId: "StopEngine"

; Station data in %LOCALAPPDATA%\SATMACHINE (settings, recordings, images) is kept on uninstall.
