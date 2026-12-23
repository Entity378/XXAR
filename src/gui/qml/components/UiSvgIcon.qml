import QtQuick 2.15
import QtQuick.Shapes 1.15
import "../app"

Item {
    id: icon

    property string name: ""
    property color color: Theme.text
    readonly property var spec: icons[name] || { box: 16, paths: [] }
    readonly property var icons: ({
        "play": { box: 16, paths: [{ d: "M4 2.5v11l9-5.5z", fill: true }] },
        "pause": { box: 16, paths: [{ d: "M4 2.5h3v11H4zM9 2.5h3v11H9z", fill: true }] },
        "stop": { box: 16, paths: [{ d: "M4.5 3.5h7a1 1 0 0 1 1 1v7a1 1 0 0 1 -1 1h-7a1 1 0 0 1 -1 -1v-7a1 1 0 0 1 1 -1z", fill: true }] },
        "start": { box: 16, paths: [{ d: "M3 3h2v10H3zM13 3v10L6 8z", fill: true }] },
        "end": { box: 16, paths: [{ d: "M11 3h2v10h-2zM3 3v10l7-5z", fill: true }] },
        "loop": { box: 16, paths: [{ d: "M4 6h7l-2-2m2 2l-2 2M12 10H5l2 2m-2-2l2-2", stroke: 1.5 }] },
        "seam": { box: 16, paths: [{ d: "M8 2v2M8 6v2M8 10v2M8 14v0", stroke: 1.4 }, { d: "M1.5 5v6l4.5-3zM10 5v6l4.5-3z", fill: true }] },
        "selplay": { box: 16, paths: [{ d: "M4.5 2.5H2.5v11h2M11.5 2.5h2v11h-2", stroke: 1.5 }, { d: "M6 5v6l5-3z", fill: true }] },
        "zin": { box: 16, paths: [{ d: "M2.5 7a4.5 4.5 0 1 0 9 0a4.5 4.5 0 1 0 -9 0", stroke: 1.5 }, { d: "M10.5 10.5L14 14M5 7h4M7 5v4", stroke: 1.5 }] },
        "zout": { box: 16, paths: [{ d: "M2.5 7a4.5 4.5 0 1 0 9 0a4.5 4.5 0 1 0 -9 0", stroke: 1.5 }, { d: "M10.5 10.5L14 14M5 7h4", stroke: 1.5 }] },
        "zsel": { box: 16, paths: [{ d: "M2 5V2h3M11 2h3v3M14 11v3h-3M5 14H2v-3", stroke: 1.5 }, { d: "M5.5 5.5h5v5h-5z", fill: true }] },
        "zfit": { box: 16, paths: [{ d: "M2 8h12M2 8l3-3M2 8l3 3M14 8l-3-3M14 8l-3 3", stroke: 1.5 }] },
        "undo": { box: 16, paths: [{ d: "M5 4L2 7l3 3M2.5 7H10a3.5 3.5 0 0 1 0 7H7", stroke: 1.5 }] },
        "redo": { box: 16, paths: [{ d: "M11 4l3 3-3 3M13.5 7H6a3.5 3.5 0 0 0 0 7h3", stroke: 1.5 }] },
        "switch": { box: 16, paths: [{ d: "M2 5h9l-2-2M14 11H5l2 2", stroke: 1.5 }] },
        "segment": { box: 16, paths: [{ d: "M2 4h12v8h-12z", stroke: 1.4 }, { d: "M5 7v2M7 5.5v5M9 6.5v3M11 7.5v1", stroke: 1.4 }] },
        "note": { box: 16, paths: [{ d: "M6 12V3l7-1.5v9", stroke: 1.5 }, { d: "M2.5 12a2 2 0 1 0 4 0a2 2 0 1 0 -4 0M9.5 10.5a2 2 0 1 0 4 0a2 2 0 1 0 -4 0", fill: true }] },
        "bnk": { box: 16, paths: [{ d: "M4 3h8a2 2 0 0 1 2 2v6a2 2 0 0 1 -2 2h-8a2 2 0 0 1 -2 -2v-6a2 2 0 0 1 2 -2z", stroke: 1.5 }, { d: "M5 6.5h6M5 9.5h4", stroke: 1.5 }] },
        "search": { box: 16, paths: [{ d: "M2.5 7a4.5 4.5 0 1 0 9 0a4.5 4.5 0 1 0 -9 0", stroke: 1.5 }, { d: "M10.5 10.5L14 14", stroke: 1.5 }] },
        "reveal": { box: 16, paths: [{ d: "M12.5 9.5v4h-10v-10h4", stroke: 1.5 }, { d: "M9 2.5h4.5V7M13.5 2.5L7.5 8.5", stroke: 1.5 }] },
        "remove": { box: 16, paths: [{ d: "M4 4l8 8M12 4l-8 8", stroke: 1.6 }] },
        "lock": { box: 16, paths: [{ d: "M4.5 7h7a1 1 0 0 1 1 1v4.5a1 1 0 0 1 -1 1h-7a1 1 0 0 1 -1 -1v-4.5a1 1 0 0 1 1 -1z", fill: true }, { d: "M5.5 7V5a2.5 2.5 0 0 1 5 0v2", stroke: 1.5 }] },
        "unlock": { box: 16, paths: [{ d: "M4.5 7h7a1 1 0 0 1 1 1v4.5a1 1 0 0 1 -1 1h-7a1 1 0 0 1 -1 -1v-4.5a1 1 0 0 1 1 -1z", fill: true }, { d: "M5.5 7V5a2.5 2.5 0 0 1 4.8 -1", stroke: 1.5 }] },
        "plus": { box: 16, paths: [{ d: "M8 4v8M4 8h8", stroke: 1.5 }] },
        "minus": { box: 16, paths: [{ d: "M4 8h8", stroke: 1.5 }] },
        "arrow": { box: 16, paths: [{ d: "M2.5 8h11M10 4.5L13.5 8L10 11.5", stroke: 1.5 }] },
        "list": { box: 15, paths: [{ d: "M1 2h13v2.5H1zM1 6.25h13v2.5H1zM1 10.5h13v2.5H1z", fill: true }] },
        "cards": { box: 15, paths: [{ d: "M1 1h5v5H1zM9 1h5v5H9zM1 9h5v5H1zM9 9h5v5H9z", fill: true }] },
        "more": { box: 17, paths: [{ d: "M0 8.5a2 2 0 1 0 4 0a2 2 0 1 0 -4 0M6.5 8.5a2 2 0 1 0 4 0a2 2 0 1 0 -4 0M13 8.5a2 2 0 1 0 4 0a2 2 0 1 0 -4 0", fill: true }] },
        "infinity": { box: 16, paths: [{ d: "M8 8C6.9 6.5 5.8 5 4.5 5a3 3 0 0 0 0 6c1.3 0 2.4-1.5 3.5-3s2.2-3 3.5-3a3 3 0 0 1 0 6c-1.3 0-2.4-1.5-3.5-3z", stroke: 1.5 }] }
    })

    implicitWidth: 16
    implicitHeight: 16

    Shape {
        width: icon.spec.box
        height: icon.spec.box
        scale: Math.min(icon.width, icon.height) / icon.spec.box
        transformOrigin: Item.TopLeft
        preferredRendererType: Shape.CurveRenderer

        ShapePath {
            id: firstPath
            readonly property var part: icon.spec.paths.length > 0 ? icon.spec.paths[0] : null
            fillColor: part && part.fill ? icon.color : "transparent"
            strokeColor: part && part.stroke ? icon.color : "transparent"
            strokeWidth: part && part.stroke ? part.stroke : 0
            capStyle: ShapePath.RoundCap
            joinStyle: ShapePath.RoundJoin
            PathSvg { path: firstPath.part ? firstPath.part.d : "" }
        }
        ShapePath {
            id: secondPath
            readonly property var part: icon.spec.paths.length > 1 ? icon.spec.paths[1] : null
            fillColor: part && part.fill ? icon.color : "transparent"
            strokeColor: part && part.stroke ? icon.color : "transparent"
            strokeWidth: part && part.stroke ? part.stroke : 0
            capStyle: ShapePath.RoundCap
            joinStyle: ShapePath.RoundJoin
            PathSvg { path: secondPath.part ? secondPath.part.d : "" }
        }
    }
}
