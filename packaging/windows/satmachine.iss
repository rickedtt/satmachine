; Inno Setup script for SATMACHINE (receive-only satellite SSTV station).
; Build after PyInstaller:  iscc /DAppVersion=<version> packaging\windows\satmachine.iss  (CI takes it from pyproject.toml)
; Unattended install with a location:  SATMACHINE-Setup-x.y.z.exe /SILENT /GRID=EM10dg
#ifndef AppVersion
  #define AppVersion "0.4.0"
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
; In-program update (satmachine/updater.py) runs Setup with /SILENT /relaunch=1: reopen the window afterwards.
Filename: "{app}\SATMACHINE.exe"; Flags: nowait runasoriginaluser; Check: RelaunchRequested

[UninstallRun]
Filename: "{app}\satmachine-cli.exe"; Parameters: "stop"; Flags: runhidden; RunOnceId: "StopEngine"

; Station data in %LOCALAPPDATA%\SATMACHINE (settings, recordings, images) is kept on uninstall.

[Code]
function RelaunchRequested: Boolean;
begin
  Result := ExpandConstant('{param:relaunch|0}') = '1';
end;

{ Stop a running station engine (and its children) before files are replaced. }
function PrepareToInstall(var NeedsRestart: Boolean): String;
var
  Code: Integer;
  Cli: String;
begin
  Result := '';
  Cli := ExpandConstant('{app}\satmachine-cli.exe');
  if FileExists(Cli) then
    Exec(Cli, 'stop', '', SW_HIDE, ewWaitUntilTerminated, Code);
end;

{ Optional page: the Maidenhead grid square sets the station location (satmachine-cli location GRID).
  Blank skips it; the program then asks on first start. Silent installs use /GRID=... instead. }
var
  GridPage: TInputQueryWizardPage;

function GridParam: String;
begin
  Result := Trim(ExpandConstant('{param:GRID|}'));
end;

function IsGridSquare(G: String): Boolean;
var
  I, N: Integer;
  C: Char;
begin
  G := Uppercase(G);
  N := Length(G);
  Result := (N = 4) or (N = 6) or (N = 8);
  for I := 1 to N do
  begin
    if not Result then Exit;
    C := G[I];
    case I of
      1, 2: Result := (C >= 'A') and (C <= 'R');
      3, 4, 7, 8: Result := (C >= '0') and (C <= '9');
      5, 6: Result := (C >= 'A') and (C <= 'X');
    end;
  end;
end;

procedure InitializeWizard;
begin
  GridPage := CreateInputQueryPage(wpSelectTasks, 'Station location',
    'Where is your antenna?',
    'Enter your Maidenhead grid square (4, 6 or 8 characters, for example EM10 or EM10dg). ' +
    'SATMACHINE uses the centre of that square to predict passes and track satellites. ' +
    'Leave it blank to skip; the program will ask when it first starts, and you can change it later in Settings.');
  GridPage.Add('Grid square:', False);
  GridPage.Values[0] := GridParam;
end;

function NextButtonClick(CurPageID: Integer): Boolean;
begin
  Result := True;
  if (CurPageID = GridPage.ID) then
  begin
    GridPage.Values[0] := Trim(GridPage.Values[0]);
    if (GridPage.Values[0] <> '') and not IsGridSquare(GridPage.Values[0]) then
    begin
      MsgBox('That is not a grid square. Use 4, 6 or 8 characters such as EM10, EM10dg or EM10dg42, or leave it blank.', mbError, MB_OK);
      Result := False;
    end;
  end;
end;

procedure CurStepChanged(CurStep: TSetupStep);
var
  Grid: String;
  Code: Integer;
begin
  if CurStep <> ssPostInstall then Exit;
  if WizardSilent then Grid := GridParam else Grid := Trim(GridPage.Values[0]);
  if Grid = '' then Exit;
  if not IsGridSquare(Grid) then
  begin
    Log('Ignoring invalid /GRID value: ' + Grid);
    Exit;
  end;
  { Station data lives in the installing user's profile, so run as that user even from an elevated install. }
  if not ExecAsOriginalUser(ExpandConstant('{app}\satmachine-cli.exe'), 'location ' + Grid, '',
      SW_HIDE, ewWaitUntilTerminated, Code) or (Code <> 0) then
    Log('Could not set the station location (exit code ' + IntToStr(Code) + ')');
end;
