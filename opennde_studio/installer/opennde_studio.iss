; Inno Setup Script for OpenNDE Studio (Windows 10/11 64-bit)
; Requires running PyInstaller first so dist\OpenNDE_Studio\ exists.

#define MyAppName "OpenNDE Studio"
#define MyAppVersion "1.0.0"
#define MyAppPublisher "OpenNDE"
#define MyAppExeName "OpenNDE_Studio.exe"

[Setup]
AppId={{8E92D6F4-4B73-4F2A-A39C-94E5C0F44001}
AppName={#MyAppName}
AppVersion={#MyAppVersion}
AppPublisher={#MyAppPublisher}
DefaultDirName={autopf}\{#MyAppName}
DefaultGroupName={#MyAppName}
AllowNoIcons=yes
ArchitecturesAllowed=x64compatible
ArchitecturesInstallIn64BitMode=x64compatible
OutputDir=..\dist_installer
OutputBaseFilename=OpenNDE_Studio_Setup_v{#MyAppVersion}_x64
Compression=lzma2/ultra64
SolidCompression=yes
WizardStyle=modern
ChangesAssociations=yes

[Languages]
Name: "english"; MessagesFile: "compiler:Default.isl"

[Tasks]
Name: "desktopicon"; Description: "{cm:CreateDesktopIcon}"; GroupDescription: "{cm:AdditionalIcons}"
Name: "associate_nde"; Description: "Associate .nde files with OpenNDE Studio"; GroupDescription: "File Associations"

[Files]
Source: "..\dist\OpenNDE_Studio\*"; DestDir: "{app}"; Flags: ignoreversion recursesubdirs createallsubdirs

[Icons]
Name: "{group}\{#MyAppName}"; Filename: "{app}\{#MyAppExeName}"
Name: "{autodesktop}\{#MyAppName}"; Filename: "{app}\{#MyAppExeName}"; Tasks: desktopicon

[Registry]
Root: HKA; Subkey: "Software\Classes\.nde\OpenWithProgids"; ValueType: string; ValueName: "OpenNDEStudio.NdeFile"; ValueData: ""; Flags: uninsdeletevalue; Tasks: associate_nde
Root: HKA; Subkey: "Software\Classes\OpenNDEStudio.NdeFile"; ValueType: string; ValueName: ""; ValueData: "Evident NDE Inspection Data File"; Flags: uninsdeletekey; Tasks: associate_nde
Root: HKA; Subkey: "Software\Classes\OpenNDEStudio.NdeFile\DefaultIcon"; ValueType: string; ValueName: ""; ValueData: "{app}\{#MyAppExeName},0"; Tasks: associate_nde
Root: HKA; Subkey: "Software\Classes\OpenNDEStudio.NdeFile\shell\open\command"; ValueType: string; ValueName: ""; ValueData: """{app}\{#MyAppExeName}"" ""%1"""; Tasks: associate_nde

[Run]
Filename: "{app}\{#MyAppExeName}"; Description: "{cm:LaunchProgram,{#StringChange(MyAppName, '&', '&&')}}"; Flags: nowait postinstall skipifsilent
