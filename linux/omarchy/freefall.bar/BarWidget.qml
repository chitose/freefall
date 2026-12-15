import QtQuick
import Quickshell
import Quickshell.Io
import qs.Commons
import qs.Commons as Commons
import qs.Ui

// Freefall on the Omarchy bar. Reads the desktop daemon's status file
// ($XDG_RUNTIME_DIR/freefall/status.json) and drives it with `freefall ctl`.
// Left click opens a card (type a task, dry run or live, talk, stop); right
// click stops whatever runs. Nothing polls: the file is watched.
BarWidget {
  id: root
  moduleName: "freefall.bar"
  implicitWidth: button.implicitWidth
  implicitHeight: button.implicitHeight

  readonly property string freefallBin: Quickshell.env("FREEFALL_BIN") || "freefall"
  readonly property string statusPath: (Quickshell.env("XDG_RUNTIME_DIR") || "/tmp") + "/freefall/status.json"

  // Status, as the daemon wrote it. "off" when there is no daemon.
  property string agentState: "off"
  property bool live: false
  property string task: ""
  property string result: ""
  property var lines: []
  property bool popupOpen: false

  readonly property bool busy: agentState === "working" || agentState === "listening"
  readonly property string lastLine: lines.length > 0 ? lines[lines.length - 1] : ""

  function close() { popupOpen = false }

  function clip(value, n) {
    var s = typeof value === "string" ? value : ""
    return s.length > n ? s.slice(0, n) + "…" : s
  }

  function parse(text) {
    var s
    try { s = JSON.parse(text) } catch (e) { clear(); return }
    if (!s || typeof s !== "object") { clear(); return }
    var known = ["idle", "listening", "working", "done", "error"]
    root.agentState = known.indexOf(s.state) >= 0 ? s.state : "idle"
    root.live = s.live === true
    root.task = clip(s.task, 300)
    root.result = clip(s.result, 300)
    var ls = Array.isArray(s.lines) ? s.lines.slice(-6) : []
    root.lines = ls.map(function(l) { return clip(l, 160) })
  }

  function clear() {
    root.agentState = "off"
    root.lines = []
    root.task = ""
    root.result = ""
  }

  // Arguments go to the process as a list: task text is never shell-parsed.
  function ctl(args) {
    if (ctlProcess.running) return
    ctlProcess.command = [root.freefallBin, "ctl"].concat(args)
    ctlProcess.running = true
  }

  function runTask(isLive) {
    var text = taskField.text.trim()
    if (text.length === 0) return
    ctl(isLive ? ["run", "--live", text] : ["run", text])
    taskField.text = ""
  }

  Translations { id: strings; directory: Qt.resolvedUrl("i18n") }

  Process { id: ctlProcess }

  FileView {
    path: root.statusPath
    watchChanges: true
    printErrors: false
    onFileChanged: reload()
    onLoaded: root.parse(text())
    onLoadFailed: root.clear()
  }

  WidgetButton {
    id: button
    anchors.fill: parent
    bar: root.bar
    text: root.agentState === "off" ? "\u{F0CB5}"
        : root.agentState === "listening" ? "\u{F036C}"
        : root.agentState === "error" ? "\u{F0028}"
        : "\u{F0CB4}"
    active: root.busy && root.live
    opacity: root.agentState === "off" ? 0.5 : 1
    tooltipText: root.agentState === "off" ? strings.t("tooltip.off")
        : root.agentState === "idle" ? strings.t("tooltip.idle")
        : root.agentState === "listening" ? strings.t("tooltip.listening")
        : root.agentState === "error" ? strings.t("tooltip.error").arg(root.lastLine)
        : strings.t("tooltip." + root.agentState).arg(root.result || root.lastLine || root.task)
    onPressed: function(mouseButton) {
      if (mouseButton === Qt.RightButton) { if (root.busy) root.ctl(["stop"]) }
      else root.popupOpen = !root.popupOpen
    }
  }

  component Label: Text {
    textFormat: Text.PlainText
    color: Commons.Color.popups.text
    font.family: Style.font.family
    font.pixelSize: Style.font.body
    wrapMode: Text.Wrap
  }

  PopupCard {
    id: popup
    anchorItem: root
    bar: root.bar
    owner: root
    open: root.popupOpen
    contentWidth: popup.fittedContentWidth(Style.space(380))
    contentHeight: popup.fittedContentHeight(column.implicitHeight)

    Column {
      id: column
      width: parent.width
      spacing: Style.space(8)

      Label {
        width: parent.width
        font.pixelSize: Style.font.subtitle
        font.bold: true
        text: strings.t("title") + " · " + strings.t("state." + root.agentState)
            + (root.busy ? " (" + strings.t(root.live ? "mode.live" : "mode.dry") + ")" : "")
      }

      Label {
        width: parent.width
        visible: root.task.length > 0
        font.italic: true
        text: root.task
      }

      Repeater {
        model: root.lines
        Label {
          required property string modelData
          width: column.width
          opacity: 0.75
          font.pixelSize: Style.font.small || Style.font.body
          elide: Text.ElideRight
          wrapMode: Text.NoWrap
          text: modelData
        }
      }

      Label {
        width: parent.width
        visible: root.agentState === "off"
        text: strings.t("hint.off")
      }

      TextField {
        id: taskField
        width: parent.width
        visible: root.agentState !== "off" && !root.busy
        placeholderText: strings.t("placeholder")
        onAccepted: root.runTask(false)
      }

      Row {
        spacing: Style.space(6)
        visible: root.agentState !== "off"

        Button {
          visible: !root.busy
          bordered: true
          text: strings.t("run.dry")
          onClicked: root.runTask(false)
        }
        Button {
          visible: !root.busy
          bordered: true
          text: strings.t("run.live")
          onClicked: root.runTask(true)
        }
        Button {
          visible: !root.busy || root.agentState === "listening"
          bordered: true
          iconText: "\u{F036C}"
          text: root.agentState === "listening" ? strings.t("send") : strings.t("talk")
          onClicked: root.ctl(["ptt-toggle"])
        }
        Button {
          visible: root.busy
          bordered: true
          active: true
          iconText: "\u{F04DB}"
          text: strings.t("stop")
          onClicked: root.ctl(["stop"])
        }
      }

      Label {
        width: parent.width
        visible: root.busy
        opacity: 0.6
        text: strings.t("hint.stop")
      }
    }
  }
}
