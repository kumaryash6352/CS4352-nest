#!/bin/sh
set -eu
sudo touch /etc/cloud/cloud-init.disabled
sudo cp -n /etc/fstab /etc/fstab.nest-original
sudo sed -i '\|/boot/efi|s/defaults/defaults,nofail/; s/,x-systemd.growfs//' /etc/fstab
sudo systemctl disable apt-daily.timer apt-daily-upgrade.timer
