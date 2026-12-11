[Setup]
AppId={{6E5A5F1E-4E9E-4D98-9A6A-6B9C0A6B56E1}}
AppName=QuickTube
AppVersion=0.2.0
AppPublisher=QuickTube
AppPublisherURL=
DefaultDirName={autopf}\QuickTube
DefaultGroupName=QuickTube
DisableProgramGroupPage=yes
OutputDir=dist
OutputBaseFilename=QuickTube-Setup
Compression=lzma2/fast
SolidCompression=yes
WizardStyle=modern
PrivilegesRequired=lowest
ArchitecturesAllowed=x64compatible
ArchitecturesInstallIn64BitMode=x64compatible
SetupIconFile=assets\QuickTube.ico
LicenseFile=LICENSE

[Languages]
Name: "english"; MessagesFile: "compiler:Default.isl"
Name: "spanish"; MessagesFile: "compiler:Languages\Spanish.isl"

[Tasks]
Name: "desktopicon"; Description: "Crear icono en el escritorio"; Flags: unchecked

[Files]
Source: "dist\QuickTube\*"; DestDir: "{app}"; Flags: ignoreversion recursesubdirs createallsubdirs
Source: "ffmpeg\bin\*"; DestDir: "{app}\ffmpeg\bin"; Flags: ignoreversion recursesubdirs createallsubdirs

[Icons]
Name: "{group}\QuickTube"; Filename: "{app}\QuickTube.vbs"; WorkingDir: "{app}"; IconFilename: "{app}\assets\QuickTube.ico"
Name: "{group}\Desinstalar QuickTube"; Filename: "{uninstallexe}"; WorkingDir: "{app}"
Name: "{userdesktop}\QuickTube"; Filename: "{app}\QuickTube.vbs"; Tasks: desktopicon; WorkingDir: "{app}"; IconFilename: "{app}\assets\QuickTube.ico"

[Run]
Filename: "{app}\QuickTube.vbs"; Description: "Iniciar QuickTube"; Flags: postinstall nowait skipifsilent shellexec
