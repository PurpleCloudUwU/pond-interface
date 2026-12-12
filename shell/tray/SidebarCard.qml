pragma ComponentBehavior: Bound

import QtQuick
import Quickshell
import Quickshell.Services.SystemTray
import Quickshell.Widgets
import ".." as Shell
import Quickshell.Wayland
import "." as Tray

// Status notifier items as a sidebar card. Hidden while no app offers a tray icon.
Shell.Card {
  id: root
  property real collapseProgress: 0
  readonly property real widthProgress: Shell.Theme.collapseWidth(collapseProgress)
  readonly property int contentPadding: 4
  readonly property int buttonSize: 36
  readonly property int count: items.count
  implicitWidth: Shell.Theme.lerp(Shell.Theme.sidebarCardExpandedWidth,
      Shell.Theme.sidebarCardCollapsedWidth, widthProgress)
  implicitHeight: count === 0 ? 0 : 2 * contentPadding + buttons.implicitHeight
  visible: count > 0
  radius: Shell.Theme.lerp(12, Shell.Theme.sidebarCardRadius, widthProgress)
  Behavior on implicitHeight { Shell.Motion {} }

  // Pond-styled menus (the shell has no QApplication, so native SNI menus can't show).
  property var menuItem: null
  property var menuPath: []
  property var menuButton: null
  readonly property var entries: {
    const level = openers.instances[openers.instances.length - 1];
    return level ? level.children.values : [];
  }
  readonly property var options: {
    const rows = entries.map((entry, index) => ({
      value: index, label: entry.text, separator: entry.isSeparator,
      disabled: entry.isSeparator || !entry.enabled,
      checked: entry.checkState === Qt.Checked, submenu: entry.hasChildren
    }));
    return menuPath.length > 1 ? [{value: -1, label: "Back"}].concat(rows) : rows;
  }
  readonly property bool menuOpen: menuPath.length > 0

  function openMenu(item, button) {
    if (!item.hasMenu) return;
    if (menuItem === item) { closeMenu(); return; }
    menuButton = button;
    menuItem = item;
    menuPath = [item.menu];
  }
  function closeMenu() {
    menuItem = null;
    menuButton = null;
    menuPath = [];
  }
  function back() {
    if (menuPath.length > 1) menuPath = menuPath.slice(0, -1);
    else closeMenu();
  }
  function choose(index) {
    const entry = entries[index];
    if (!entry) back();
    else if (entry.hasChildren) menuPath = menuPath.concat(entry);
    else { entry.triggered(); closeMenu(); }
  }

  Variants {
    id: openers
    model: root.menuPath
    delegate: QsMenuOpener {
      required property var modelData
      menu: modelData
    }
  }

  PopupWindow {
    id: menuWindow
    readonly property int pad: 48
    visible: root.menuOpen && root.menuButton !== null
    grabFocus: true
    color: "transparent"
    BackgroundEffect.blurRegion: Shell.Theme.translucent ? menuBlur : null
    // Only the menu itself takes input; clicks on the shadow margin count as outside.
    mask: Region { item: dropdown }
    anchor.item: root.menuButton
    anchor.rect.x: root.menuButton ? root.menuButton.width + 8 - pad : 0
    anchor.rect.y: -pad
    anchor.edges: Edges.Top | Edges.Left
    anchor.gravity: Edges.Bottom | Edges.Right
    anchor.adjustment: PopupAdjustment.Slide
    implicitWidth: dropdown.width + 2 * pad
    implicitHeight: dropdown.height + 2 * pad
    onVisibleChanged: if (!visible && root.menuOpen) root.closeMenu()

    Region {
      id: menuBlur
      regions: [dropdown.blurRegion]
    }
    Tray.Menu {
      id: dropdown
      x: menuWindow.pad
      y: menuWindow.pad
      width: 236
      maximumHeight: 520
      options: root.options
      onDismissed: root.back()
      onSelected: value => root.choose(Number(value))
    }
  }

  Flow {
    id: buttons
    x: Math.round((root.width - width) / 2)
    y: root.contentPadding
    // Whole buttons only, so the icons stay centred in both widths.
    width: Math.max(root.buttonSize, Math.floor((root.width - 2 * root.contentPadding)
        / root.buttonSize) * root.buttonSize)

    Repeater {
      id: items
      model: SystemTray.items

      delegate: Item {
        id: button
        required property var modelData
        width: root.buttonSize
        height: root.buttonSize
        Accessible.role: Accessible.Button
        Accessible.name: modelData.tooltipTitle || modelData.title || modelData.id
        Accessible.onPressAction: activate()

        function showMenu() { root.openMenu(modelData, button); }

        function activate() {
          if (modelData.onlyMenu) showMenu();
          else modelData.activate();
        }

        Rectangle {
          anchors.fill: parent
          radius: 8
          color: Shell.Theme.colors.installHover
          opacity: pointer.containsMouse || root.menuItem === button.modelData ? 1 : 0
          Behavior on opacity { Shell.HoverAnimation {} }
        }

        IconImage {
          anchors.centerIn: parent
          width: 16
          height: 16
          source: button.modelData.icon
          asynchronous: true
          opacity: pointer.containsMouse ? 1 : 0.7
        }

        MouseArea {
          id: pointer
          anchors.fill: parent
          hoverEnabled: true
          cursorShape: Qt.PointingHandCursor
          acceptedButtons: Qt.LeftButton | Qt.MiddleButton | Qt.RightButton
          onClicked: mouse => {
            if (mouse.button === Qt.RightButton) button.showMenu();
            else if (mouse.button === Qt.MiddleButton) button.modelData.secondaryActivate();
            else button.activate();
          }
          onWheel: wheel => button.modelData.scroll(wheel.angleDelta.y, false)
        }
      }
    }
  }
}
