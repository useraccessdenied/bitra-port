#!/bin/sh
# Phone-side experiment (RAM-boot test image + /etc/modprobe.d blacklist of mhi_pci_generic), as root:
#   (identity switch only with MODEM_TRY_IDENTITY=1; default: DMA domain + DT MSI mapping) load the modem modules once,
#   log the MHI/SMMU messages. See docs/39 (SMMU translation fault on the modem's MSI write to 0x64100000). Output: /tmp/modem-try.log
exec > /tmp/modem-try.log 2>&1
set -x
cd /usr/local/share/bitra-modem
mount -t debugfs none /sys/kernel/debug 2>/dev/null
G=$(basename $(readlink /sys/bus/pci/devices/0002:01:00.0/iommu_group)); echo "group $G $(cat /sys/kernel/iommu_groups/$G/type)"
if [ "$MODEM_TRY_IDENTITY" = 1 ]; then
echo 0002:00:00.0 > /sys/bus/pci/drivers/pcieport/unbind
echo identity > /sys/kernel/iommu_groups/$G/type
echo 0002:00:00.0 > /sys/bus/pci/drivers/pcieport/bind
fi
insmod gnss.ko; insmod wwan.ko; insmod mhi_wwan_ctrl.ko
dmesg -C
echo "file drivers/bus/mhi/* +p" > /sys/kernel/debug/dynamic_debug/control
M=/sys/bus/spmi/devices/0-08
cat $M/status
[ "$MODEM_TRY_STATUS" != 0 ] && echo 1 > $M/ap2mdm_status
sleep 1; cat $M/status
sync; insmod mhi_pci_generic.ko
sleep 20
cat $M/status
dmesg | cut -c1-190 | tail -50
grep -i "0002:01:00.0" /proc/interrupts; ls /dev | grep -i -E "wwan|firehose"; ls /sys/bus/mhi/devices
echo DONE
# serve the modem's image requests (retry while the SAHARA channel start completes)
for i in $(seq 1 20); do
  python3 /usr/local/share/bitra-modem/modem-sahara.py --dev /dev/wwan0firehose0 >> /tmp/sahara.out 2>&1 && break
  sleep 3
done
echo SAHARA-END >> /tmp/sahara.out
