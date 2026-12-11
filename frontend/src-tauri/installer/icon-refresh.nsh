!macro QF_NOTIFY_ICON_CHANGED path
  ; SHCNE_UPDATEITEM, SHCNF_PATHW | SHCNF_FLUSHNOWAIT
  System::Call 'shell32::SHChangeNotify(i 0x2000, i 0x2005, w "${path}", p 0)'
!macroend

!macro NSIS_HOOK_PREFINISHPAGE
  !undef MUI_FINISHPAGE_SHOWREADME_FUNCTION
  !define MUI_FINISHPAGE_SHOWREADME_FUNCTION QF_CreateDesktopShortcut

  Function QF_CreateDesktopShortcut
    Call CreateOrUpdateDesktopShortcut
    Push "$DESKTOP\${PRODUCTNAME}.lnk"
    Call QF_UpdateShortcutIcon
  FunctionEnd

  Function QF_UpdateShortcutIcon
    Exch $R4
    Push $0
    Push $1
    Push $2
    Push $3

    ${If} ${FileExists} "$R4"
      !insertmacro IsShortcutTarget "$R4" "$INSTDIR\${MAINBINARYNAME}.exe"
      Pop $3
      ${If} $3 = 1
        !insertmacro ComHlpr_CreateInProcInstance ${CLSID_ShellLink} ${IID_IShellLink} r0 ""
        ${If} $0 P<> 0
          ${IUnknown::QueryInterface} $0 '("${IID_IPersistFile}",.r1)'
          ${If} $1 P<> 0
            ${IPersistFile::Load} $1 '("$R4", ${STGM_READWRITE}).r2'
            ${If} $2 = 0
              ${IShellLink::SetIconLocation} $0 '("$INSTDIR\queryflow-spatial.ico", 0).r2'
              ${If} $2 = 0
                ${IPersistFile::Save} $1 '("$R4", 1).r2'
                ${If} $2 = 0
                  !insertmacro QF_NOTIFY_ICON_CHANGED "$R4"
                ${EndIf}
              ${EndIf}
            ${EndIf}
            ${IUnknown::Release} $1 ""
          ${EndIf}
          ${IUnknown::Release} $0 ""
        ${EndIf}
      ${EndIf}
    ${EndIf}

    Pop $3
    Pop $2
    Pop $1
    Pop $0
    Pop $R4
  FunctionEnd
!macroend

!macro NSIS_HOOK_POSTINSTALL
  !insertmacro QF_NOTIFY_ICON_CHANGED "$INSTDIR\${MAINBINARYNAME}.exe"
  !insertmacro QF_NOTIFY_ICON_CHANGED "$INSTDIR\queryflow-spatial.ico"

  Push "$DESKTOP\${PRODUCTNAME}.lnk"
  Call QF_UpdateShortcutIcon
  !insertmacro MUI_STARTMENU_GETFOLDER Application $R5
  Push "$SMPROGRAMS\$R5\${PRODUCTNAME}.lnk"
  Call QF_UpdateShortcutIcon

  ; Existing pins keep their target, arguments, and AppUserModelID.
  StrCpy $R5 "$APPDATA\Microsoft\Internet Explorer\Quick Launch\User Pinned\TaskBar"
  ClearErrors
  FindFirst $R6 $R7 "$R5\*.lnk"
  ${IfNot} ${Errors}
    ${Do}
      Push "$R5\$R7"
      Call QF_UpdateShortcutIcon
      ClearErrors
      FindNext $R6 $R7
    ${LoopUntil} ${Errors}
    FindClose $R6
  ${EndIf}
  ClearErrors

  ; Explorer can retain the taskbar group's image after individual link updates.
  ; SHCNE_ASSOCCHANGED, SHCNF_IDLIST | SHCNF_FLUSH
  System::Call 'shell32::SHChangeNotify(i 0x08000000, i 0x1000, p 0, p 0)'
!macroend
