; ClearYap v1.0.1 - Windows Setup Wizard (MSI Afterburner-style Installer)
; Supports selecting NVIDIA GPU (CUDA 12.1) or Universal CPU during installation.

#define MyAppName "ClearYap"
#define MyAppVersion "1.0.1"
#define MyAppPublisher "ForzaComandaDev"
#define MyAppURL "https://github.com/ForzaComandaDev/ClearYap"
#define MyAppExeName "ClearYap.exe"

[Setup]
AppId={{7D92C6F4-4B18-4A52-9E14-92C3A8B0F101}
AppName={#MyAppName}
AppVersion={#MyAppVersion}
AppVerName={#MyAppName} v{#MyAppVersion} (Windows XP Edition)
AppPublisher={#MyAppPublisher}
AppPublisherURL={#MyAppURL}
AppSupportURL={#MyAppURL}
AppUpdatesURL={#MyAppURL}/releases
DefaultDirName={localappdata}\Programs\{#MyAppName}
DefaultGroupName={#MyAppName}
AllowNoIcons=yes
LicenseFile=..\LICENSE
PrivilegesRequired=lowest
PrivilegesRequiredOverridesAllowed=dialog
OutputDir=..\dist_installer
OutputBaseFilename=ClearYap-Setup-v{#MyAppVersion}
SetupIconFile=..\assets\clearyap.ico
UninstallDisplayIcon={app}\{#MyAppExeName}
Compression=lzma2/ultra64
SolidCompression=yes
WizardStyle=modern
DisableProgramGroupPage=yes
ArchitecturesAllowed=x64compatible
ArchitecturesInstallIn64BitMode=x64compatible

[Languages]
Name: "english"; MessagesFile: "compiler:Default.isl"
Name: "spanish"; MessagesFile: "compiler:Languages\Spanish.isl"

[Types]
Name: "cuda"; Description: "NVIDIA GPU (CUDA 12.1 — Ultra-Fast, Zero Lag, Recommended for RTX/GTX)"
Name: "cpu"; Description: "Universal CPU (Lightweight ~240 MB, works on any 64-bit Windows PC)"

[Components]
Name: "engine"; Description: "ClearYap AI Audio Processing Engine"; Types: cuda cpu; Flags: fixed
Name: "engine\cuda"; Description: "NVIDIA GPU — CUDA 12.1 (~2.5 GB download, <5% CPU usage)"; Types: cuda; Flags: exclusive
Name: "engine\cpu"; Description: "Universal CPU — Lightweight (~240 MB download, max 50% CPU cap)"; Types: cpu; Flags: exclusive

[Tasks]
Name: "desktopicon"; Description: "{cm:CreateDesktopIcon}"; GroupDescription: "{cm:AdditionalIcons}"

[Files]
Source: "..\app.py"; DestDir: "{app}"; Flags: ignoreversion
Source: "..\audio_processor.py"; DestDir: "{app}"; Flags: ignoreversion
Source: "..\requirements.txt"; DestDir: "{app}"; Flags: ignoreversion
Source: "..\requirements-cpu.txt"; DestDir: "{app}"; Flags: ignoreversion
Source: "..\LICENSE"; DestDir: "{app}"; Flags: ignoreversion
Source: "..\README.md"; DestDir: "{app}"; Flags: ignoreversion
Source: "..\assets\clearyap.ico"; DestDir: "{app}\assets"; Flags: ignoreversion
Source: "..\installer\ClearYap.exe"; DestDir: "{app}"; Flags: ignoreversion
Source: "..\installer\setup_env.ps1"; DestDir: "{app}\installer"; Flags: ignoreversion

[Icons]
Name: "{group}\{#MyAppName}"; Filename: "{app}\{#MyAppExeName}"; IconFilename: "{app}\assets\clearyap.ico"
Name: "{group}\{cm:UninstallProgram,{#MyAppName}}"; Filename: "{uninstallexe}"
Name: "{autodesktop}\{#MyAppName}"; Filename: "{app}\{#MyAppExeName}"; IconFilename: "{app}\assets\clearyap.ico"; Tasks: desktopicon

[Run]
Filename: "powershell.exe"; \
  Parameters: "-NoProfile -NonInteractive -WindowStyle Hidden -ExecutionPolicy Bypass -File ""{app}\installer\setup_env.ps1"" -InstallDir ""{app}"" -Mode {code:GetSelectedEngineMode}"; \
  StatusMsg: "Installing Python 3.11 & ClearYap AI Audio Engine in the background (please wait)..."; \
  Flags: waituntilterminated runhidden
Filename: "{app}\{#MyAppExeName}"; Description: "{cm:LaunchProgram,{#StringChange(MyAppName, '&', '&&')}}"; Flags: nowait postinstall skipifsilent

[UninstallDelete]
Type: filesandordirs; Name: "{app}\.python311"
Type: filesandordirs; Name: "{app}\venv"
Type: filesandordirs; Name: "{app}\models"
Type: filesandordirs; Name: "{app}\outputs"
Type: filesandordirs; Name: "{app}\logs"
Type: filesandordirs; Name: "{app}\.app_profile"
Type: filesandordirs; Name: "{app}\.setup_tmp"
Type: filesandordirs; Name: "{app}\__pycache__"

[Code]
function HasNvidiaGPU(): Boolean;
var
  ResultCode: Integer;
begin
  Result := False;
  if FileExists(ExpandConstant('{sys}\nvidia-smi.exe')) then
  begin
    Result := True;
    Exit;
  end;
  if Exec('cmd.exe', '/C nvidia-smi >nul 2>&1', '', SW_HIDE, ewWaitUntilTerminated, ResultCode) then
  begin
    Result := (ResultCode = 0);
  end;
end;

procedure InitializeWizard();
begin
  if not HasNvidiaGPU() then
  begin
    WizardForm.TypesCombo.ItemIndex := 1;
    if WizardForm.TypesCombo.OnChange <> nil then
      WizardForm.TypesCombo.OnChange(WizardForm.TypesCombo);
  end;
end;

function GetSelectedEngineMode(Param: String): String;
var
  CliOverride: String;
begin
  CliOverride := Lowercase(ExpandConstant('{param:ENGINE|}'));
  if (CliOverride = 'cuda') or (CliOverride = 'cpu') then
  begin
    Result := CliOverride;
    Exit;
  end;

  if WizardIsComponentSelected('engine\cuda') then
    Result := 'cuda'
  else
    Result := 'cpu';
end;
