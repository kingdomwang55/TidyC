"""Terminal theme and layout shared by all four views."""
from textual.css.styles import Styles


def apply_theme(app):
    # Keep native colors on older Textual versions and respect an explicit theme.
    if not hasattr(app, "register_theme") or app.theme != "textual-dark":
        return
    from textual.theme import Theme
    app.register_theme(Theme(
        name="tidyc", primary="#1865C9", secondary="#4074A8", accent="#80BAFF",
        background="#10141B", surface="#181E27", panel="#242D39", foreground="#F1F5FA",
        success="#64D6A0", warning="#FFC268", error="#FF8D8D",
    ))
    app.theme = "tidyc"


APP_CSS = """
Screen { layout: vertical; }
TabbedContent, ContentSwitcher, TabPane { height: 1fr; }
TabPane { padding: 0; }
Tabs { height: 2; }
Tabs #tabs-list { min-height: 1; }
#history-tab, #cleanup-tab, #doctor-tab, #large-tab { overflow-y: auto; }
#toolbar { background: $surface; height: 3; layout: horizontal; }
#toolbar HeaderIcon { width: 4; height: 100%; color: $text; }
#toolbar HeaderTitle { dock: none; width: 8; height: 100%; text-style: bold; content-align: left middle; }
#toolbar HeaderClock { height: 100%; background: $surface; color: $text-muted; }
#toolbar #language { width: 15; height: 100%; background: $surface; }
#titlebar {
    width: 1fr;
    height: 100%;
    content-align: left middle;
}
#activity { width: 3; height: 100%; content-align: center middle; color: $accent; }
#activity.failed { color: $error; }
#activity.done { color: #83DDB6; }
Screen:light #activity { color: #0D497A; }
Screen:light #activity.done { color: #0B583A; }
Screen:light #activity.failed { color: #90152C; }
Tab { height: 1; padding: 0 2; color: $text-muted; }
Tab.-active { color: $text; text-style: bold; }
Tab:hover { background: $boost; }
#shortcuts { height: 1; dock: bottom; background: $surface; padding: 0 1; color: $text-muted; }

#metrics { height: 3; padding: 0 2; }
#capacity, #summary { height: 100%; width: 1fr; content-align: left middle; }
#summary { content-align: right middle; }
#main, #doctor-main, #large-main { height: 1fr; min-height: 6; padding: 0 1; }
#actions, #doctor-findings, #large-results { width: 3fr; height: 100%; }
#details, #doctor-details, #large-details {
    width: 2fr;
    height: 100%;
    overflow-y: auto;
    background: $surface;
    padding: 1 2;
    margin-left: 1;
}
Details { scrollbar-size: 1 1; }
DataTable { background: $surface; scrollbar-size: 1 1; }
DataTable > .datatable--header { color: $text; background: $panel; text-style: bold; }
DataTable > .datatable--fixed { background: $surface; }
DataTable > .datatable--cursor, DataTable > .datatable--fixed-cursor {
    background: $primary 30%;
    color: $text;
}
DataTable:focus > .datatable--cursor, DataTable:focus > .datatable--fixed-cursor {
    background: $primary;
    color: white;
    text-style: bold;
}
DataTable > .datatable--hover { background: $primary 15%; }

#guide { height: 1; margin: 1 0; padding: 0 1; }
#tip { width: 1fr; height: 1; content-align: left middle; }
#receipt { width: 15; height: 1; }
#receipt:disabled { background: transparent; color: $text-muted; opacity: 100%; text-opacity: 100%; }
Screen.tiny #guide { padding: 0; }
Screen.tiny #receipt { width: 8; }
#buttons, #history-buttons, #large-buttons, #doctor-buttons {
    layout: grid;
    height: 3;
    grid-size: 6 1;
    grid-gutter: 0 1;
    margin: 0 1 1 1;
}
#buttons { grid-columns: 1fr 1fr 1fr 1fr 1fr 1fr; }
#history-buttons { grid-size: 5 1; margin: 1; }
#large-buttons { grid-size: 2 1; }
#doctor-buttons { grid-size: 3 1; }
Control {
    width: 1fr; min-width: 0; height: 3; border: none; padding: 0;
    background: $panel; color: $text; text-style: none;
}
Control:enabled:hover, #toolbar #language:hover { background: $primary 24%; border: none; }
Control.-primary { background: $primary; color: white; text-style: bold; border: none; }
Control.-primary:enabled:hover { background: $primary-darken-1; border: none; }
#btn_select:enabled { background: $primary 24%; text-style: bold; }
#btn_select:enabled:hover { background: $primary 35%; }
Control.-error { color: #FFA5A5; background: $panel; text-style: bold; border: none; }
Control.-error:enabled:hover { background: $error 15%; border: none; }
Control:focus { text-style: bold underline; }
Control:disabled { color: $text-muted; background: $surface; text-style: none; text-opacity: 80%; border: none; }
Screen.motion Control:enabled:hover { transition: background 90ms out_cubic; }
Screen.motion Tab { transition: color 90ms out_cubic; }

#large-status, #doctor-summary { height: 3; padding: 0 2; content-align: left middle; overflow-y: auto; }
#history-status { height: 3; padding: 0 1; overflow-y: auto; }
#history-data, #history-growth { min-height: 2; }
#history-data { height: 2fr; }
#history-growth { height: 3fr; }
#history-caption { color: $text-muted; height: auto; padding: 0 1; }
#history-note { padding: 0 1; height: 3; }
#history-note.placeholder { height: 1fr; background: $surface; margin: 0 1 1 1; }
Details.placeholder { align: center middle; }
Details.placeholder Static { width: 100%; max-width: 64; text-align: center; }

Screen.narrow #main, Screen.narrow #doctor-main, Screen.narrow #large-main { layout: vertical; }
Screen.narrow #actions, Screen.narrow #doctor-findings, Screen.narrow #large-results { width: 100%; height: 3fr; }
Screen.narrow #details, Screen.narrow #doctor-details, Screen.narrow #large-details {
    width: 100%; height: 2fr; padding: 0 1; margin: 0;
}
Screen.narrow Tab { padding: 0 1; }
Screen.narrow #buttons { grid-size: 3 2; grid-columns: 1fr 1fr 1fr; height: 3; grid-rows: 1 1; grid-gutter: 1 1; margin: 0; }
Screen.narrow #metrics { height: 2; layout: vertical; padding: 0 1; }
Screen.narrow #capacity, Screen.narrow #summary { width: 100%; height: 1; content-align: left middle; }
Screen.narrow #toolbar, Screen.low #toolbar, Screen.low #metrics { height: 1; }
Screen.low #details, Screen.low #doctor-details, Screen.low #large-details { padding: 0 1; }
Screen.narrow #toolbar HeaderClock { display: none; }
Screen.narrow #toolbar HeaderTitle { width: 6; }
Screen.narrow #toolbar #language { width: 13; }
Screen.narrow Control, Screen.short Control { height: 1; }
Screen.narrow #guide, Screen.short #guide { margin: 0; }
Screen.narrow #history-caption, Screen.short #history-caption { height: 1; }
Screen.narrow #history-buttons, Screen.narrow #doctor-buttons, Screen.narrow #large-buttons,
Screen.short #buttons, Screen.short #history-buttons, Screen.short #doctor-buttons, Screen.short #large-buttons {
    height: 1; margin: 0 1;
}
Screen.short #history-status, Screen.short #large-status, Screen.short #doctor-summary { height: 2; }
Screen.narrow.short #buttons { height: 2; grid-gutter: 0 1; margin: 0; }
Screen.tiny #main, Screen.tiny #doctor-main, Screen.tiny #large-main { padding: 0; }
Screen.tiny #toolbar HeaderTitle { display: none; }
Screen.tiny #toolbar #language { width: 9; }
Screen.tiny #toolbar HeaderIcon { width: 4; }
Screen.tiny #history-buttons { grid-gutter: 0; margin: 0; }

Sheet { align: center middle; }
.sheet {
    width: 72; max-width: 100%; height: 21; max-height: 100%;
    padding: 1 2; background: $surface; border: round $panel;
}
.sheet-title { text-style: bold; height: auto; margin-bottom: 1; }
#review { height: 1fr; scrollbar-size: 1 1; background: $surface; overflow-x: hidden; }
ReviewList > .review--header { background: $panel; color: $text; text-style: bold; }
ReviewList > .review--hover { background: $primary 15%; }
ReviewList > .review--cursor { background: $primary 30%; color: $text; }
ReviewList:focus > .review--cursor { background: $primary; color: white; text-style: bold; }
#scope { height: 3; margin-top: 1; scrollbar-size: 1 1; }
#consequence { height: auto; margin-bottom: 1; }
.decisions { layout: grid; grid-size: 2 1; height: 3; grid-gutter: 0 2; }
#cancel:focus, #back:focus { background: $primary; color: white; text-style: bold; }
#execute { color: #FFA5A5; text-style: bold; }
Screen:light Control.-error:enabled, Sheet:light #execute { color: #84132A; }
#execute:focus, #execute:hover { background: $error 12%; text-style: bold underline; }
#receipt-body { height: 1fr; margin-bottom: 1; }
Sheet.tight .sheet { padding: 0 1; }
Sheet.tight .decisions, Sheet.tight Control { height: 1; }
Sheet.tight .sheet-title, Sheet.tight #scope, Sheet.tight #consequence { margin: 0; }
Sheet.tight #scope { height: 2; }
Sheet.tight #review { min-height: 2; }
"""

# These properties are optional on older Textual releases.
if hasattr(Styles(), "text_wrap"):
    APP_CSS += """
    #titlebar, #tip, #capacity, #summary { text-wrap: nowrap; text-overflow: ellipsis; }
    """
if hasattr(Styles(), "background_tint"):
    APP_CSS += """
    Details:focus { background-tint: $primary 10%; }
    DataTable:focus { background-tint: transparent; }
    """
else:
    APP_CSS += "Details:focus { background: $panel; }"
