#define AppVersion "1.0.0"
[Setup]
AppId={{AFFFC51F-87F4-4A9A-9899-A0C51BF35A18}
AppName=Notch
AppVersion={#AppVersion}
DefaultDirName={localappdata}\Programs\Notch
DefaultGroupName=Notch
PrivilegesRequired=lowest
CloseApplications=no
RestartApplications=no
OutputDir=..\dist
OutputBaseFilename=Notch-Setup
ArchitecturesAllowed=x64compatible
ArchitecturesInstallIn64BitMode=x64compatible
Compression=lzma2
SolidCompression=yes
UninstallDisplayIcon={app}\Notch.exe
[Files]
Source: "..\dist\Notch\*"; DestDir: "{app}"; Flags: ignoreversion recursesubdirs createallsubdirs
[Icons]
Name: "{group}\Notch"; Filename: "{app}\Notch.exe"
Name: "{group}\Uninstall Notch"; Filename: "{uninstallexe}"
[Run]
Filename: "{app}\Notch.exe"; Description: "Open Notch"; Flags: nowait postinstall skipifsilent

[Code]
procedure CurUninstallStepChanged(CurUninstallStep: TUninstallStep);
var
  StartupCommand: String;
  InstalledProgram: String;
begin
  if CurUninstallStep = usUninstall then
  begin
    InstalledProgram := Lowercase(ExpandConstant('{app}\Notch.exe'));
    if RegQueryStringValue(HKCU, 'Software\Microsoft\Windows\CurrentVersion\Run', 'Notch', StartupCommand) then
      if Pos(InstalledProgram, Lowercase(StartupCommand)) > 0 then
        RegDeleteValue(HKCU, 'Software\Microsoft\Windows\CurrentVersion\Run', 'Notch');
  end;
end;

