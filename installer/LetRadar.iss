; LET 优惠雷达 安装包（Inno Setup 7）
; 装的是 python tools/build.py --onedir 打出来的 dist\LetRadar\ 文件夹（启动不用先解压到 %TEMP%）。
; 编译：ISCC /DMyAppVersion=2.0.2 installer\LetRadar.iss  →  dist\LetRadar-2.0.2-setup.exe
; GitHub Actions（.github/workflows/release.yml）会自动编译，本机不用装 Inno Setup。
;
; - 只给当前用户装，不要管理员权限；安装位置可以自己选（比如 D 盘）。
; - 设置、记录、日志都放在安装目录的 data\ 里，不往 C 盘的 %APPDATA% 写。
; - 覆盖安装（升级）保留 data\；卸载时问要不要删掉 data\。

#ifndef MyAppVersion
  #define MyAppVersion "0.0.0"
#endif
#define MyAppName "LET 优惠雷达"
#define MyAppExe "LetRadar.exe"
#define MyAppUrl "https://github.com/chxcodepro/let-radar"

[Setup]
AppId={{34ABC8F8-0BFD-4A0B-83F9-B51FE8E9CCD8}
AppName={#MyAppName}
AppVersion={#MyAppVersion}
AppVerName={#MyAppName} {#MyAppVersion}
AppPublisher=chxcodepro
AppPublisherURL={#MyAppUrl}
AppSupportURL={#MyAppUrl}/issues
AppUpdatesURL={#MyAppUrl}/releases
VersionInfoVersion={#MyAppVersion}
DefaultDirName={autopf}\LetRadar
DisableDirPage=no
DisableProgramGroupPage=yes
PrivilegesRequired=lowest
SetupArchitecture=x64
MinVersion=10.0
OutputDir=..\dist
OutputBaseFilename=LetRadar-{#MyAppVersion}-setup
SetupIconFile=..\letradar\assets\icon.ico
UninstallDisplayIcon={app}\{#MyAppExe}
UninstallDisplayName={#MyAppName}
WizardStyle=modern
Compression=lzma2/max
SolidCompression=yes
; 程序开着时安装 / 卸载会先提示关掉（和程序里的单实例锁同名）
AppMutex=Local\LetRadar.Instance
CloseApplications=yes
RestartApplications=no
ShowLanguageDialog=no

[Languages]
Name: "chs"; MessagesFile: "compiler:Languages\ChineseSimplified.isl"

[Tasks]
Name: "desktopicon"; Description: "{cm:CreateDesktopIcon}"; GroupDescription: "{cm:AdditionalIcons}"; Flags: unchecked

[InstallDelete]
; 升级前清掉旧版的程序文件，免得新旧依赖混在一起（data\ 不动）
Type: filesandordirs; Name: "{app}\_internal"

[Files]
Source: "..\dist\LetRadar\*"; DestDir: "{app}"; Excludes: "\data,\data\*"; Flags: ignoreversion recursesubdirs createallsubdirs

[Icons]
Name: "{autoprograms}\{#MyAppName}"; Filename: "{app}\{#MyAppExe}"; AppUserModelID: "LetRadar.App"
Name: "{autodesktop}\{#MyAppName}"; Filename: "{app}\{#MyAppExe}"; Tasks: desktopicon

[Run]
Filename: "{app}\{#MyAppExe}"; Description: "{cm:LaunchProgram,{#MyAppName}}"; Flags: nowait postinstall skipifsilent

[UninstallDelete]
; 临时文件总是清掉
Type: filesandordirs; Name: "{app}\data\tmp"

[Code]
const
  RunKey = 'Software\Microsoft\Windows\CurrentVersion\Run';
  NotifyProtocolKey = 'Software\Classes\letradar';

procedure CurUninstallStepChanged(CurUninstallStep: TUninstallStep);
var
  Cmd, AppDir: String;
begin
  AppDir := ExpandConstant('{app}');
  if CurUninstallStep = usUninstall then
  begin
    { 开机自启是程序自己写的注册表项；指向这个安装目录的才删，别动便携版的 }
    if RegQueryStringValue(HKCU, RunKey, 'LetRadar', Cmd) then
      if Pos(Lowercase(AppDir + '\{#MyAppExe}'), Lowercase(Cmd)) > 0 then
        RegDeleteValue(HKCU, RunKey, 'LetRadar');
    { 只清理指向本安装目录的通知协议，保留其它位置便携版注册的入口 }
    if RegQueryStringValue(HKCU, NotifyProtocolKey + '\shell\open\command', '', Cmd) then
      if (Lowercase(Cmd) = Lowercase('"' + AppDir + '\{#MyAppExe}" --show')) or
         (Lowercase(Cmd) = Lowercase(AppDir + '\{#MyAppExe} --show')) then
        RegDeleteKeyIncludingSubkeys(HKCU, NotifyProtocolKey);
  end;
  if CurUninstallStep = usPostUninstall then
  begin
    if DirExists(AppDir + '\data') and (not UninstallSilent) then
      if MsgBox('要不要把设置和记录也一起删掉？' + #13#10#13#10 + AppDir + '\data' + #13#10#13#10 +
                '选「否」会保留，以后重新安装到同一个位置还能接着用。', mbConfirmation, MB_YESNO or MB_DEFBUTTON2) = IDYES then
        DelTree(AppDir + '\data', True, True, True);
    RemoveDir(AppDir);
  end;
end;
