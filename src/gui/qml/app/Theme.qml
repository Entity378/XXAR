pragma Singleton
import QtQuick 2.15

QtObject {
    readonly property color window: uiTheme.colors.window
    readonly property color windowHover: uiTheme.colors.windowHover
    readonly property color browserRowHover: uiTheme.colors.browserRowHover
    readonly property color frame: uiTheme.colors.frame
    readonly property color page: uiTheme.colors.page
    readonly property color panel: uiTheme.colors.panel
    readonly property color panelHover: uiTheme.colors.panelHover
    readonly property color panelPressed: uiTheme.colors.panelPressed
    readonly property color field: uiTheme.colors.field
    readonly property color inset: uiTheme.colors.inset
    readonly property color fieldHover: uiTheme.colors.fieldHover
    readonly property color optionSelected: uiTheme.colors.optionSelected
    readonly property color card: uiTheme.colors.card
    readonly property color cardHover: uiTheme.colors.cardHover
    readonly property color cardPressed: uiTheme.colors.cardPressed
    readonly property color thumbnail: uiTheme.colors.thumbnail
    readonly property color chooserRow: uiTheme.colors.chooserRow
    readonly property color chooserRowHover: uiTheme.colors.chooserRowHover
    readonly property color navPill: uiTheme.colors.navPill
    readonly property color tooltip: uiTheme.colors.tooltip
    readonly property color shadow: uiTheme.colors.shadow

    readonly property color editorPanel: uiTheme.colors.editorPanel
    readonly property color editorButton: uiTheme.colors.editorButton
    readonly property color divider: uiTheme.colors.divider
    readonly property color editorBorder: uiTheme.colors.editorBorder
    readonly property color lane: uiTheme.colors.lane
    readonly property color editorButtonHover: uiTheme.colors.editorButtonHover
    readonly property color editorRowHover: uiTheme.colors.editorRowHover
    readonly property color timelineZero: uiTheme.colors.timelineZero
    readonly property color flagCustom: uiTheme.colors.flagCustom
    readonly property color marker: uiTheme.colors.marker

    readonly property color border: uiTheme.colors.border
    readonly property color borderStrong: uiTheme.colors.borderStrong
    readonly property color checkboxBorder: uiTheme.colors.checkboxBorder

    readonly property color button: uiTheme.colors.button
    readonly property color buttonHover: uiTheme.colors.buttonHover
    readonly property color buttonPressed: uiTheme.colors.buttonPressed
    readonly property color buttonDisabled: uiTheme.colors.buttonDisabled
    readonly property color buttonBusy: uiTheme.colors.buttonBusy
    readonly property color secondaryButton: uiTheme.colors.secondaryButton
    readonly property color controlOff: uiTheme.colors.controlOff
    readonly property color switchKnob: uiTheme.colors.switchKnob
    readonly property color stepInactive: uiTheme.colors.stepInactive
    readonly property color scrollHandle: uiTheme.colors.scrollHandle
    readonly property color track: uiTheme.colors.track
    readonly property color modEnabled: uiTheme.colors.modEnabled
    readonly property color modEnabledPressed: uiTheme.colors.modEnabledPressed
    readonly property color modDisabledHover: uiTheme.colors.modDisabledHover
    readonly property color modDisabledPressed: uiTheme.colors.modDisabledPressed
    readonly property color debugButton: uiTheme.colors.debugButton
    readonly property color debugButtonHover: uiTheme.colors.debugButtonHover
    readonly property color debugButtonPressed: uiTheme.colors.debugButtonPressed
    readonly property color badge: uiTheme.colors.badge

    readonly property color accent: uiTheme.colors.accent
    readonly property color accentLight: uiTheme.colors.accentLight
    readonly property color accentDark: uiTheme.colors.accentDark
    readonly property color accentWash: withAlpha(accent, 0.14)
    readonly property color danger: uiTheme.colors.danger
    readonly property color warning: uiTheme.colors.warning
    readonly property color accentDisabled: uiTheme.colors.accentDisabled
    readonly property color accentDisabledHover: uiTheme.colors.accentDisabledHover
    readonly property color accentDisabledPressed: uiTheme.colors.accentDisabledPressed

    readonly property color notice: uiTheme.colors.notice
    readonly property color noticeText: uiTheme.colors.noticeText
    readonly property color noticeBox: uiTheme.colors.noticeBox
    readonly property color warningBox: uiTheme.colors.warningBox
    readonly property color error: uiTheme.colors.error
    readonly property color errorText: uiTheme.colors.errorText
    readonly property color errorBox: uiTheme.colors.errorBox
    readonly property color scoreHigh: uiTheme.colors.scoreHigh
    readonly property color scoreMedium: uiTheme.colors.scoreMedium
    readonly property color scoreLow: uiTheme.colors.scoreLow
    readonly property color scorePoor: uiTheme.colors.scorePoor

    readonly property color text: uiTheme.colors.text
    readonly property color textBody: uiTheme.colors.textBody
    readonly property color textLabel: uiTheme.colors.textLabel
    readonly property color textNote: uiTheme.colors.textNote
    readonly property color textDescription: uiTheme.colors.textDescription
    readonly property color textMuted: uiTheme.colors.textMuted
    readonly property color textSecondary: uiTheme.colors.textSecondary
    readonly property color textFaint: uiTheme.colors.textFaint
    readonly property color textPlaceholder: uiTheme.colors.textPlaceholder
    readonly property color textHint: uiTheme.colors.textHint
    readonly property color textPill: uiTheme.colors.textPill
    readonly property color link: uiTheme.colors.link
    readonly property color textAccent: uiTheme.colors.textAccent
    readonly property color textOnAccent: uiTheme.colors.textOnAccent
    readonly property color textOnColor: uiTheme.colors.textOnColor
    readonly property color textOnCardMuted: uiTheme.colors.textOnCardMuted
    readonly property color textOnCard: uiTheme.colors.textOnCard
    readonly property color textButtonDisabled: uiTheme.colors.textButtonDisabled

    readonly property color chatPanelTop: uiTheme.colors.chatPanelTop
    readonly property color chatPanelBottom: uiTheme.colors.chatPanelBottom
    readonly property color bubble: uiTheme.colors.bubble
    readonly property color bubbleText: uiTheme.colors.bubbleText

    // The color's own alpha scales it too, so a theme can lighten all of them at once.
    function withAlpha(baseColor, opacity) {
        return Qt.rgba(baseColor.r, baseColor.g, baseColor.b, baseColor.a * opacity)
    }

    readonly property string fontFamily: "Alatsi"
    readonly property string fontFamilyTitle: "Audiowide"
    readonly property string fontFamilyWizardTitle: "Stretch Pro"
    readonly property string fontFamilyChat: "inpin hongmengti"
    readonly property string fontFamilySymbols: "Segoe UI Symbol"
    // Consolas comes with Windows, and on Linux fontconfig turns monospace into the system's fixed-width font.
    readonly property string fontFamilyMono: Qt.platform.os === "windows" ? "Consolas" : "monospace"

    readonly property int fontSizeHuge: 40
    readonly property int fontSizeLarge: 32
    readonly property int fontSizeMedium: 20
    readonly property int fontSizeNormal: 16
    readonly property int fontSizeSmall: 14

    readonly property int spacingTiny: 4
    readonly property int spacingSmall: 8
    readonly property int spacingMedium: 16
    readonly property int spacingLarge: 24
    readonly property int spacingHuge: 36

    readonly property int radiusSmall: 18
    readonly property int radiusMedium: 20
    readonly property int radiusLarge: 36

    readonly property int buttonHeight: 31
    readonly property int buttonHeightLarge: 47
    readonly property int buttonHeightHuge: 69

    readonly property int navbarIconSize: 35
    readonly property int navbarButtonSize: 68

    readonly property int animationDuration: 200
    readonly property int animationDurationSlow: 400

    property var easingStandard: Easing.OutCubic
    property var easingEnter: Easing.OutBack
    property var easingExit: Easing.InCubic

    function asset(fileName) {
        return uiTheme.assets[fileName] || "../assets/shared/" + fileName
    }

    function gameAsset(gameId, fileName) {
        return "../assets/themes/" + gameId + "/" + fileName
    }
}
