; Inno Setup script for Oracle Compiler. Build with build.ps1 (needs Inno Setup 6: https://jrsoftware.org/isinfo.php).
#define AppName "Oracle Compiler"
#define AppVersion "1.0.0"

[Setup]
AppId={{6F1C2B9E-4D7A-4E1B-9C3F-0A8B7D5E2C41}
AppName={#AppName}
AppVersion={#AppVersion}
DefaultDirName={localappdata}\Programs\{#AppName}
DefaultGroupName={#AppName}
DisableProgramGroupPage=yes
PrivilegesRequired=lowest
OutputDir=..\dist
OutputBaseFilename=OracleCompiler-Setup
SetupIconFile=..\icon.ico
UninstallDisplayIcon={app}\oracle-compiler.exe
Compression=lzma2
SolidCompression=yes

[Tasks]
Name: "desktopicon"; Description: "Create a desktop shortcut"; GroupDescription: "Shortcuts:"

[Files]
Source: "..\dist\oracle-compiler\*"; DestDir: "{app}"; Flags: recursesubdirs ignoreversion

[Icons]
Name: "{group}\{#AppName}"; Filename: "{app}\oracle-compiler.exe"
Name: "{group}\Uninstall {#AppName}"; Filename: "{uninstallexe}"
Name: "{userdesktop}\{#AppName}"; Filename: "{app}\oracle-compiler.exe"; Tasks: desktopicon

[Run]
Filename: "{app}\oracle-compiler.exe"; Description: "Open {#AppName}"; Flags: nowait postinstall skipifsilent

; Settings and logs in %APPDATA%\Oracle Compiler are kept on uninstall.
