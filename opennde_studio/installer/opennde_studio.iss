; Inno Setup Script for OpenNDE Studio by VISCO (Windows 10/11 64-bit)
; Requires running PyInstaller first so dist\OpenNDE_Studio\ exists.

#define MyAppName "OpenNDE Studio"
#ifndef MyAppVersion
  #define MyAppVersion "1.10.0"
#endif
#define MyAppPublisher "Vietnam Inspection Solutions Co., Ltd. (VISCO)"
#define MyAppURL "https://visco.com.vn"
#define MyAppSupportURL "https://visco.com.vn/contact/"
#define MyAppUpdatesURL "https://github.com/khanhntq/NDE_Open_File_Format_VISCO/releases"
#define MyAppExeName "OpenNDE_Studio.exe"

[Setup]
AppId={{8E92D6F4-4B73-4F2A-A39C-94E5C0F44001}
AppName={#MyAppName}
AppVersion={#MyAppVersion}
AppVerName={#MyAppName} {#MyAppVersion}
AppPublisher={#MyAppPublisher}
AppPublisherURL={#MyAppURL}
AppSupportURL={#MyAppSupportURL}
AppUpdatesURL={#MyAppUpdatesURL}
VersionInfoVersion={#MyAppVersion}.0
VersionInfoCompany={#MyAppPublisher}
VersionInfoProductName={#MyAppName}
VersionInfoProductVersion={#MyAppVersion}.0
VersionInfoDescription={#MyAppName} Setup
VersionInfoCopyright=Copyright (c) 2025 Evident; Copyright (c) 2026 VISCO (MIT License)
DefaultDirName={autopf}\VISCO\{#MyAppName}
DefaultGroupName={#MyAppName}
LicenseFile=..\LICENSE
InfoAfterFile=..\NOTICE
AllowNoIcons=yes
PrivilegesRequired=lowest
PrivilegesRequiredOverridesAllowed=dialog
ArchitecturesAllowed=x64compatible
ArchitecturesInstallIn64BitMode=x64compatible
OutputDir=..\dist_installer
OutputBaseFilename=OpenNDE_Studio_Setup_v{#MyAppVersion}_x64
Compression=lzma2/ultra64
SolidCompression=yes
WizardStyle=modern
ChangesAssociations=yes
#ifdef SIGNTOOL
SignTool=signtool
SignedUninstaller=yes
SignToolRetryCount=3
SignToolRetryDelay=2000
#endif

[Languages]
Name: "english"; MessagesFile: "compiler:Default.isl"

[Tasks]
Name: "desktopicon"; Description: "{cm:CreateDesktopIcon}"; GroupDescription: "{cm:AdditionalIcons}"
Name: "associate_nde"; Description: "Associate .nde files with OpenNDE Studio"; GroupDescription: "File Associations"

[Files]
Source: "..\dist\OpenNDE_Studio\*"; DestDir: "{app}"; Flags: ignoreversion recursesubdirs createallsubdirs
Source: "..\LICENSE"; DestDir: "{app}"; Flags: ignoreversion
Source: "..\NOTICE"; DestDir: "{app}"; Flags: ignoreversion
Source: "..\THIRD_PARTY_LICENSES.md"; DestDir: "{app}"; Flags: ignoreversion

[Icons]
Name: "{group}\{#MyAppName}"; Filename: "{app}\{#MyAppExeName}"
Name: "{group}\VISCO Website (visco.com.vn)"; Filename: "{#MyAppURL}"
Name: "{autodesktop}\{#MyAppName}"; Filename: "{app}\{#MyAppExeName}"; Tasks: desktopicon

[Registry]
Root: HKA; Subkey: "Software\Classes\.nde\OpenWithProgids"; ValueType: string; ValueName: "OpenNDEStudio.NdeFile"; ValueData: ""; Flags: uninsdeletevalue; Tasks: associate_nde
Root: HKA; Subkey: "Software\Classes\OpenNDEStudio.NdeFile"; ValueType: string; ValueName: ""; ValueData: "NDE Open File Format Inspection Data (.nde)"; Flags: uninsdeletekey; Tasks: associate_nde
Root: HKA; Subkey: "Software\Classes\OpenNDEStudio.NdeFile\DefaultIcon"; ValueType: string; ValueName: ""; ValueData: "{app}\{#MyAppExeName},0"; Tasks: associate_nde
Root: HKA; Subkey: "Software\Classes\OpenNDEStudio.NdeFile\shell\open\command"; ValueType: string; ValueName: ""; ValueData: """{app}\{#MyAppExeName}"" ""%1"""; Tasks: associate_nde

[Run]
Filename: "{app}\{#MyAppExeName}"; Description: "{cm:LaunchProgram,{#StringChange(MyAppName, '&', '&&')}}"; Flags: nowait postinstall skipifsilent
