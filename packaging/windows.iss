; Установщик для Windows (Inno Setup). Собирает сервер GitHub: .github/workflows/desktop.yml
;   iscc /DVersion=0.12.140 packaging\windows.iss
; Ставит для одного пользователя, поэтому права администратора не нужны.
#ifndef Version
  #define Version "0"
#endif

[Setup]
AppId={{6F1B7C52-0E0B-4B0D-9C55-3B8E7A3B1D21}
AppName=Music Player
AppVersion={#Version}
AppPublisher=daulet123z
AppPublisherURL=https://github.com/daulet123z/music-player
DefaultDirName={localappdata}\Programs\MusicPlayer
DefaultGroupName=Music Player
DisableProgramGroupPage=yes
PrivilegesRequired=lowest
ArchitecturesAllowed=x64compatible
ArchitecturesInstallIn64BitMode=x64compatible
MinVersion=10.0
SetupIconFile=..\assets\icon.ico
UninstallDisplayIcon={app}\MusicPlayer.exe
OutputDir=..\dist\release
OutputBaseFilename=MusicPlayer-Setup-{#Version}
Compression=lzma2
SolidCompression=yes
WizardStyle=modern
; Плеер закрываем сами (--quit): так он сохраняет очередь и место в песне.
CloseApplications=no

[Languages]
Name: "ru"; MessagesFile: "compiler:Languages\Russian.isl"

[Tasks]
Name: "desktopicon"; Description: "{cm:CreateDesktopIcon}"

[InstallDelete]
; Файлы прежней версии: библиотеки меняют имена, и старые копились бы.
Type: filesandordirs; Name: "{app}\_internal"

[Files]
Source: "..\dist\MusicPlayer\*"; DestDir: "{app}"; Flags: recursesubdirs ignoreversion

[Icons]
Name: "{group}\Music Player"; Filename: "{app}\MusicPlayer.exe"
Name: "{autodesktop}\Music Player"; Filename: "{app}\MusicPlayer.exe"; Tasks: desktopicon

[Run]
Filename: "{app}\MusicPlayer.exe"; Description: "{cm:LaunchProgram,Music Player}"; Flags: nowait postinstall skipifsilent

[UninstallRun]
Filename: "{app}\MusicPlayer.exe"; Parameters: "--quit"; Flags: skipifdoesntexist; RunOnceId: "Quit"

[Code]
function PrepareToInstall(var NeedsRestart: Boolean): String;
var
  Code: Integer;
begin
  if FileExists(ExpandConstant('{app}\MusicPlayer.exe')) then
    Exec(ExpandConstant('{app}\MusicPlayer.exe'), '--quit', '', SW_HIDE, ewWaitUntilTerminated, Code);
  if Code = 0 then
    Sleep(3000);
  Result := '';
end;
