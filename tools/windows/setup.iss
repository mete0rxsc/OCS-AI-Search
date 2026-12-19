#define AppName "OCS AI Search"
#define AppExe "OCS-AI-Search.exe"
#define Version GetStringFileInfo(Payload + "\" + AppExe, "ProductVersion")

[Setup]
AppId=OCS-AI-Search
AppName={#AppName}
AppVersion={#Version}
AppPublisher={#AppName}
VersionInfoVersion={#Version}.0
VersionInfoDescription={#AppName} Setup
DefaultDirName={localappdata}\Programs\OCS-AI-Search
DisableProgramGroupPage=yes
DisableDirPage=no
PrivilegesRequired=lowest
ArchitecturesAllowed=x64compatible
ArchitecturesInstallIn64BitMode=x64compatible
MinVersion=10.0.17763
WizardStyle=modern
SetupIconFile=..\..\build\windows\app.ico
UninstallDisplayIcon={app}\{#AppExe}
OutputDir=..\..\dist
OutputBaseFilename=OCS-AI-Search-{#Version}-windows-x64-Setup
Compression=lzma2/normal
SolidCompression=yes
CloseApplications=yes
RestartApplications=no

[Languages]
Name: "zhcn"; MessagesFile: "..\..\build\tooling\zh-inno.isl"

[Tasks]
Name: "desktopicon"; Description: "{cm:CreateDesktopIcon}"; GroupDescription: "{cm:AdditionalIcons}"

[Files]
Source: "{#Payload}\*"; DestDir: "{app}"; Flags: ignoreversion recursesubdirs

[Icons]
Name: "{userprograms}\{#AppName}"; Filename: "{app}\{#AppExe}"
Name: "{userdesktop}\{#AppName}"; Filename: "{app}\{#AppExe}"; Tasks: desktopicon; Check: CreateDesktopShortcut

[Run]
Filename: "{app}\{#AppExe}"; Description: "{cm:LaunchProgram,{#AppName}}"; Flags: nowait postinstall skipifsilent
Filename: "{app}\{#AppExe}"; Parameters: "--updated-to={#Version}"; Flags: nowait; Check: IsUpdate

[Code]
var
  ExistingInstall: Boolean;

function OpenProcess(Access: LongWord; Inherit: Boolean; PID: LongWord): LongWord;
  external 'OpenProcess@kernel32.dll stdcall';
function WaitForSingleObject(Handle: LongWord; Timeout: LongWord): LongWord;
  external 'WaitForSingleObject@kernel32.dll stdcall';
function CloseHandle(Handle: LongWord): Boolean;
  external 'CloseHandle@kernel32.dll stdcall';

function IsUpdate: Boolean;
begin
  Result := WizardSilent and (ExpandConstant('{param:OCSUPDATE|0}') = '1');
end;

function CreateDesktopShortcut: Boolean;
begin
  Result := not IsUpdate and not ExistingInstall and not FileExists(ExpandConstant('{userdesktop}\{#AppName}.lnk'));
end;

function PrepareToInstall(var NeedsRestart: Boolean): String;
var
  PID, Handle: LongWord;
begin
  Result := '';
  ExistingInstall := FileExists(ExpandConstant('{app}\{#AppExe}'));
  if not IsUpdate then Exit;
  PID := StrToIntDef(ExpandConstant('{param:OCSPID|0}'), 0);
  if PID = 0 then Exit;
  Handle := OpenProcess($00100000, False, PID);
  if Handle <> 0 then begin
    if WaitForSingleObject(Handle, 30000) <> 0 then
      Result := 'Close OCS AI Search and retry the update.';
    CloseHandle(Handle);
  end;
end;
