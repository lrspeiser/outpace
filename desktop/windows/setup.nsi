Unicode True
!include "MUI2.nsh"
!include "LogicLib.nsh"
!include "x64.nsh"
Name "Outpace"
OutFile "${OUTPUT}"
InstallDir "$LOCALAPPDATA\Programs\Outpace"
RequestExecutionLevel user
SetCompressor zlib
SetCompress off
CRCCheck force
!define KEY "Software\Microsoft\Windows\CurrentVersion\Uninstall\Outpace"
!define MUI_ICON "icon.ico"
!define MUI_UNICON "icon.ico"
!define MUI_WELCOMEPAGE_TEXT "Install Outpace for your Windows account. Allow 2 GB of free space. Microsoft Edge WebView2 is required. Projects live separately in your local Outpace workspace."
!insertmacro MUI_PAGE_WELCOME
!insertmacro MUI_PAGE_INSTFILES
!define MUI_FINISHPAGE_RUN "$INSTDIR\App-${VERSION}\Outpace.exe"
!insertmacro MUI_PAGE_FINISH
!insertmacro MUI_UNPAGE_CONFIRM
!insertmacro MUI_UNPAGE_INSTFILES
!insertmacro MUI_LANGUAGE "English"

Section
  SetShellVarContext current
  ${IfNot} ${RunningX64}
    MessageBox MB_ICONSTOP "Outpace requires 64-bit Windows." /SD IDOK
    Abort
  ${EndIf}
  ${DisableX64FSRedirection}
  IfFileExists "$INSTDIR\.outpace-install" ours
  IfFileExists "$INSTDIR\*.*" conflict
  IfFileExists "$SMPROGRAMS\Outpace.lnk" conflict
  Goto ours
conflict:
  MessageBox MB_ICONSTOP "Another Outpace installation was found. No files were replaced." /SD IDOK
  Abort
ours:
  SetOutPath "$INSTDIR"
  IfFileExists "$INSTDIR\Staging\*.*" conflict
  IfFileExists "$INSTDIR\Previous\*.*" conflict
  InitPluginsDir
  DetailPrint "Preparing the local CAD engine"
  File "/oname=$PLUGINSDIR\runtime.tar.gz" "${RUNTIME}"
  File "/oname=$PLUGINSDIR\app.tar.gz" "${APP}"
  CreateDirectory "$INSTDIR\Staging"
  nsExec::ExecToLog '"$SYSDIR\tar.exe" -xzf "$PLUGINSDIR\runtime.tar.gz" -C "$INSTDIR\Staging"'
  Pop $0
  StrCmp $0 "0" +2
  Goto failed
  nsExec::ExecToLog '"$SYSDIR\tar.exe" -xzf "$PLUGINSDIR\app.tar.gz" -C "$INSTDIR\Staging"'
  Pop $0
  StrCmp $0 "0" +2
  Goto failed
  IfFileExists "$INSTDIR\Staging\Outpace.exe" +2 failed
  Goto failed
  IfFileExists "$INSTDIR\Staging\Python\python.exe" +2 failed
  Goto failed
  IfFileExists "$INSTDIR\App-${VERSION}\*.*" 0 install
  ClearErrors
  Rename "$INSTDIR\App-${VERSION}" "$INSTDIR\Previous"
  IfErrors failed
install:
  ClearErrors
  Rename "$INSTDIR\Staging" "$INSTDIR\App-${VERSION}"
  IfErrors 0 done
  Rename "$INSTDIR\Previous" "$INSTDIR\App-${VERSION}"
failed:
  RMDir /r "$INSTDIR\Staging"
  MessageBox MB_ICONSTOP "Installation failed. Close Outpace, check free space and retry." /SD IDOK
  Abort
done:
  FileOpen $0 "$INSTDIR\.outpace-install" w
  FileWrite $0 "Outpace Windows x64"
  FileClose $0
  FileOpen $0 "$INSTDIR\App-${VERSION}\.outpace-build" w
  FileWrite $0 "Outpace Windows"
  FileClose $0
  SetOutPath "$INSTDIR\App-${VERSION}"
  FileOpen $0 "$INSTDIR\Outpace-MCP.cmd" w
  FileWrite $0 '@"%~dp0App-${VERSION}\Outpace-MCP.cmd"$\r$\n'
  FileClose $0
  CreateShortCut "$SMPROGRAMS\Outpace.lnk" "$INSTDIR\App-${VERSION}\Outpace.exe"
  WriteRegStr HKCU "Software\Classes\Outpace.Project" "" "Outpace project"
  WriteRegStr HKCU "Software\Classes\Outpace.Project\DefaultIcon" "" "$INSTDIR\App-${VERSION}\Outpace.exe,0"
  WriteRegStr HKCU "Software\Classes\Outpace.Project\shell\open\command" "" '"$INSTDIR\App-${VERSION}\Outpace.exe" "%1"'
  WriteRegStr HKCU "Software\Classes\.mccad\OpenWithProgids" "Outpace.Project" ""
  WriteUninstaller "$INSTDIR\Uninstall.exe"
  WriteRegStr HKCU "${KEY}" "DisplayName" "Outpace"
  WriteRegStr HKCU "${KEY}" "DisplayVersion" "${VERSION}"
  WriteRegStr HKCU "${KEY}" "DisplayIcon" "$INSTDIR\App-${VERSION}\Outpace.exe"
  WriteRegStr HKCU "${KEY}" "InstallLocation" "$INSTDIR"
  WriteRegStr HKCU "${KEY}" "UninstallString" '"$INSTDIR\Uninstall.exe"'
  WriteRegDWORD HKCU "${KEY}" "NoModify" 1
  WriteRegDWORD HKCU "${KEY}" "NoRepair" 1
  RMDir /r "$INSTDIR\Previous"
  ${EnableX64FSRedirection}
SectionEnd

Section "Uninstall"
  SetShellVarContext current
  IfFileExists "$INSTDIR\.outpace-install" +2
  Abort
  Delete "$SMPROGRAMS\Outpace.lnk"
  DeleteRegValue HKCU "Software\Classes\.mccad\OpenWithProgids" "Outpace.Project"
  DeleteRegKey HKCU "Software\Classes\Outpace.Project"
  DeleteRegKey HKCU "${KEY}"
  RMDir /r "$INSTDIR\App"
  FindFirst $0 $1 "$INSTDIR\App-*"
cleanup:
  StrCmp $1 "" cleaned
  IfFileExists "$INSTDIR\$1\.outpace-build" 0 +2
  RMDir /r "$INSTDIR\$1"
  FindNext $0 $1
  Goto cleanup
cleaned:
  FindClose $0
  Delete "$INSTDIR\Outpace-MCP.cmd"
  Delete "$INSTDIR\.outpace-install"
  Delete "$INSTDIR\Uninstall.exe"
  RMDir "$INSTDIR"
SectionEnd
