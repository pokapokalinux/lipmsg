from __future__ import annotations

import gi

gi.require_version("Gtk", "4.0")
gi.require_version("Gdk", "4.0")
from gi.repository import Gdk, Gtk


CSS_DATA = """
.ipmsg-header-bar {
    padding: 4px 6px;
}
.ipmsg-section-label {
    font-weight: bold;
}
.ipmsg-status-label {
    opacity: 0.85;
}
.ipmsg-message-view {
    padding: 8px;
}
.ipmsg-seal-banner {
    padding: 8px 10px;
    border-radius: 6px;
    background-color: alpha(@warning_bg_color, 0.25);
}
.ipmsg-history-header {
    padding: 6px 10px;
    border-top-left-radius: 6px;
    border-top-right-radius: 6px;
    background-color: alpha(@theme_fg_color, 0.08);
    border: 1px solid alpha(@theme_fg_color, 0.16);
    border-bottom: none;
}
.ipmsg-history-row {
    padding: 5px 10px;
}
.ipmsg-history-unread label {
    font-weight: bold;
}
.ipmsg-history-meta {
    padding: 6px 10px;
    border-radius: 6px;
    background-color: alpha(@theme_fg_color, 0.06);
}
.ipmsg-badge-recv {
    color: @accent_color;
    font-weight: bold;
}
.ipmsg-badge-sent {
    color: @success_color;
    font-weight: bold;
}
"""


def apply_app_css() -> None:
    display = Gdk.Display.get_default()
    if display is None:
        return
    provider = Gtk.CssProvider()
    provider.load_from_data(CSS_DATA.encode("utf-8"))
    Gtk.StyleContext.add_provider_for_display(
        display,
        provider,
        Gtk.STYLE_PROVIDER_PRIORITY_APPLICATION,
    )
