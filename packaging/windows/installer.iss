; ; UniConvert Windows installer (optional, Inno Setup 6) --------------------
;
; Prerequisite: run build.ps1 on a Windows host first so that
; ``dist\windows\UniConvert\`` (onedir layout) exists. This script only wraps
; that frozen directory; it does not compile Python itself.
;
; Usage: open Inno Setup 6, load this file, compile. The setup output lands in
; ``packaging\windows\output\``.
;
; Honesty notes:
;   * The installer is unsigned on purpose. On an unsigned package, Windows
;     SmartScreen may show a first-run warning. Authenticode code signing must
;     be added before public distribution; that certificate is not provisioned
;     in this packaging setup.
;   * No installer has been built or verified in the Linux environment that
;     authored this file. Verify the compiled setup on a clean Windows machine
;     before releasing it.

#define AppName "UniConvert"
#define AppVersion "0.2.0rc1"
#define AppPublisher "UniConvert contributors"

[Setup]
; Replace this GUID with a freshly generated one for any public release.
AppId={{8F3A2C14-6B7D-4E9A-9C21-5D7E0A1B2C3D}
AppName={#AppName}
AppVersion={#AppVersion}
AppPublisher={#AppPublisher}
DefaultDirName={autopf}\{#AppName}
DefaultGroupName={#AppName}
DisableProgramGroupPage=yes
OutputDir=output
OutputBaseFilename=uniconvert-setup-{#AppVersion}
Compression=lzma
SolidCompression=yes
WizardStyle=modern
; Do not advertise a download URL that does not exist yet.
AppURL=
UninstallDisplayIcon={app}\UniConvert.exe

[Files]
; This entry wraps the default onedir bundle only. Build ``build.ps1``
; without ``-OneFile``: a onefile build produces
; ``dist\windows\UniConvert.exe`` instead of this directory, and compiling
; this script against that layout fails with a missing-source error.
Source: "..\..\dist\windows\UniConvert\*"; DestDir: "{app}"; Flags: recursesubdirs createallsubdirs
Source: "..\..\LICENSE"; DestDir: "{app}"; Flags: ignoreversion
Source: "..\..\NOTICE.md"; DestDir: "{app}"; Flags: ignoreversion

[Icons]
Name: "{group}\{#AppName}"; Filename: "{app}\UniConvert.exe"
Name: "{group}\Uninstall {#AppName}"; Filename: "{uninstallexe}"

[Run]
Filename: "{app}\UniConvert.exe"; Description: "Launch {#AppName}"; Flags: nowait postinstall skipifsilent
