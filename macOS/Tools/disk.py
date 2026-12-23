"""Finder layout for dmgbuild. All build inputs live in the staging folder."""
import os
root = defines["root"]
format = "UDZO"
filesystem = "HFS+"
files = [os.path.join(root, "release", "VERO.app")]
symlinks = {"Applications": "/Applications"}
icon_locations = {"VERO.app": (155, 172), "Applications": (445, 172)}
background = os.path.join(root, "installer.png")
icon = os.path.join(root, "VERO.icns")
window_rect = ((200, 160), (600, 350))
default_view = "icon-view"
icon_size = 104
text_size = 13
show_icon_preview = False
show_status_bar = False
show_tab_view = False
show_toolbar = False
show_pathbar = False
show_sidebar = False
