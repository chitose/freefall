import QtQuick
import Quickshell
import Quickshell.Io
import Quickshell.Wayland
import qs.Commons
import qs.Commons as Commons

// Freefall's on-screen companion: a marker that flies to where the agent is
// about to click or type, with a short label. Reads
// $XDG_RUNTIME_DIR/freefall/companion.json (global logical coordinates, the
// space hyprctl and the capture use). The overlay never takes input (empty
// mask) and is only mapped while there is something to show.
Item {
  id: root

  readonly property string feedPath: (Quickshell.env("XDG_RUNTIME_DIR") || "/tmp") + "/freefall/companion.json"
  readonly property int lingerMs: 2500

  property bool active: false
  property bool live: false
  property real gx: 0
  property real gy: 0
  property string verb: ""
  property string label: ""
  property int seq: 0

  function clip(value, n) {
    var s = typeof value === "string" ? value : ""
    return s.length > n ? s.slice(0, n) + "…" : s
  }

  function parse(text) {
    var d
    try { d = JSON.parse(text) } catch (e) { return }
    if (!d || typeof d !== "object" || typeof d.seq !== "number") return
    // Old feeds (a crashed run) are ignored.
    if (typeof d.t !== "number" || Date.now() / 1000 - d.t > 30) { root.active = false; return }
    if (d.state === "idle") { hideTimer.restart(); return }
    if (typeof d.x !== "number" || typeof d.y !== "number" || !isFinite(d.x) || !isFinite(d.y)) return
    root.live = d.live === true
    root.gx = d.x
    root.gy = d.y
    root.verb = clip(d.verb, 20)
    root.label = clip(d.label, 100)
    root.seq = d.seq
    root.active = true
    hideTimer.restart()
  }

  FileView {
    path: root.feedPath
    watchChanges: true
    printErrors: false
    onFileChanged: reload()
    onLoaded: root.parse(text())
  }

  Timer {
    id: hideTimer
    interval: root.lingerMs
    onTriggered: root.active = false
  }

  Variants {
    model: Quickshell.screens

    PanelWindow {
      id: win
      required property var modelData
      screen: modelData

      readonly property real localX: root.gx - modelData.x
      readonly property real localY: root.gy - modelData.y
      readonly property bool here: localX >= 0 && localY >= 0 && localX < modelData.width && localY < modelData.height

      visible: root.active && here || marker.opacity > 0.01
      color: "transparent"
      anchors { top: true; bottom: true; left: true; right: true }
      exclusionMode: ExclusionMode.Ignore
      WlrLayershell.layer: WlrLayer.Overlay
      WlrLayershell.namespace: "freefall-companion"
      WlrLayershell.keyboardFocus: WlrKeyboardFocus.None
      mask: Region {}

      Item {
        id: marker
        readonly property color tint: root.live ? Commons.Color.urgent : Commons.Color.accent
        x: win.localX
        y: win.localY
        opacity: root.active && win.here ? 1 : 0

        Behavior on x { NumberAnimation { duration: Style.duration(240); easing.type: Easing.Bezier; easing.bezierCurve: Style.easeOut } }
        Behavior on y { NumberAnimation { duration: Style.duration(240); easing.type: Easing.Bezier; easing.bezierCurve: Style.easeOut } }
        Behavior on opacity { NumberAnimation { duration: Style.duration(root.active ? 180 : 120); easing.type: Easing.OutCubic } }

        // Ring centred on the target; it gives a little each time a new command lands.
        Rectangle {
          id: ring
          width: Style.space(34)
          height: width
          radius: width / 2
          x: -width / 2
          y: -height / 2
          color: "transparent"
          border.width: Math.max(2, Style.space(3))
          border.color: marker.tint
          scale: 1

          SequentialAnimation {
            id: pulse
            NumberAnimation { target: ring; property: "scale"; to: 0.8; duration: Style.duration(90); easing.type: Easing.OutCubic }
            NumberAnimation { target: ring; property: "scale"; to: 1; duration: Style.duration(160); easing.type: Easing.OutCubic }
          }
          Connections {
            target: root
            function onSeqChanged() { pulse.restart() }
          }
        }

        Rectangle {
          width: Style.space(8)
          height: width
          radius: width / 2
          x: -width / 2
          y: -height / 2
          color: marker.tint
        }

        // Label pill, below and to the right of the target.
        Rectangle {
          visible: root.label.length > 0
          x: Style.space(22)
          y: Style.space(14)
          width: labelText.implicitWidth + Style.space(16)
          height: labelText.implicitHeight + Style.space(8)
          radius: height / 2
          color: Commons.Color.popups.background
          border.width: 1
          border.color: marker.tint

          Text {
            id: labelText
            anchors.centerIn: parent
            textFormat: Text.PlainText
            text: root.live ? root.label : "dry run · " + root.label
            color: Commons.Color.popups.text
            font.family: Style.font.family
            font.pixelSize: Style.font.body
          }
        }
      }
    }
  }
}
