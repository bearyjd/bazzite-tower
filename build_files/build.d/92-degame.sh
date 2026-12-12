#!/usr/bin/env bash
# 92-degame.sh — this laptop is a development machine; drop the base image's
# game software. The files stay in the base layers, so this does not shrink the
# download: it removes the apps, their launchers and their autostart entry.
#
# Kept on purpose: waydroid (Android development), input-remapper/OpenRazer/
# OpenRGB (peripherals), the Deck KDE presets (desktop look), and this repo's
# XR glasses udev rules.
set -euo pipefail

# ScopeBuddy is here because it requires gamescope. --no-autoremove keeps the
# transaction to exactly these, rather than whatever dnf considers orphaned.
dnf remove -y --no-autoremove \
    steam \
    lutris \
    terra-gamescope \
    terra-gamescope-libs \
    ScopeBuddy \
    terra-mangohud \
    vkBasalt \
    umu-launcher \
    umu-wrapper

# Owned by no package, so removing steam leaves them behind.
rm -f /etc/skel/.config/autostart/steam.desktop \
    /usr/share/applications/bazzite-steam-bpm.desktop

# The base also pins both apps to the taskbar and app-menu favorites of every
# new user. Drop only those entries; sed fails the build if a file moves.
plasma=/usr/share/plasma
sed -i -E '/"applications:(steam|net\.lutris\.Lutris)\.desktop",/d' \
    "${plasma}/layout-templates/org.kde.plasma.desktop.defaultPanel/contents/layout.js" \
    "${plasma}/shells/org.kde.plasma.desktop/contents/updates/bazzite-pins.js"
sed -i -E 's/(steam|net\.lutris\.Lutris)\.desktop;//g' \
    /usr/share/kde-settings/kde-profile/default/xdg/kicker-extra-favoritesrc
