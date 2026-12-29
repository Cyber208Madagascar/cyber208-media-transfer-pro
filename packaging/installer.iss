[Setup]
AppName=CYBER 208 - Media Transfer Pro
AppVersion=1.1.0
AppPublisher=CYBER 208
DefaultDirName=C:\CYBER208\MEDIA_TRANSFER_PRO
DefaultGroupName=CYBER 208
OutputDir=..\dist
OutputBaseFilename=CYBER208_MEDIA_TRANSFER_PRO_Setup
Compression=lzma2
SolidCompression=yes
WizardStyle=modern
ArchitecturesInstallIn64BitMode=x64compatible

[Languages]
Name: "fr"; MessagesFile: "compiler:Languages\French.isl"

[Tasks]
Name: "desktopicon"; Description: "Créer une icône sur le Bureau"

[Files]
Source: "..\dist\CYBER208_MEDIA_TRANSFER_PRO.exe"; DestDir: "{app}"; Flags: ignoreversion
Source: "..\docs\*.md"; DestDir: "{app}\docs"; Flags: ignoreversion

[Icons]
Name: "{group}\CYBER 208 Media Transfer Pro"; Filename: "{app}\CYBER208_MEDIA_TRANSFER_PRO.exe"
Name: "{autodesktop}\CYBER 208 Media Transfer Pro"; Filename: "{app}\CYBER208_MEDIA_TRANSFER_PRO.exe"; Tasks: desktopicon

[Run]
Filename: "{app}\CYBER208_MEDIA_TRANSFER_PRO.exe"; Description: "Lancer l'application"; Flags: nowait postinstall skipifsilent
