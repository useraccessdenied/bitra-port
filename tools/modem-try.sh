#!/bin/sh
# Phone-side experiment (RAM-boot test image + /etc/modprobe.d blacklist of mhi_pci_generic), as root:
#   put the modem's IOMMU group in identity (bypass) mode BEFORE the MHI driver ever probes the modem, load the modem modules once,
#   log the MHI/SMMU messages. See docs/39 (SMMU translation fault on the modem's MSI write to 0x64100000). Output: /tmp/modem-try.log
exec > /tmp/modem-try.log 2>&1
set -x
cd /usr/local/share/bitra-modem
mount -t debugfs none /sys/kernel/debug 2>/dev/null
G=$(basename $(readlink /sys/bus/pci/devices/0002:01:00.0/iommu_group)); echo "group $G $(cat /sys/kernel/iommu_groups/$G/type)"
echo 0002:00:00.0 > /sys/bus/pci/drivers/pcieport/unbind
echo identity > /sys/kernel/iommu_groups/$G/type; cat /sys/kernel/iommu_groups/$G/type
echo 0002:00:00.0 > /sys/bus/pci/drivers/pcieport/bind
insmod gnss.ko; insmod wwan.ko; insmod mhi_wwan_ctrl.ko
dmesg -C
echo "file drivers/bus/mhi/* +p" > /sys/kernel/debug/dynamic_debug/control
insmod mhi_pci_generic.ko
sleep 20
dmesg | cut -c1-190 | tail -50
ls /dev | grep -i -E "wwan|firehose"; ls /sys/bus/mhi/devices
echo DONE
