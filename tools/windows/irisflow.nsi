; Irisflow installer for Windows (built by build_windows.sh with makensis).
; Installs for the current user only: no administrator rights are needed.
; Defines passed by the build script: VERSION, STAGE (the prepared folder), OUTFILE.

Unicode true
SetCompressor /SOLID lzma
RequestExecutionLevel user

!include "MUI2.nsh"

Name "Irisflow ${VERSION}"
OutFile "${OUTFILE}"
InstallDir "$LOCALAPPDATA\Programs\Irisflow"
InstallDirRegKey HKCU "Software\Irisflow" "InstallDir"
BrandingText "Irisflow ${VERSION}"

VIProductVersion "${VERSION}.0"
VIAddVersionKey /LANG=1033 "ProductName" "Irisflow"
VIAddVersionKey /LANG=1033 "FileDescription" "Irisflow installer"
VIAddVersionKey /LANG=1033 "FileVersion" "${VERSION}"
VIAddVersionKey /LANG=1033 "ProductVersion" "${VERSION}"
VIAddVersionKey /LANG=1033 "LegalCopyright" "Irisflow"

!define MUI_ICON "${STAGE}\irisflow.ico"
!define MUI_UNICON "${STAGE}\irisflow.ico"
!define MUI_ABORTWARNING
!define MUI_FINISHPAGE_RUN "$INSTDIR\Irisflow.bat"
!define MUI_FINISHPAGE_RUN_TEXT "$(RunNow)"

!insertmacro MUI_PAGE_WELCOME
!insertmacro MUI_PAGE_DIRECTORY
!insertmacro MUI_PAGE_INSTFILES
!insertmacro MUI_PAGE_FINISH
!insertmacro MUI_UNPAGE_CONFIRM
!insertmacro MUI_UNPAGE_INSTFILES

!insertmacro MUI_LANGUAGE "Japanese"
!insertmacro MUI_LANGUAGE "English"

LangString RunNow ${LANG_JAPANESE} "Irisflow を起動する"
LangString RunNow ${LANG_ENGLISH} "Start Irisflow"
LangString DesktopIcon ${LANG_JAPANESE} "Irisflow"
LangString DesktopIcon ${LANG_ENGLISH} "Irisflow"

Function .onInit
  !insertmacro MUI_LANGDLL_DISPLAY
FunctionEnd

Section "Irisflow" SecMain
  SectionIn RO
  SetOutPath "$INSTDIR"
  ; replace an older version cleanly (only the folders this installer owns)
  RMDir /r "$INSTDIR\python"
  RMDir /r "$INSTDIR\app"
  File /r "${STAGE}\*.*"

  WriteRegStr HKCU "Software\Irisflow" "InstallDir" "$INSTDIR"
  WriteUninstaller "$INSTDIR\Uninstall.exe"

  CreateDirectory "$SMPROGRAMS\Irisflow"
  CreateShortcut "$SMPROGRAMS\Irisflow\Irisflow.lnk" "$INSTDIR\Irisflow.bat" "" "$INSTDIR\irisflow.ico" 0 SW_SHOWMINIMIZED
  CreateShortcut "$SMPROGRAMS\Irisflow\Uninstall Irisflow.lnk" "$INSTDIR\Uninstall.exe"
  CreateShortcut "$DESKTOP\Irisflow.lnk" "$INSTDIR\Irisflow.bat" "" "$INSTDIR\irisflow.ico" 0 SW_SHOWMINIMIZED

  !define UNINST "Software\Microsoft\Windows\CurrentVersion\Uninstall\Irisflow"
  WriteRegStr HKCU "${UNINST}" "DisplayName" "Irisflow"
  WriteRegStr HKCU "${UNINST}" "DisplayVersion" "${VERSION}"
  WriteRegStr HKCU "${UNINST}" "Publisher" "Irisflow"
  WriteRegStr HKCU "${UNINST}" "DisplayIcon" "$INSTDIR\irisflow.ico"
  WriteRegStr HKCU "${UNINST}" "InstallLocation" "$INSTDIR"
  WriteRegStr HKCU "${UNINST}" "UninstallString" '"$INSTDIR\Uninstall.exe"'
  WriteRegDWORD HKCU "${UNINST}" "NoModify" 1
  WriteRegDWORD HKCU "${UNINST}" "NoRepair" 1
SectionEnd

Section "Uninstall"
  ; remove only what the installer put there (never the whole folder recursively)
  RMDir /r "$INSTDIR\python"
  RMDir /r "$INSTDIR\app"
  RMDir /r "$INSTDIR\docs"
  RMDir /r "$INSTDIR\tools"
  Delete "$INSTDIR\Irisflow.bat"
  Delete "$INSTDIR\README.md"
  Delete "$INSTDIR\irisflow.ico"
  Delete "$INSTDIR\Uninstall.exe"
  RMDir "$INSTDIR"
  Delete "$DESKTOP\Irisflow.lnk"
  Delete "$SMPROGRAMS\Irisflow\Irisflow.lnk"
  Delete "$SMPROGRAMS\Irisflow\Uninstall Irisflow.lnk"
  RMDir "$SMPROGRAMS\Irisflow"
  DeleteRegKey HKCU "Software\Microsoft\Windows\CurrentVersion\Uninstall\Irisflow"
  DeleteRegKey HKCU "Software\Irisflow"
SectionEnd
