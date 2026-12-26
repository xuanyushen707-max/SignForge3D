; SignForge 3D Windows 安装包（Inno Setup 6）
#define MyAppName "SignForge 3D"
#define MyAppVersion "1.11.2"
#define MyAppPublisher "羽电工作室（YU DIAN GONG ZUO SHI）"
#define MyAppURL "https://yudian.runs-on.dev/services/software"
#define MyAppExeName "SignForge3D.exe"

[Setup]
AppId={{8E4B2D36-2F1C-4C9B-9A14-5D7C1E2A6F11}
AppName={#MyAppName}
AppVersion={#MyAppVersion}
AppVerName={#MyAppName} {#MyAppVersion}
AppPublisher={#MyAppPublisher}
AppPublisherURL={#MyAppURL}
AppSupportURL={#MyAppURL}
AppUpdatesURL={#MyAppURL}
VersionInfoVersion=1.11.2.0
VersionInfoCompany=羽电工作室
VersionInfoDescription=SignForge 3D 安装程序
VersionInfoProductName=SignForge 3D
VersionInfoProductVersion=1.11.2
DefaultDirName={autopf}\SignForge3D
DefaultGroupName=SignForge 3D
DisableProgramGroupPage=yes
PrivilegesRequired=lowest
OutputDir=..\dist
OutputBaseFilename=SignForge3D-Setup-v1.11.2
SetupIconFile=..\assets\signforge.ico
UninstallDisplayIcon={app}\{#MyAppExeName}
UninstallDisplayName={#MyAppName}
Compression=lzma2/ultra64
SolidCompression=yes
WizardStyle=modern
ArchitecturesAllowed=x64compatible
ArchitecturesInstallIn64BitMode=x64compatible
MinVersion=10.0
CloseApplications=yes
RestartApplications=no
SetupLogging=yes
; 本安装包为当前用户安装（PrivilegesRequired=lowest，不提权、只写用户目录与桌面/开始菜单），
; 关闭 Inno 6.7 的 RedirectionGuard，避免桌面/文档位于重定向目录或目录联接（OneDrive / 用户目录迁移）时无法创建快捷方式。
RedirectionGuard=no
UsePreviousAppDir=yes
DisableDirPage=no

[Languages]
Name: "chinesesimplified"; MessagesFile: "ChineseSimplified.isl"

[Tasks]
Name: "desktopicon"; Description: "创建桌面快捷方式"; GroupDescription: "附加任务："; Flags: checkedonce

[Files]
Source: "..\dist\SignForge3D\*"; DestDir: "{app}"; Flags: ignoreversion recursesubdirs createallsubdirs
Source: "..\使用说明.md"; DestDir: "{app}"; Flags: ignoreversion
Source: "..\LICENSE"; DestDir: "{app}"; Flags: ignoreversion

[Icons]
Name: "{autoprograms}\SignForge 3D"; Filename: "{app}\{#MyAppExeName}"; IconFilename: "{app}\{#MyAppExeName}"
Name: "{autodesktop}\SignForge 3D"; Filename: "{app}\{#MyAppExeName}"; IconFilename: "{app}\{#MyAppExeName}"; Tasks: desktopicon

[Run]
Filename: "{app}\{#MyAppExeName}"; Description: "立即启动 SignForge 3D"; Flags: nowait postinstall skipifsilent
