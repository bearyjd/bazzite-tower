#!/usr/bin/env bash
# 92-degame.sh — this laptop is a development machine; drop the base image's
# game software. The files stay in the base layers, so this does not shrink the
# download: it removes the apps, their launchers and their autostart entry.
#
# Kept on purpose: waydroid (Android development), input-remapper/OpenRazer/
# OpenRGB (peripherals), the Deck KDE presets (desktop look), and this repo's
# XR glasses udev rules.
set -euo pipefail

# ScopeBuddy is here because it requires gamescope.
packages=(steam lutris terra-gamescope terra-gamescope-libs ScopeBuddy
    terra-mangohud vkBasalt umu-launcher umu-wrapper)

# --no-autoremove stops dnf taking orphans, but it still takes anything that
# requires a listed package. A new base can add such a package, so fail on any
# removal that is not listed above. NAME.ARCH: one arch of a multilib pair
# must not hide behind the other.
before=$(rpm -qa --qf '%{NAME}.%{ARCH}\n' | sort)
dnf remove -y --no-autoremove "${packages[@]}"
after=$(rpm -qa --qf '%{NAME}.%{ARCH}\n' | sort)
unlisted=$(comm -23 <(printf '%s\n' "${before}") <(printf '%s\n' "${after}") |
    sed 's/\.[^.]*$//' | grep -vxF -f <(printf '%s\n' "${packages[@]}") || true)
if [[ -n "${unlisted}" ]]; then
    printf 'ERROR: removing game software also removed unlisted packages:\n%s\n' "${unlisted}" >&2
    exit 1
fi

# Owned by no package, so removing steam leaves them behind.
rm -f /etc/skel/.config/autostart/steam.desktop \
    /usr/share/applications/bazzite-steam-bpm.desktop \
    /usr/bin/bazzite-steam \
    /usr/bin/bazzite-steam-bpm \
    /usr/bin/bazzite-steam-firstrun

# Older bases ship a default flatpak list naming the game overlays' Vulkan layers
# and ProtonUp-Qt, which only manages Steam and Lutris compatibility tools. Bazzite
# 45.20261216 no longer ships the file, so edit it only where it exists.
flatpak_list=/usr/share/ublue-os/bazzite/flatpak/install
if [[ -f "${flatpak_list}" ]]; then
    sed -i -E -e '/^org\.freedesktop\.Platform\.VulkanLayer\.(MangoHud|vkBasalt)\/\//d' \
        -e '/^net\.davidotek\.pupgui2$/d' \
        "${flatpak_list}"
fi

# The base also pins both apps to the taskbar and app-menu favorites of every
# new user. Drop only those entries. sed fails the build if a file is missing,
# not if its format changes; tests/smoke.sh checks that the pins are gone.
plasma=/usr/share/plasma
sed -i -E '/"applications:(steam|net\.lutris\.Lutris)\.desktop",/d' \
    "${plasma}/layout-templates/org.kde.plasma.desktop.defaultPanel/contents/layout.js" \
    "${plasma}/shells/org.kde.plasma.desktop/contents/updates/bazzite-pins.js"
sed -i -E 's/(steam|net\.lutris\.Lutris)\.desktop;//g' \
    /usr/share/kde-settings/kde-profile/default/xdg/kicker-extra-favoritesrc
