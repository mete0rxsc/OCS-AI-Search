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
Name: "{userdesktop}\{#AppName}"; Filename: "{app}\{#AppExe}"; Tasks: desktopicon

[Run]
Filename: "{app}\{#AppExe}"; Description: "{cm:LaunchProgram,{#AppName}}"; Flags: nowait postinstall skipifsilent
