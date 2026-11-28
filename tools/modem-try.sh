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
echo 1 > /sys/kernel/tracing/events/qrtr/enable
cat /sys/kernel/tracing/trace_pipe > /tmp/qrtr.trace 2>&1 &
rc-service modemmanager stop >/dev/null 2>&1
qrtr-cfg 1
nohup python3 /usr/local/share/bitra-modem/modem-rmtfs-probe.py --tftp --seconds 600 > /tmp/probe.out 2>&1 &
true
# QMI over QRTR (node 3 = the modem's MPSS) as soon as its services appear
( for i in $(seq 1 3000); do qrtr-lookup 2>/dev/null | grep -q "Device Management" && break; sleep 0.1; done
  date; sleep 5
  for q in --dms-get-ids --dms-get-operating-mode --uim-get-card-status; do echo "== $q"; timeout 20 qmicli -d qrtr://3 $q 2>&1 | head -25; done
  echo "== set online"; date; timeout 30 qmicli -d qrtr://3 --dms-set-operating-mode=online 2>&1 | head -5
  for i in 1 2 3 4 5 6 7 8 9 10 11 12; do sleep 5; date +%T; timeout 10 qmicli -d qrtr://3 --nas-get-serving-system 2>&1 | grep -E "Registration|CS:|PS:|Selected network|MCC|MNC|description|\[0\]|error"; timeout 10 qmicli -d qrtr://3 --nas-get-signal-strength 2>&1 | grep -E "Network|error" | head -2; done ) > /tmp/qmi.out 2>&1 &
( prev=; for i in $(seq 1 600); do cur=$(qrtr-lookup 2>&1); [ "$cur" != "$prev" ] && { echo "== $(date +%T)"; echo "$cur"; prev="$cur"; }; sleep 0.5; done ) > /tmp/qrtr.out 2>&1 &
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
# serve the modem's image requests (retry while the SAHARA channel start completes). The loop ends when the modem leaves SBL (channel gone, exit 0).
(
for i in $(seq 1 20); do
  python3 /usr/local/share/bitra-modem/modem-sahara.py --images /var/lib/bitra-modem/images --dev /dev/wwan0firehose0 >> /tmp/sahara.out 2>&1 && break
  sleep 3
done
echo SAHARA-END >> /tmp/sahara.out
) &
# mission mode: the SAHARA port goes away and the EFS channel (MHI 10/11) appears as the next firehose port: EFS-sync server (Sahara memory-debug; saves
# files under /var/lib/bitra-modem/sync, never a partition)
(
for i in $(seq 1 3000); do dmesg | grep -q "Processing Mission Mode" && break; sleep 0.2; done
sleep 1
for i in $(seq 1 100); do [ -c /dev/wwan0firehose0 ] && break; sleep 0.2; done
ls -la /dev/wwan* > /tmp/efs.out 2>&1
python3 /usr/local/share/bitra-modem/modem-sahara.py --efs --dev /dev/wwan0firehose0 >> /tmp/efs.out 2>&1
) &
