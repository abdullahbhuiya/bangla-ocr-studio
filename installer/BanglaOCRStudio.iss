; Setup program for Bangla OCR Studio. Built by scripts/build.py:
;
;   ISCC /DAppVersion=1.0.0 /DProgramFolder=<folder> /O<output folder> BanglaOCRStudio.iss
;
; Installs for the current user, so no administrator rights are needed.

#ifndef AppVersion
  #error AppVersion is missing. Run "python scripts/build.py installer".
#endif
#ifndef ProgramFolder
  #error ProgramFolder is missing. Run "python scripts/build.py installer".
#endif
#define AppName "Bangla OCR Studio"
#define AppExe "BanglaOCRStudio.exe"
#define DataFolder "BanglaOCRStudio"

[Setup]
AppId={{6B0B5E53-6B2A-4E0C-9E8D-0C2B6A7D51F4}
AppName={#AppName}
AppVersion={#AppVersion}
AppVerName={#AppName} {#AppVersion}
AppPublisher=Bangla OCR Studio project
AppCopyright=Copyright (C) 2026 Bangla OCR Studio project
VersionInfoVersion={#AppVersion}
VersionInfoDescription={#AppName} setup
OutputBaseFilename=BanglaOCRStudio_Setup_x64
SetupIconFile=..\app\resources\icons\app.ico
UninstallDisplayIcon={app}\{#AppExe}
UninstallDisplayName={#AppName}
WizardStyle=modern
WizardImageFile=images\panel-100.png,images\panel-150.png,images\panel-200.png,images\panel-250.png
WizardSmallImageFile=images\small-100.png,images\small-150.png,images\small-200.png,images\small-250.png
; Windows 10 version 1809 or later, 64-bit
MinVersion=10.0.17763
ArchitecturesAllowed=x64compatible
ArchitecturesInstallIn64BitMode=x64compatible
PrivilegesRequired=lowest
DefaultDirName={userpf}\BanglaOCRStudio
DisableProgramGroupPage=yes
AppMutex=BanglaOCRStudio.Running
SetupMutex=BanglaOCRStudio.Setup
CloseApplications=yes
CloseApplicationsFilter=*.exe,*.dll,*.pyd
RestartApplications=no
Compression=lzma2/ultra64
SolidCompression=yes
LZMAUseSeparateProcess=yes
ShowLanguageDialog=yes

[Languages]
Name: "bn"; MessagesFile: "compiler:Default.isl,Bengali.isl"
Name: "en"; MessagesFile: "compiler:Default.isl"

[CustomMessages]
en.Manual=User manual
bn.Manual=ব্যবহার নির্দেশিকা
en.RemoveData=Delete your settings, history and log files too?%n%nYour documents and OCR results stay where they are.
bn.RemoveData=আপনার সেটিংস, আগের কাজের তালিকা ও লগ ফাইলও মুছে ফেলবেন?%n%nআপনার নথি ও OCR-এর ফলাফল যেখানে আছে সেখানেই থাকবে।

[Tasks]
Name: "desktopicon"; Description: "{cm:CreateDesktopIcon}"; GroupDescription: "{cm:AdditionalIcons}"

[InstallDelete]
; An older version must not leave files behind that the new one no longer has.
Type: filesandordirs; Name: "{app}\_internal"
Type: filesandordirs; Name: "{app}\components"
Type: filesandordirs; Name: "{app}\updater"
Type: filesandordirs; Name: "{app}\LICENSES"
Type: filesandordirs; Name: "{app}\docs"
; What an earlier update could restore belongs to the version that is being replaced.
Type: filesandordirs; Name: "{app}\.backup"
Type: filesandordirs; Name: "{app}\.incoming"
Type: filesandordirs; Name: "{localappdata}\{#DataFolder}\updates"

[Files]
Source: "{#ProgramFolder}\*"; DestDir: "{app}"; Flags: ignoreversion recursesubdirs createallsubdirs

[Icons]
Name: "{autoprograms}\{#AppName}"; Filename: "{app}\{#AppExe}"; AppUserModelID: "BanglaOCRStudio"
Name: "{autodesktop}\{#AppName}"; Filename: "{app}\{#AppExe}"; AppUserModelID: "BanglaOCRStudio"; Tasks: desktopicon

[Run]
Filename: "{app}\{#AppExe}"; Description: "{cm:LaunchProgram,{#StringChange(AppName, '&', '&&')}}"; Flags: nowait postinstall skipifsilent

[UninstallDelete]
; Parts that the program's own updates may have changed since the installation.
Type: filesandordirs; Name: "{app}\_internal"
Type: filesandordirs; Name: "{app}\components"
Type: filesandordirs; Name: "{app}\updater"
Type: filesandordirs; Name: "{app}\LICENSES"
Type: filesandordirs; Name: "{app}\docs"
Type: filesandordirs; Name: "{app}\.backup"
Type: filesandordirs; Name: "{app}\.incoming"
Type: files; Name: "{app}\BanglaOCR*.exe"
Type: files; Name: "{app}\*.txt"
Type: files; Name: "{app}\*.json"
Type: dirifempty; Name: "{app}"
Type: filesandordirs; Name: "{localappdata}\{#DataFolder}\work"
Type: filesandordirs; Name: "{localappdata}\{#DataFolder}\updates"
Type: filesandordirs; Name: "{commonappdata}\{#DataFolder}"

[Code]
procedure CurStepChanged(CurStep: TSetupStep);
begin
  // The program starts in the language that was used here.
  if CurStep = ssPostInstall then
    SaveStringToFile(ExpandConstant('{app}\install.json'), '{"language": "' + ActiveLanguage + '"}', False);
end;

procedure CurUninstallStepChanged(CurUninstallStep: TUninstallStep);
var
  Settings, Data: String;
begin
  if CurUninstallStep <> usPostUninstall then
    exit;
  Settings := ExpandConstant('{userappdata}\{#DataFolder}');
  Data := ExpandConstant('{localappdata}\{#DataFolder}');
  if (DirExists(Settings) or DirExists(Data)) and not UninstallSilent then
    if MsgBox(CustomMessage('RemoveData'), mbConfirmation, MB_YESNO or MB_DEFBUTTON2) = IDYES then
    begin
      DelTree(Settings, True, True, True);
      DelTree(Data, True, True, True);
    end;
end;
