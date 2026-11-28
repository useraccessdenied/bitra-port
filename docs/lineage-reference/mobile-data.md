# Mobile data on stock LineageOS A16 (bitra, SDX55M over MHI): trace analysis and the mainline recipe

Static analysis only (no phone access). Capture window 17:54:50-17:59:50 (2026-11-28), files in
`scratchpad/dat/`. Decoders (stdlib Python, run with `-I`):

- `scratchpad/tools/qmidec.py`: QMI-over-QRTR decoder for `strace -x` (QRTR control packets plus QMI header/TLVs, service from the QRTR lookups)
- `scratchpad/tools/qmitimeline.py`: names and decoded TLVs for WDS/QOS
- `scratchpad/tools/nldec.py`: rtnetlink request decoder (RTM_NEWLINK incl. vendor rmnet attributes, NEWADDR/route/rule)

Outputs:

- `scratchpad/reports/qmi_raw.txt`: all QMI messages, 1210 lines
- `scratchpad/reports/qmi_timeline.txt`: annotated WDS/QOS timeline, 496 lines
- `scratchpad/reports/nl_raw.txt`: netlink requests

(All under `/tmp/claude-1000/-var-home-kapil-projects-bitra/d7d8a6b4-d27e-459d-8ca0-90ca78a1aea5/scratchpad/`.)

## 0. What actually happened in the window (correcting the brief)

- The toggles were **mobile-data toggles** (`DNC-0 onDataEnabledChanged`). There were three OFF/ON cycles, and the session ended with data OFF:
  - OFF 17:55:13
  - ON 17:55:30
  - OFF 17:55:42
  - ON 17:55:48
  - OFF 17:55:56
  - ON 17:56:06
  - OFF 17:56:32
- Wi-Fi was also switched: off at 17:55:22 and on at 17:56:33. Wi-Fi was connected and validated at 17:55:13, and it is back on in `after/`.
- **"No data pack" does NOT cause a network rejection.** Every SETUP_DATA_CALL succeeded:
  - cause NONE
  - IPv4 `100.x.x.x`, gateway `.62`
  - DNS `x.x.x.x`/`.174`
  - IPv6 `2401:4900:xxxx::/64`, DNS `2401:4900:xxxx::`/`::7b0`
  - MTU 1500
  - Android's NetworkMonitor then failed validation (`isSuccessful()=false isPortal()=false`, `[107 CELLULAR] validation failed`). Traffic is black-holed by the operator: there is no portal redirect and no WDS reject. The browser test therefore says nothing about the data path. For mainline, "bearer up + addresses" is the success criterion; real throughput needs a SIM with a pack.
- Every teardown is a normal client end:
  - `PktSrvStatus` DISCONNECTED, `call_end_reason=2` (CLIENT_END), verbose type 3 (call-manager) reason 2000 (CM CLIENT_END)
  - caused by `onTearDown: reason=DATA_DISABLED`
  - The IMS PDN (rmnet_data1) stays up across data OFF (`Data allowed reason: RESTRICTED_REQUEST`).

## 1. Interface architecture

```
PCIe -> MHI ch100 (UL) / ch101 (DL) "IP_HW0", event rings 7/8 (hw-ev, 1024/2048), MRU 0x8000
     -> vendor mhi_netdev "rmnet_mhi0" (alias rmnet_mhi_0306_02.01.00_0, ARPHRD 519 rawip, MTU 65535)
        -> vendor rmnet (QMAP, rx deaggregation, csum offload, DFC multiqueue: 31 tx queues per child)
           rmnet_data0..5   = forward muxes, rmnet_dataN = mux_id N+1 (6 "static_fwd_links")
           r_rmnet_data0..3 = reverse (iWLAN) muxes (4 "static_rev_links")
rmnet_ipa0 (SM8250 internal IPA WAN driver): DOWN, 0 bytes -> unused
```

- **Channel in use: IP_HW0 100/101 only.**
  - The MHI ipc log shows TREs on ch 100, the doorbell-mode switch on ch 100 ("DB_MODE chan 100"), and DL completions.
  - The mhi_netdev ipc log shows 543 `mhi_netdev_xmit` calls, which equals `rmnet_mhi0` TX packets (543) in `after/net_dev.txt`; `rmnet_mhi0` RX is 71 packets / 9603 B.
  - **There is no IP_SW0 (46/47) in the SDX55 config at all.** "HW" means the modem-side IPA; the AP side is a plain MHI netdev.
- Other channels active in the window:
  - 20/21 IPCR: QRTR, all QMI
  - 10/11 EFS: the `ks` EFS sync
  - 109/110 RMNET_CTL: a few packets, consistent with DFC/powersave QMAP commands, `kfc_qmap=1` (see below)
  - QMI0 channels 14/15 carried **nothing**. The stock stack never uses the QMUX channel; all QMI goes over QRTR node 3.
- Vendor DT `kona-mhi.dtsi` also defines these channels. They are unused for normal data or disabled:
  - IP_HW_ADPL 102
  - IP_HW_QDSS 103
  - IP_HW0_RSC 104 (RSC child; `rsc=0`/`rsb=0` in netmgr_config, Oplus disabled it "for ipa crash issue")
  - IP_HW_MHIP_0/1 105-108 (IPA "MHI-prime" tethering offload; `ipa_mpm` only starts/stops them on link PM transitions)
- **Interfaces at capture (after):**

| netdev | mux | role | MTU | state |
|---|---|---|---|---|
| rmnet_mhi0 | - | MHI real dev | 65535 | UP |
| rmnet_data0 | 1 | up, link-local only, own table `rmnet_data0` + fwmark rule `0xd0001`; no RIL data call -> modem-internal/OEM network (netmgrd `addInterfaceToOemNetwork`) | 1500 | UP |
| rmnet_data1 | 2 | **IMS PDN** (APN `ims`, IPv6 only, `2401:4900:xxxx::/64`, P-CSCF `2401:4900:xxxx::`, `...:810c::3`, netId 102) | 1280 | UP |
| rmnet_data2 / rmnet_data3 | 3 / 4 | **internet** (`airtelgprs.com`, IPv4v6); alternates between mux 3 and 4 on each data ON | 1500 | down at the end |
| rmnet_data4/5 | 5/6 | spare | 1500 | down |
| r_rmnet_data0 | ? | reverse rmnet for iWLAN/ePDG (modem IPsec over the AP's Wi-Fi): `255.0.1.0`, `fd95:d1e:12::`, rules `iif r_rmnet_data0 lookup wlan0`, netmgrd `setForwardingBetweenInterfaces(r_rmnet_data0, wlan0/dummy0)` on every Wi-Fi change | 3000 | UP |
| r_rmnet_data1..3 | ? | spare reverse links | 1500 | down |

  - The mux mapping is proven by the trace: Bind Mux Data Port mux 4 led to RIL `ifname=rmnet_data3` (17:55:30, 17:56:06), and mux 3 led to `rmnet_data2` (17:55:48).
  - Reverse mux ids were not captured (links were created at boot).
- **Data format (from `vendor/etc/data/netmgr_config.xml`, target `fusion_sda865_sdx55`).** The boot-time WDA exchange happened before the capture, so these are config values, not trace values:
  - `wda_data_format_enabled=1`
  - DL and UL aggregation protocol **9 = QMAPv5** (checksum offload v5)
  - DL aggregation 31 packets / **31668 bytes**
  - UL aggregation 32 packets / 16384 bytes / 1 ms, features 1
  - GRO/GSO on, `max_mtu 9216`
  - `kfc_mode=4`, **`kfc_qmap=1`**: DFC flow control in QMAP mode (QMAP commands over RMNET_CTL), plus WDA powersave
  - `single_qmux_ch rmnet_mhi0/MHICTL0` with `use_qmuxd=0`, i.e. QMI over QRTR
  - `mhip=1`, `rmnet_perf=3`, `rmnet_shs=1`, `low_latency_filters=1`, `qos_via_idl=1`, `tcp_mtu_probing=1`
  - getprop also has `persist.data.df.agg.dl_pkt=10`/`dl_size=4096`, a legacy default not used by this target.
- **IPA/ipacm:**
  - IPA is not in the data path. `rmnet_ipa0` is DOWN with 0 bytes.
  - ipacm only reacts to WAN up/down on `rmnet_data2/3` and `wlan0`. It issues IPA ioctls (magic 0xCF):
    - QUERY_INTF (16), QUERY_INTF_TX/RX_PROPS (17/18), GET_HDR (19), QUERY_INTF_EXT_PROPS (32)
    - ADD_RT_RULE (2) on call up; DEL_RT_RULE (3) on call down
  - Those rules are IPA routing/header rules for **tethering/offload** (USB/Wi-Fi hotspot through the MHI-prime channels), not for local traffic.
  - The ipc_ipa log is only `ipa_mpm` MHIP channel start/stop around MHI M0/M3 and clock votes.
  - **Not having IPA on mainline costs only hardware tethering offload.** Local data, and tethering in software via NAT, work without it.

## 2. QMI sequence (decoded; see `reports/qmi_timeline.txt` for everything)

QRTR addressing: the modem is node 3. The services seen in this window:

- WDS(1) at port 0x3f
- QOS(4) at port 0x40
- NAS(3) at 0x3a: 0x43 cell location info, 0x44 PLMN name "airtel"
- DSD(0x2a) at 0x48: 0x26 system status, which lists APNs `airtelgprs.com` and `ims`, RAT LTE
- unidentified services at 0x49, 0x55, 0x2c (qcrild)

Clients look the service up with QRTR `NEW_LOOKUP {svc, instance 0}` at control port 0xfffffffe and get `NEW_SERVER {svc 1, ver 1, inst 0, node 3, port 0x3f}`. **One QRTR socket = one QMI client**, and the call lives as long as the socket.

WDA/DFS/WDA-powersave set-up was not in the window (done once by netmgrd/the kernel DFC client at boot).

### One data-ON (17:55:30, identical at 17:55:48 and 17:56:06)

```
17:55:30.335 RILJ > SETUP_DATA_CALL Internet APN=airtelgprs.com IPV4V6 types supl|hipri|default, profile 1961
qcrild (profile mgmt client)
  .346 WDS GetProfileList 3GPP -> idx 1, 2 "profile2", 3, 4 "qdp_profile_ia"
         (apn_type_mask 1=0x31 default|supl|hipri, 2=0x02 ims, 3=0x200 emergency, 4=0x115 default|mms|supl|ia)
  .429 WDS CreateProfile type=1, apn="airtelgprs.com", apn_type_mask=0x31 -> idx 103   (temporary; deleted at data-off, 102..105 seen)
  .441 WDS SetDefaultProfileNum type=0(3GPP) family=0 idx=1
netmgrd (port probe on one client fd24)
  .528 WDS BindSubscription 1 (primary)
  .539 WDS 0xFFF2 "route lookup" ipfam 4 and 6, call_type 1, apn_type_mask 0x31 -> OK (tech 0x8880)
  .584 for mux 3,4,5: BindMuxDataPort ep=PCIE iface=4 mux=N; BindSubscription 1; SetIpFamily 6; PktSrvStatus -> disconnected; SetIpFamily 4; PktSrvStatus -> disconnected
qcrild (one WDS client per IP family: fd125 = v4, fd128 = v6; plus a QOS client)
  .808 WDS BindMuxDataPort ep=PCIE(3) iface=4 mux=4        (both clients)
  .819 WDS BindSubscription 1                               (both)
  .902 QOS 0x002B BindMuxDataPort ep=PCIE/4 mux=4; QOS 0x002D bind subscription 1
  .922 WDS SetClientIpFamilyPref 4 (fd125) / 6 (fd128)
  .945 WDS StartNetwork v4: auth=0(none) ipfam=4 call_type=1(embedded) t39=0 t3D=1 t3E(apn_type_mask)=0x31   (NO APN, NO profile TLV)
  .950 WDS StartNetwork v6: same with ipfam=6
  .988 RSP OK pkt_data_handle 0xf08b2a20 (v4), .999 0xf0938eb0 (v6)
  .991 IND PktSrvStatus CONNECTED ipfam=4 tech=0x8880 bearer_id=106 xlat=0 ; 31.003 same ipfam=6
  .001 IND EventReport ext_bearer_tech 3GPP/LTE ; data_call_status=1 (activated)
netmgrd (separate v4/v6 clients fd216/fd219 bound to mux 4)
  31.025 WDS GetRuntimeSettings mask 0xa310 -> dns1 x.x.x.x dns2 x.x.x.x ipv4 100.x.x.x gw4 100.x.x.x mask 255.255.255.252 mtu 1500
  31.387 WDS GetRuntimeSettings (v6) -> ipv6 2401:4900:xxxx::/64 gw6 ...:9c2e:92c4:e138:6086/64 dns6 2401:4900:xxxx:: / ::7b0 mtu 1500
  31.036 QOS 0x0033 (query; two 0x40-byte bitmaps, no flows)
qcrild
  31.402 WDS GetRuntimeSettings (DNS/gw/mask; 0x800 = P-CSCF -> none for internet)
  31.689 extra clients: BindMuxDataPort mux 4, IndicationRegister (0x12,0x15,0x2f=1), 0xF3 (returns bearer 0x6a), EventReport dormancy, GetDormancyStatus
31.655 RILJ < SETUP_DATA_CALL OK ifname=rmnet_data3 100.x.x.x mtu 1500 (v6 address added ~150 ms later)
```

### Data-OFF (17:55:42; also 17:55:13, 17:55:56, 17:56:32)

```
RILJ > DEACTIVATE_DATA_CALL cid=1 reason NORMAL
qcrild WDS StopNetwork pkt_data_handle (v4 and v6 clients)
IND PktSrvStatus DISCONNECTED call_end_reason=2 verbose(type 3, reason 2000) for ipfam 4 and 6
IND 0x008C extended-ip-config changed mask 0x2000 (MTU)
qcrild re-binds its spare client (BindMuxDataPort mux N, SetIpFamily, PktSrvStatus) and DeleteProfile type=1 idx=103
netmgrd: netlink DELADDR 100.x.x.x, rmnet DFC FLOW_DEACTIVATE (bearer 106, v4 and v6), netmgr events to clients
```

### Notes on IDs and TLVs

- WDS: 0x0020 Start, 0x0021 Stop, 0x0022 PktSrvStatus, 0x002D GetRuntimeSettings, 0x004D SetIpFamily, 0x00A2 BindMuxDataPort, 0x00AF BindSubscription, 0x0027/0x0029 Create/DeleteProfile, 0x004A SetDefaultProfileNum, 0x0001 EventReport, 0x0003 IndicationRegister.
- Vendor or unknown messages:
  - 0xFFF2 route lookup
  - 0xF3, which returns bearer 0x6a
  - 0xF7/0xF8, a set/get pair sent by netmgrd on every WLAN QRTR server add/remove (Wi-Fi state, iWLAN-related; not needed)
- The StartNetwork TLVs 0x39/0x3D/0x3E are vendor extensions (0x3E matches the profile's `apn_type_mask` TLV 0xDD = 0x31). The modem selects the profile by APN type; with libqmi we will pass APN (0x14) / profile index (0x31) instead.
- Profile "type=1" in Create/DeleteProfile is literally the 3GPP2 enum value. qcrild uses it for its temporary Android-side profiles 101-105; `SetDefaultProfileNum` points 3GPP default at idx 1.
- **IP family:** dual-stack is done as **two independent WDS clients/calls (v4 + v6) bound to the same mux id**. That is exactly the libqmi/ModemManager model.
- **IPv6 address:** RIL/Android used SLAAC-style addresses (`...:4679:773c:ac62:500d`, `...:c0d1:e4fb:351f:6924`) learned from the kernel (netmgrd netlink events). The modem's runtime-settings IID differed on every query (`acb3...`, `38b9...`, `3cd0...`). For the IMS and old internet links, the link-local IID equals the global IID (token-style). On mainline, take prefix and gateway from runtime settings and let the kernel SLAAC on the rmnet link (RA comes from the modem's gateway `fe80::...`), or use the runtime address directly.

## 3. rmnet/netlink configuration by netmgrd

The links were created at boot. Static, using the counts from netmgr_config: `ip link add link rmnet_mhi0 name rmnet_dataN type rmnet mux_id N+1` with vendor flags. During calls netmgrd only:

- **On call up (rmnet_data3 at 17:55:31, rmnet_data2 at 17:55:49):**
  - a forked helper does `NEWADDR 100.x.x.x` on the interface
  - `RTM_NEWLINK link=rmnet_mhi0 name=rmnet_dataN kind=rmnet` with vendor attribute **IFLA_RMNET_DFC_QOS (3)** = `struct tcmsg {family=1 FLOW_ACTIVATE, pad1=106 (bearer id), ifindex=0x2 / 0xa (ip_type AF_INET / AF_INET6), handle=1 (mq index)}`. This registers the default flow of EPS bearer 106 with the vendor DFC (`qmi_rmnet_add_flow`, `drivers/soc/qcom/qmi_rmnet.c`).
  - netmgr events on its private netlink group (fd8: `NET_PLATFORM_UP`, MTU 1500, address)
  - netd binder calls: OEM network, routes, rules. iptables/routing go through netd, not visible as netlink here.
- **On call down:** `DELADDR`, then two `NEWLINK ... DFC_QOS FLOW_DEACTIVATE bearer 106 ip_type 2/10`, then a netmgr DOWN event.
- **Routing in `after/`:**
  - per-interface tables `rmnet_data0`, `rmnet_data1`, `r_rmnet_data0`, plus `*_local`
  - fwmark rules from netd (netId 0x66 = 102 = IMS on rmnet_data1)
  - IMS default route `via fe80::d1cf:bf9d:e9af:36f4 dev rmnet_data1 mtu 1280`
  - iWLAN rule `iif r_rmnet_data0 lookup wlan0/dummy0`
  - Nothing Qualcomm-specific is needed on mainline beyond a normal default route on the internet rmnet link.
- **Vendor vs mainline rmnet flags differ in bit layout.** Vendor: V5 ingress bit 5, egress bit 6, COALESCE bit 4, V3 bit 7. Mainline: V5 ingress bit 4, egress bit 5. Never copy raw flag words. Vendor-only attributes: `IFLA_RMNET_DFC_QOS` (3) and `IFLA_RMNET_UL_AGG_PARAMS` (4).

## 4. Data off/on and "no data pack"

- See section 0. Data OFF is a client StopNetwork (end reason CLIENT_END / CM 2000) followed by a profile delete.
- Data ON is profile create, StartNetwork v4+v6 on a free mux (it alternates 4, 3, 4), then runtime settings.
- Call set-up takes about 1.3 s from SETUP_DATA_CALL to response.
- The network accepted every PDN despite no data pack: no throttling (DSD/WDS show no reject) and no PCO. Mainline will see the same, so "bearer connected, DNS present, no traffic" is the expected state with this SIM.

## 5. Mainline recipe

### Kernel (fork `linux-mainline-bitra`)

1. **Rename ch 100/101 in the bitra table from `"IP_HW0_MBIM"` to `"IP_HW0"`.**
   - Today `mhi_foxconn_sdx55_channels` is shared with Foxconn (MBIM firmware), so ch 100/101 bind to `mhi_wwan_mbim`.
   - This firmware speaks QMAP (stock uses QMAPv5 on IP_HW0). With `IP_HW0`, `drivers/net/mhi_net.c` binds it as **`mhi_hwip0`** (ARPHRD_RAWIP, default MTU 16384, max 65535; RX buffers use the controller MRU, 32768 for bitra, which is ≥ the stock DL aggregate of 31668).
   - Give bitra its own channel table: copy `modem_qcom_v1` style, `MHI_CHANNEL_CONFIG_HW_UL/DL(100/101, "IP_HW0", 128, ev)` plus `MHI_EVENT_CONFIG_HW_DATA` rings. Keep SAHARA 2/3, EFS 10/11, QMI 14/15, IPCR 20/21, DUN 32/33, DIAG 4/5.
   - Optional later: BL 25.
   - Not needed: IP_SW0 (absent on this firmware), RSC 104 (stock has it disabled), MHIP 105-108, RMNET_CTL 109/110, ADPL/QDSS.
   - No DT is needed: this is all in the pci_generic table.
   - `mhi_net` in 7.2 is a plain netdev, not a `wwan_register_ops` link provider. Mux links are created with ordinary rtnetlink `type rmnet` on top of `mhi_hwip0`, which is what libqmi's `QmiNetPortManagerRmnet` (`qmicli --link-add`) and MM do.
   - Message-id correction: WDA SetDataFormat is **0x0020** and GetDataFormat 0x0021 (libqmi). 0x0026 is the CTL message of the same name; 0x002B is not WDA.
2. `CONFIG_MHI_NET=m`, `CONFIG_RMNET=m` (`drivers/net/ethernet/qualcomm/rmnet`; mainline supports MAPv4/v5 checksum offload, MAP flow-control commands, and TX aggregation via `ethtool -C tx-aggr-*`), plus `CONFIG_QRTR`/`QRTR_MHI` (already working).
3. **DFC/flow control is not required.**
   - Stock enables vendor DFC (QMAP mode on RMNET_CTL, `kfc_mode 4`), but the modem only throttles clients that registered for it (DFS service 48 / QMAP DFC init). Without registration the modem does not throttle per bearer, as on every SDX55 laptop module with mainline rmnet.
   - WDA powersave (stock `FLAG_POWERSAVE`) is also optional.
   - If UL stalls appear under load, revisit: mainline rmnet already ACKs MAP FLOW_ENABLE/DISABLE commands when `ingress-commands on`.

### Control plane

- On this phone QMI goes over **QRTR node 3**. The stock stack never touches QMI0 14/15, which matches our observation that `/dev/wwan0qmi0` stays silent.
- ModemManager 1.24.2 (host build checked) has QRTR support, but only in the **qcom-soc plugin**, which accepts net ports from the `ipa`/`bam-dmux` drivers only ("Unsupported QMI kernel driver for 'net/%s'") and groups them via udev `ID_MM_PHYSDEV_UID=qcom-soc`. So `mhi_net` + QRTR is not supported out of the box. MM does know `mhi_net` with rmnet link management ("Creating RMNET link with flags", "multiplexed bearers"), but only for a wwan QMI port.
- Three options, in order of effort:
  - **(a) Stdlib Python bring-up tool over `AF_QIPCRTR`** (`socket.AF_QIPCRTR` works in Python 3) that replays the stock sequence. This proves the data path independently of MM:
    1. WDA client: `SetDataFormat` (0x0020) with TLVs:
       - link layer raw-ip
       - ul/dl protocol QMAPv5 (9), falling back to QMAP (5) if refused
       - dl max datagrams 31, dl max size 31668 (≤ MRU)
       - **endpoint info ep_type=PCIE(3) iface=4 (mandatory over QRTR**, because no implicit port)
       - Optionally `qmicli -d qrtr://3 --wda-set-data-format="link-layer-protocol=raw-ip,ul-protocol=qmapv5,dl-protocol=qmapv5,dl-max-datagrams=31,dl-datagram-max-size=31668,ep-type=pcie,ep-iface-number=4"` (a one-shot client is fine for WDA).
    2. Per IP family, one WDS socket kept open for the call's lifetime:
       - BindMuxDataPort (ep PCIE/4, mux 3)
       - BindSubscription 1
       - SetClientIpFamilyPref 4|6
       - StartNetwork with APN TLV 0x14 `airtelgprs.com` (or profile 0x31 = 1), IP family 0x19
       - GetRuntimeSettings
       - keep listening for PktSrvStatus
       - StopNetwork on exit
       - qmicli cannot do this over QRTR, because each invocation is a new socket and closing it drops the call.
    3. `ip link set mhi_hwip0 mtu 16384 up` (any MTU ≥ UL aggregate), then `ip link add link mhi_hwip0 name rmnet_data2 type rmnet mux_id 3 ingress-deaggregation on ingress-mapv5-checksum on egress-mapv5-checksum on` (with plain QMAP use `ingress-deaggregation on` only).
    4. `ip link set rmnet_data2 mtu 1500 up`, `ip addr add 100.x/30`, default route via the gw, DNS from runtime settings; IPv6 from the runtime prefix/gateway or SLAAC (`accept_ra`).
  - **(b) ModemManager:** either teach the qcom-soc plugin to accept `mhi_net` and use endpoint PCIE/4 (it currently assumes the embedded IPA endpoint), or get `wwan0qmi0` to answer. The second makes it a normal MHI QMI modem: MM's `mhi_net` path uses PCIE/4 and rmnet links, the same as SDX55 laptop modules.
  - **(c) NetworkManager** then consumes MM bearers as usual.
- **IMS bearer:** stock keeps APN `ims` (profile 2, mask 0x02, IPv6, MTU 1280, P-CSCF from runtime settings TLV 0x23/0x2E) on mux 2 for the whole session, brought up by qcrild/imsdatadaemon. It is not needed for internet. It is needed only for VoLTE/SMS-over-IMS with an AP IMS stack we do not have. On mainline, bring it up only as a second multiplexed bearer on another mux (MM `multiplex=required,apn-type=ims`) if a use appears.
- **Step list once the modem stays online** (prerequisite: docs/39 TFTP instance 3, so CFUN=1 and +CEREG registered):
  1. Kernel: bitra table with `IP_HW0`, check that `mhi_hwip0` appears at mission mode.
  2. `qmicli -d qrtr://3 --nas-get-serving-system` registered; `--wds-get-profile-list=3gpp` shows profile 1 = airtelgprs.com.
  3. WDA set data format (QMAPv5, PCIE/4). Verify with `--wda-get-data-format="ep-type=pcie,ep-iface-number=4"`.
  4. Python QRTR tool: bind mux 3, start v4 (and v6), print runtime settings.
  5. rmnet link mux 3 with deaggregation + v5 checksum flags, addresses, route, DNS. `ping` the gateway/DNS (with this SIM expect "connected but no Internet", like stock).
  6. Then MM integration (option b) and NetworkManager.
- MTU/aggregation: rmnet child MTU 1500 from runtime TLV 0x29 (IMS 1280).
  - DL aggregation needs `mhi_hwip0` RX buffers ≥ the negotiated `dl-datagram-max-size`; mhi_net uses the MRU, 32768.
  - Leave UL aggregation off at first. Stock uses 32 packets / 16 KiB / 1 ms, enabled with `ethtool -C rmnet... tx-aggr-max-bytes 16384 tx-aggr-max-frames 32 tx-aggr-time-usecs 1000` on mainline, plus WDA ul max datagrams/size.

## Open items / uncertainties

- WDA SetDataFormat, DFS and WDA-powersave messages were exchanged at boot, before the capture. Their values here come from netmgr_config. Capture netmgrd from boot to confirm QMAPv5 and the exact ep/iface (PCIE/4 is confirmed by BindMuxDataPort).
- `r_rmnet` mux ids and the role of rmnet_data0 (mux 1, OEM network) were not visible.
- WDS TLVs 0x39/0x3D/0x3E in StartNetwork and messages 0xF3/0xF7/0xF8 are vendor extensions; their names are inferred.
- QOS 0x0033 content was not decoded.
- Packet-service tech value 0x8880 and the IPv6 IID behaviour are reported as observed.
