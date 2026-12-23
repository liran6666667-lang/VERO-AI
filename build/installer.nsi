Unicode true
!define APPNAME "VERO AI"
!define APPVER "1.0.0"

VIProductVersion "1.0.0.0"
VIAddVersionKey /LANG=2052 "ProductName" "VERO AI"
VIAddVersionKey /LANG=2052 "FileDescription" "VERO AI"
VIAddVersionKey /LANG=2052 "CompanyName" "吟年"
VIAddVersionKey /LANG=2052 "LegalCopyright" "Copyright © 2026 吟年. All rights reserved."
VIAddVersionKey /LANG=2052 "FileVersion" "1.0.0"
VIAddVersionKey /LANG=2052 "ProductVersion" "1.0.0"
VIAddVersionKey /LANG=2052 "OriginalFilename" "VERO.exe"
VIAddVersionKey /LANG=2052 "InternalName" "VERO"

Name "${APPNAME}"
OutFile "..\out\VERO_AI_1.0_Setup_x64.exe"
InstallDir "$LOCALAPPDATA\Programs\VERO AI"
InstallDirRegKey HKCU "Software\吟年\VERO AI" "InstallDir"
RequestExecutionLevel user
SetCompressor /SOLID lzma
SetCompressorDictSize 64

Icon "..\app\assets\vero.ico"
UninstallIcon "..\app\assets\vero.ico"

Page directory
Page instfiles
UninstPage uninstConfirm
UninstPage instfiles

Section "安装 ${APPNAME}"
  SetShellVarContext current
  SetOutPath "$INSTDIR"
  File /r "..\dist\VERO\*.*"
  CreateDirectory "$DESKTOP"
  CreateShortcut "$DESKTOP\${APPNAME}.lnk" "$INSTDIR\VERO.exe" "" "$INSTDIR\VERO.exe" 0
  CreateDirectory "$SMPROGRAMS\${APPNAME}"
  CreateShortcut "$SMPROGRAMS\${APPNAME}\${APPNAME}.lnk" "$INSTDIR\VERO.exe" "" "$INSTDIR\VERO.exe" 0
  CreateShortcut "$SMPROGRAMS\${APPNAME}\卸载 ${APPNAME}.lnk" "$INSTDIR\Uninstall.exe"
  WriteUninstaller "$INSTDIR\Uninstall.exe"
  WriteRegStr HKCU "Software\吟年\VERO AI" "InstallDir" "$INSTDIR"
  WriteRegStr HKCU "Software\Microsoft\Windows\CurrentVersion\Uninstall\VERO AI" "DisplayName" "VERO AI"
  WriteRegStr HKCU "Software\Microsoft\Windows\CurrentVersion\Uninstall\VERO AI" "DisplayVersion" "${APPVER}"
  WriteRegStr HKCU "Software\Microsoft\Windows\CurrentVersion\Uninstall\VERO AI" "Publisher" "吟年"
  WriteRegStr HKCU "Software\Microsoft\Windows\CurrentVersion\Uninstall\VERO AI" "InstallLocation" "$INSTDIR"
  WriteRegStr HKCU "Software\Microsoft\Windows\CurrentVersion\Uninstall\VERO AI" "DisplayIcon" "$INSTDIR\VERO.exe"
  WriteRegStr HKCU "Software\Microsoft\Windows\CurrentVersion\Uninstall\VERO AI" "UninstallString" '"$INSTDIR\Uninstall.exe"'
  WriteRegDWORD HKCU "Software\Microsoft\Windows\CurrentVersion\Uninstall\VERO AI" "NoModify" 1
  WriteRegDWORD HKCU "Software\Microsoft\Windows\CurrentVersion\Uninstall\VERO AI" "NoRepair" 1
SectionEnd

Section "Uninstall"
  SetShellVarContext current
  Delete "$DESKTOP\${APPNAME}.lnk"
  RMDir /r "$SMPROGRAMS\${APPNAME}"
  Delete "$INSTDIR\Uninstall.exe"
  RMDir /r "$INSTDIR"
  DeleteRegKey HKCU "Software\吟年\VERO AI"
  DeleteRegKey HKCU "Software\Microsoft\Windows\CurrentVersion\Uninstall\VERO AI"
SectionEnd
