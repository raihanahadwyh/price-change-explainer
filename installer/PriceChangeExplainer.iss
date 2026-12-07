; Inno Setup script: turns dist\PriceChangeExplainer\ into one Windows installer.
; Run through installer\build.ps1, which passes the version:  ISCC.exe /DAppVersion=1.0.0 PriceChangeExplainer.iss

#ifndef AppVersion
  #define AppVersion "1.0.0"
#endif
#define AppName "Price Change Explainer"
#define AppExe "PriceChangeExplainer.exe"
#define DataFolder "PriceChangeExplainer"

[Setup]
AppId={{5FAB4261-A1E2-4DB7-9C3D-F455172387D9}
AppName={#AppName}
AppVersion={#AppVersion}
AppPublisher=Price Change Explainer (capstone project)
DefaultDirName={autopf}\PriceChangeExplainer
DefaultGroupName={#AppName}
DisableProgramGroupPage=yes
; Installs for the current user: no administrator rights needed
PrivilegesRequired=lowest
ArchitecturesAllowed=x64compatible
ArchitecturesInstallIn64BitMode=x64compatible
OutputDir=..\dist
OutputBaseFilename=PriceChangeExplainer-Setup-{#AppVersion}
Compression=lzma2
SolidCompression=yes
WizardStyle=modern
; Closes a running copy before an update. Settings and data live in %APPDATA% and are kept.
CloseApplications=yes
UninstallDisplayName={#AppName}
LicenseFile=..\LICENSE

[Tasks]
Name: "desktopicon"; Description: "Create a desktop shortcut"; GroupDescription: "Shortcuts:"

[Files]
; Everything except the sample data
Source: "..\dist\PriceChangeExplainer\*"; DestDir: "{app}"; Excludes: "_internal\sample_data\*"; Flags: recursesubdirs ignoreversion createallsubdirs
; The sample data, read only (SUBMISSION.md 3.2)
Source: "..\dist\PriceChangeExplainer\_internal\sample_data\*"; DestDir: "{app}\_internal\sample_data"; Attribs: readonly; Flags: recursesubdirs ignoreversion createallsubdirs overwritereadonly uninsremovereadonly

[Icons]
Name: "{group}\{#AppName}"; Filename: "{app}\{#AppExe}"
Name: "{group}\Uninstall {#AppName}"; Filename: "{uninstallexe}"
Name: "{autodesktop}\{#AppName}"; Filename: "{app}\{#AppExe}"; Tasks: desktopicon

[Run]
Filename: "{app}\{#AppExe}"; Description: "Start {#AppName} now"; Flags: postinstall nowait skipifsilent

[Code]
// Uninstalling asks "Also remove my data?" with No as the default (SUBMISSION.md 3.3 rule 7)
procedure CurUninstallStepChanged(CurUninstallStep: TUninstallStep);
var
  DataDir: String;
begin
  if CurUninstallStep = usPostUninstall then
  begin
    DataDir := ExpandConstant('{userappdata}\{#DataFolder}');
    if DirExists(DataDir) then
      if MsgBox('Also remove my data?' #13#10 #13#10 +
                'This deletes your saved settings (including your AI key), answers and logs in:' #13#10 +
                DataDir, mbConfirmation, MB_YESNO or MB_DEFBUTTON2) = IDYES then
        DelTree(DataDir, True, True, True);
  end;
end;
