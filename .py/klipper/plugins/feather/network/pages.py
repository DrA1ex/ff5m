# Feather UI adaptation for the netd client.
#
# Copyright (C) 2026, Alexander K <https://github.com/drA1ex>
#
# This file may be distributed under the terms of the GNU GPLv3 license

"""Network pages and product-facing policy for Feather.

Transport lifecycle and wire parsing live below this layer. This module keeps
only UI state and the product decisions that belong near the screen: password
prompting, presentation, foreground request completion and explicit CANCEL.
"""

import logging
from ipaddress import IPv4Address, IPv4Network

from feather.network import protocol
from feather.network import client as feather_network
from feather.screen.pagination import Pagination
from ui import ThemeColor
from ui.lazy import LazyModule
from ff5m_ui import dialogs as dialog_ui
from ff5m_ui.screen import ScreenDialog, ScreenPage


ip_ui = LazyModule("ff5m_ui.ip_settings")
network_ui = LazyModule("ff5m_ui.network")
setup_ui = LazyModule("ff5m_ui.setup")
keyboard_ui = LazyModule("feather.screen.keyboard")
NETWORK_ROWS = 5
NETWORK_WATCHDOG = 20.0
NETWORK_WATCHDOG_PROBE = 5.0

NETWORK_ERRORS = {
    "INVALID_ADDRESS": "Enter a usable printer IP address.",
    "INVALID_MASK": "Enter a continuous subnet mask.",
    "INVALID_GATEWAY": "The gateway must be another host in the same subnet.",
    "INVALID_DNS1": "Enter a valid primary DNS address.",
    "INVALID_DNS2": "Check the secondary DNS address and enter the primary DNS first.",
    "INVALID_PROFILE": "The network service returned invalid IP settings.",
    "WRONG_KEY": "Wrong Wi-Fi password",
    "AUTH_FAILED": "Wi-Fi authentication failed",
    "ASSOC_REJECT": "The access point refused the connection",
    "NOT_FOUND": "Network not found",
    "NO_CARRIER": "The link went down",
    "ETHERNET_NOT_CONNECTED": "Ethernet is no longer connected",
    "ETHERNET_DISCONNECT_FAILED": "Unable to disconnect Ethernet",
    "UNKNOWN_COMMAND": "Network service does not support this action",
    "DHCP_TIMEOUT": "No address received from DHCP",
    "CANCELLED": "Network operation cancelled",
    "TIMEOUT": "Network operation timed out",
    "DISCONNECTED": "Wi-Fi connection was lost",
    "SUPPLICANT_GONE": "The Wi-Fi service stopped",
    "WIFI_START_FAILED": "Unable to start the Wi-Fi connection",
    "NO_CONFIG": "No saved Wi-Fi network",
    "BUSY": "Another network operation is already running",
    "SCAN_IN_PROGRESS": "A Wi-Fi scan is already running",
    "SCAN_FAILED": "Wi-Fi scan failed",
    "MISSING_SSID": "No network selected",
    "PASSWORD_REQUIRED": "This network requires a password",
    "INVALID_PSK": "Invalid Wi-Fi password",
    "PERSIST_FAILED": "Unable to save network configuration",
    "NO_PROFILE": "Saved Wi-Fi profile is unavailable",
    "WPA_CONTROL_FAILED": "Wi-Fi service did not respond",
    "WPA_CONFIG_FAILED": "Unable to configure the Wi-Fi connection",
    "WPA_SELECT_FAILED": "Unable to select the Wi-Fi network",
}

NETWORK_PHASES = {
    "STATIC_WAIT": "Setting static address",
    "IP_APPLY": "Applying IP settings",
    "IP_RESTORE": "Restoring previous IP settings",
    "STARTUP": "Checking network",
    "PREPARING": "Preparing Wi-Fi",
    "FINDING_NETWORK": "Finding Wi-Fi network",
    "ASSOCIATING": "Joining Wi-Fi",
    "HANDSHAKE": "Checking the password",
    "RETRYING": "Retrying Wi-Fi connection",
    "ASSOCIATED": "Requesting Wi-Fi IP",
    "DHCP_WAIT": "Waiting for an address",
    "ETHERNET_DHCP": "Getting Ethernet address",
    "DISCONNECTING_ETHERNET": "Disconnecting Ethernet",
    "RECOVERY": "Recovering Wi-Fi",
    "NO_CARRIER": "Waiting for Ethernet link",
    "CANCELLING": "Cancelling network operation",
}


class FeatherNetworkPagesMixin:
    """Application/UI side of networking; netd remains the network owner."""

    def _init_network_ui(self):
        self.network_client = feather_network.NetworkClient(
            self.reactor, self._on_network_event)
        # This is the client's authoritative received snapshot, not a second
        # independently synchronized UI representation.
        self.network_status = self.network_client.status
        self.ip_saved = None
        self.ip_draft = None
        self.ip_auto_fields = set()
        self.network_operation = None
        self.network_return_page = ScreenPage.NETWORK_HOME
        self.network_parent_page = ScreenPage.MAIN_MENU
        self.network_deadline = 0.0
        self.network_probe_pending = False
        self.network_cancel_pending = False
        self.networks = []
        self.network_page = 0
        self.selected_network = None
        self.password = ""
        self.password_cursor = 0
        self.keyboard_shift = False
        self.keyboard_symbols = False
        self.password_visible = False

    def _network_page_content(self, page):
        if page in (ScreenPage.NETWORK_HOME, ScreenPage.SETUP_NETWORK):
            return network_ui.HOME_PAGE, "Network", True
        if page == ScreenPage.IP_SETTINGS:
            return ip_ui.IP_PAGE, "IP SETTINGS", True
        if page == ScreenPage.WIFI_SCAN:
            return network_ui.SCAN_PAGE, "Select Wi-Fi", True
        return None

    def _write_network_page(self, page):
        if page == ScreenPage.IP_SETTINGS:
            if self.ip_draft is not None:
                ip_ui.IP_PAGE.state.update(self._ip_values())
        elif page == ScreenPage.WIFI_SCAN:
            network_ui.SCAN_PAGE.state.update(self._wifi_scan_values())
        else:
            network_ui.HOME_PAGE.state.update(self._network_values())

    def _handle_network_ui_action(self, action):
        command = network_ui.NetworkCommand
        if action.key == command.IP_SETTINGS:
            if not self._network_available():
                self._show_message("Network service is unavailable.", self._network_home_page(), tone="danger")
                return
            self._require_network_ready()
            self.ip_draft = None
            if not self.network_client.get_ip_settings():
                self._show_message("Network service is unavailable.", self._network_home_page(), tone="danger")
                return
            self._begin_network_operation("ip-read", self._network_home_page())
            return
        if self.page == ScreenPage.IP_SETTINGS and isinstance(action.key, ip_ui.IpCommand):
            self._handle_ip_action(action.key)
            return
        if action.key == command.CONTINUE:
            setup = self.feature_manager.get("setup")
            setup._require_setup_idle()
            setup.go_to_intro("theme")
            return
        if action.key == command.SELECT:
            self._handle_network_action("net.item%d" % action.payload)
            return
        routes = {
            command.SCAN: "net.scan",
            command.ETHERNET: "net.ethernet",
            setup_ui.SetupCommand.PREVIOUS: "net.prev",
            setup_ui.SetupCommand.NEXT: "net.next",
        }
        self._handle_network_action(routes[action.key])

    def _ip_validation_error(self):
        draft = self.ip_draft
        static = draft["mode"] == "STATIC"
        if static:
            if not draft["address"]:
                return "Enter the IP address."
            if not draft["mask"]:
                return "Enter the subnet mask."
        if not draft["dns1"] and ((static and draft["dns2"]) or (not static and draft["dns_mode"] == "MANUAL")):
            return "Enter the primary DNS."
        return ""

    def _ip_values(self):
        draft, state = self.ip_draft, ip_ui.IpState
        live = self.network_status
        static = draft["mode"] == "STATIC"
        manual = draft["dns_mode"] == "MANUAL"
        lease = live if live.get("state") == "CONNECTED" and live.get("lease_dns_mode") else {}
        automatic_dns = lease if lease.get("lease_dns_mode") == "AUTO" else {}
        empty = "—"
        validation_error = self._ip_validation_error()
        if validation_error:
            note = validation_error
        elif static:
            note = "Automatic DNS requires DHCP."
        elif live.get("state") != "CONNECTED":
            note = "Connect to obtain a DHCP address."
        elif not lease or (not manual and not automatic_dns):
            note = "Apply to obtain automatic values."
        else:
            note = "Values from DHCP."
        return {
            state.STATIC: static, state.DNS_EDITABLE: static or manual,
            state.MODE: draft["mode"], state.DNS_MODE: "MANUAL" if static or manual else "AUTO",
            state.ADDRESS: (draft["address"] or "REQUIRED") if static else (lease.get("ip") or empty),
            state.MASK: (draft["mask"] or "REQUIRED") if static else (lease.get("lease_mask") or empty),
            state.GATEWAY: (draft["gateway"] or "OPTIONAL") if static else (lease.get("lease_gateway") or empty),
            state.DNS1: (draft["dns1"] or ("OPTIONAL" if static and not draft["dns2"] else "REQUIRED")) if static or manual
                        else (automatic_dns.get("lease_dns1") or empty),
            state.DNS2: (draft["dns2"] or "OPTIONAL") if static or manual else (automatic_dns.get("lease_dns2") or empty),
            state.NOTE: note, state.APPLY_ENABLED: not validation_error,
        }

    def _handle_ip_action(self, key):
        p, cmd = self.ip_draft, ip_ui.IpCommand
        if p is None:
            return
        if key == cmd.MODE:
            p["mode"] = "STATIC" if p["mode"] == "DHCP" else "DHCP"
            if p["mode"] == "DHCP" and not p["dns1"]:
                p["dns_mode"] = "AUTO"
        elif key == cmd.DNS:
            if p["mode"] != "DHCP":
                return
            p["dns_mode"] = "MANUAL" if p["dns_mode"] == "AUTO" else "AUTO"
        elif key == cmd.APPLY:
            if self._ip_validation_error():
                return
            # A hidden edit must not block switching modes. Keep the last known
            # valid saved value for those fields; validate active edits in netd.
            profile = dict(p)
            if p["mode"] == "DHCP":
                for field in ("address", "mask", "gateway"):
                    profile[field] = self.ip_saved[field]
                if p["dns_mode"] == "AUTO":
                    for field in ("dns1", "dns2"):
                        profile[field] = self.ip_saved[field]
            if not self._network_available() or not self.network_client.set_ip_settings(profile):
                self._show_message("Network service is unavailable.", ScreenPage.IP_SETTINGS, tone="danger")
                return
            self._begin_network_operation("ip-apply", ScreenPage.IP_SETTINGS)
            return
        else:
            field = key.value.rsplit(".", 1)[-1]
            self._edit_ip_field(field)
            return
        self._paint_page_values()

    def _suggest_static_ip_fields(self):
        draft = self.ip_draft
        if not draft["address"]:
            return
        address = IPv4Address(draft["address"])
        if "mask" in self.ip_auto_fields:
            mask = "255.255.255.0"
            live = self.network_status
            if live.get("state") == "CONNECTED" and live.get("ip") and live.get("lease_mask"):
                try:
                    network = IPv4Network(live["ip"] + "/" + live["lease_mask"], strict=False)
                except ValueError:
                    pass
                else:
                    if address in network:
                        mask = str(network.netmask)
            draft["mask"] = mask

        if "gateway" in self.ip_auto_fields:
            try:
                network = IPv4Network(draft["address"] + "/" + draft["mask"], strict=False)
            except ValueError:
                return
            gateway = network.network_address + 1 if network.num_addresses > 2 else None
            draft["gateway"] = str(gateway) if gateway is not None and gateway != address else ""

    def _edit_ip_field(self, field):
        from ui import PAGE_CHROME_CONTRACT, Rect, SCREEN_WIDTH, SCREEN_HEIGHT, bind
        from ui.header import WireAction
        from ff5m_ui.numeric_keypad import Ipv4InputSpec, create_keypad_popup
        titles = {"address": "IP ADDRESS", "mask": "SUBNET MASK", "gateway": "GATEWAY",
                  "dns1": "PRIMARY DNS", "dns2": "SECONDARY DNS"}
        if field not in titles:
            return
        optional = (field in ("gateway", "dns2") or (field == "dns1" and self.ip_draft["mode"] == "STATIC"))
        spec = Ipv4InputSpec(optional)
        actions = {key: WireAction("ip.key." + key)
                   for key in (*"0123456789", "decimal", "backspace", "confirm", "cancel")}
        bounds = Rect(*PAGE_CHROME_CONTRACT.content_bounds(
            getattr(self.renderer, "screen_width", SCREEN_WIDTH), getattr(self.renderer, "screen_height", SCREEN_HEIGHT)))
        page = create_keypad_popup(titles[field], bind(ip_ui.IpState.DRAFT), actions, bounds,
                                   subtitle="OPTIONAL" if optional else "IPV4", spec=spec, confirm_label="OK")
        draft = self.ip_draft[field]
        page.state.update({ip_ui.IpState.DRAFT: draft})

        def handle(action):
            nonlocal draft
            token = action.rsplit(".", 1)[-1]
            if token in ("back", "cancel", "confirm"):
                if token == "confirm":
                    if not spec.is_valid(draft):
                        return
                    changed = self.ip_draft[field] != draft
                    self.ip_draft[field] = draft
                    self.ip_auto_fields.discard(field)
                    if changed and field in ("address", "mask"):
                        self._suggest_static_ip_fields()
                self._close_dialog(ScreenDialog.NUMERIC_INPUT, paint=False)
                self._paint_page_values()
                return
            draft = spec.apply(draft, token)
            self._ensure_screen_root().write_layer(self._current_dialog_instance(), {ip_ui.IpState.DRAFT: draft})

        self._show_dialog(ScreenDialog.NUMERIC_INPUT, content={"page": page, "handle": handle})

    def _network_values(self):
        state = network_ui.NetworkState
        status = getattr(self, "network_status", None) or {}
        address = status.get("ip")
        connected = status.get("state") == "CONNECTED" and bool(address)
        mode = status.get("mode")
        ethernet = mode == "ETHERNET"
        available = self._network_available()
        busy = self._network_busy()
        if connected:
            name = "Ethernet" if ethernet else ("Wi-Fi %s" % status["ssid"] if status.get("ssid") else "Wi-Fi")
            heading, detail = "CONNECTED", "%s - %s" % (name, address)
        elif busy:
            heading, detail = "CONNECTING", "Waiting for the network connection."
        elif available:
            heading, detail = "NOT CONNECTED", "Connect your printer for updates and browser access."
        else:
            heading, detail = "NETWORK UNAVAILABLE", "Network daemon is not available."
        enabled = available and not busy
        button_state = "enabled" if enabled else "disabled"
        return {state.STATUS: heading, state.DETAIL: detail, state.CONNECTED: connected,
                state.WIFI: "selected" if enabled and connected and mode == "WIFI" else button_state,
                state.ETHERNET: "selected" if enabled and connected and ethernet else button_state,
                state.ETHERNET_SUBTITLE: ("DISCONNECT" if self._ethernet_connected()
                                          else "USE A NETWORK CABLE"),
                state.ACTION: ("CONTINUE" if connected else "CONTINUE OFFLINE")
                if self.page == ScreenPage.SETUP_NETWORK else ""}

    def _render_network_home(self):
        self._paint_page_values()

    def _network_passive_wait(self):
        return (not self.network_operation and not self.network_status.get("attempt")
                and self.network_status.get("progress") in ("NO_CARRIER", "DHCP_WAIT", "STATIC_WAIT"))

    def _open_network_page(self):
        # CONNECTING from boot, the CLI or another client is daemon state. The
        # UI does not reconstruct operation ownership from marker files.
        if self._network_busy() and not self._network_passive_wait():
            self.network_operation = None
            self._show_page(ScreenPage.NETWORK_PROGRESS)
            return
        self._request_network_snapshot()
        self._show_page(ScreenPage.NETWORK_HOME)

    def _network_home_page(self):
        if getattr(self, "network_parent_page", None) == ScreenPage.SETUP_NETWORK:
            return ScreenPage.SETUP_NETWORK
        return ScreenPage.NETWORK_HOME

    def _handle_network_action(self, action):
        if action in ("net.scan", "net.rescan"):
            self._start_scan()
        elif action == "net.ethernet":
            self._start_ethernet()
        elif action in ("net.prev", "net.next"):
            self.network_page += -1 if action == "net.prev" else 1
            self._render_wifi_scan()
        elif action.startswith("net.item"):
            index = int(action[len("net.item"):])
            pagination = Pagination(
                self.networks, self.network_page, NETWORK_ROWS)
            offset = pagination.absolute_index(index)
            if offset is not None:
                self.selected_network = self.networks[offset]
                self.password = ""
                self.password_cursor = 0
                self.keyboard_shift = self.keyboard_symbols = False
                if self.selected_network.get("saved"):
                    self._connect_saved_wifi()
                else:
                    self._show_page(ScreenPage.WIFI_PASSWORD)
        elif action == "net.reset.saved":
            if (self.selected_network is None
                    or not self.selected_network.get("saved")):
                raise RuntimeError("No saved Wi-Fi password is selected")
            self.password = ""
            self.password_cursor = 0
            self.keyboard_shift = self.keyboard_symbols = False
            if self._current_dialog() == ScreenDialog.MESSAGE:
                self._close_dialog(ScreenDialog.MESSAGE, paint=False)
            self._show_page(ScreenPage.WIFI_PASSWORD)
        elif action == "net.connect":
            self._connect_wifi()
        elif action == "net.cancel":
            self._cancel_network_operation()
            if self.page == ScreenPage.NETWORK_PROGRESS:
                self._render_network_progress()
        elif action == "net.keep":
            self._show_page(getattr(
                self, "network_parent_page", ScreenPage.IDLE_HOME))
        elif action == "net.password.toggle":
            self.password_visible = not self.password_visible
            self._render_keyboard()
        elif keyboard_ui.is_keyboard_action(action):
            (self.password, self.password_cursor, self.keyboard_shift,
             self.keyboard_symbols) = keyboard_ui.TEXT_KEYBOARD.apply(
                self.password, self.password_cursor, action, self.keyboard_shift,
                self.keyboard_symbols, max_length=64)
            self._render_keyboard()

    def _begin_network_operation(self, operation, return_page):
        self.network_operation = operation
        self.network_cancel_pending = False
        self.network_return_page = return_page
        self.network_deadline = self.reactor.monotonic() + NETWORK_WATCHDOG
        self.network_probe_pending = False
        self._show_page(ScreenPage.NETWORK_PROGRESS)

    def _require_network_ready(self):
        if self.network_operation is not None:
            raise RuntimeError("A network operation is already running")
        if not self._network_available():
            raise RuntimeError("Network service is unavailable")

    def _start_scan(self):
        self._require_network_ready()
        self.networks = []
        if not self.network_client.scan():
            raise RuntimeError("Network service is unavailable")
        self._begin_network_operation("scan", self._network_home_page())

    def _ethernet_connected(self):
        status = self.network_status
        return (status.get("mode") == "ETHERNET"
                and status.get("state") == "CONNECTED"
                and bool(status.get("ip")))

    def _start_ethernet(self):
        self._require_network_ready()
        if self._ethernet_connected():
            sent = self.network_client.disconnect_ethernet()
            operation = "ethernet-disconnect"
        else:
            sent = self.network_client.use_ethernet()
            operation = "ethernet"
        if not sent:
            raise RuntimeError("Network service is unavailable")
        self._begin_network_operation(operation, self._network_home_page())

    def _network_available(self):
        return self.network_client is not None and self.network_client.connected

    def _network_busy(self):
        return (self.network_operation is not None
                or self.network_cancel_pending
                or self.network_status.get("state") == "CONNECTING")

    def _request_network_snapshot(self):
        if self._network_available():
            self.network_client.get_state()

    def _initialize_network_monitoring(self):
        self.network_client.start()

    def _service_network(self, eventtime):
        """Service only the Python <-> netd IPC lifecycle.

        Re-attaching this client is not network reconnection policy. The daemon
        continues its own operation independently if this socket disappears.
        """
        self.network_client.service(eventtime)

        deadline = self.network_deadline
        if self.network_operation is not None and deadline and eventtime >= deadline:
            if not self.network_probe_pending:
                if self.network_client.get_state():
                    self.network_probe_pending = True
                    self.network_deadline = eventtime + NETWORK_WATCHDOG_PROBE
                    return
            logging.warning("[feather_screen] netd went silent during %s",
                            self.network_operation)
            self._finish_network_operation(
                "Network service stopped responding", eventtime)
            self.network_client.mark_unresponsive(eventtime)

    def _stop_network_client(self):
        """Stop IPC observation; never translate socket close into CANCEL."""
        if self.network_client is not None:
            self.network_client.stop()
        self.network_operation = None
        self.network_deadline = 0.0
        self.network_probe_pending = False
        self.network_cancel_pending = False

    def _repaint_network(self, eventtime):
        if self._page_paint_allowed(ScreenPage.NETWORK_HOME, ScreenPage.SETUP_NETWORK):
            self._render_network_home()
        elif self._page_paint_allowed(ScreenPage.IP_SETTINGS):
            self._paint_page_values()
        elif self._page_paint_allowed(ScreenPage.NETWORK_PROGRESS):
            self._render_network_progress()
        elif self._page_paint_allowed(ScreenPage.IDLE_HOME):
            self._update_dashboard(eventtime)

    def _on_network_event(self, kind, value, eventtime):
        """Translate one semantic client event into application/UI state."""
        if kind == "unavailable":
            self.network_cancel_pending = False
            if self.network_operation is not None:
                self._finish_network_operation(
                    "Network service is unavailable", eventtime)
            elif value:
                self._repaint_network(eventtime)
            return

        if self.network_operation is not None:
            interval = (NETWORK_WATCHDOG_PROBE if self.network_probe_pending
                        else NETWORK_WATCHDOG)
            self.network_deadline = eventtime + interval

        if kind == "ip_settings":
            if self.network_operation == "ip-read":
                self.ip_saved = value
                self.ip_draft = dict(value)
                self.ip_auto_fields = {field for field in ("mask", "gateway") if not value[field]}
                self._finish_network_operation(None, eventtime)
            return

        if kind == "snapshot":
            if self.network_probe_pending:
                self.network_probe_pending = False
                self.network_deadline = eventtime + NETWORK_WATCHDOG
            if value:
                if (self.page == ScreenPage.NETWORK_HOME
                        and self.network_status.get("state") == "CONNECTING" and not self._network_passive_wait()):
                    self._show_page(ScreenPage.NETWORK_PROGRESS)
                    return
                if (self.page == ScreenPage.NETWORK_PROGRESS
                        and self.network_operation is None
                        and not self.network_cancel_pending
                        and (self.network_status.get("state") != "CONNECTING"
                             or self._network_passive_wait())):
                    self._show_page(self._network_home_page())
                    return
                self._repaint_network(eventtime)
            return

        if kind == "scan":
            # Feather currently has only a PSK password flow. netd reports all
            # scan rows; this presentation layer chooses what the product offers.
            if "PSK" in value["security"]:
                self.networks.append(value)
            return

        if kind == "ok":
            cancelled_daemon_operation = (
                self.network_cancel_pending
                and self.network_operation is None)
            self.network_cancel_pending = False
            if cancelled_daemon_operation:
                self._show_page(self._network_home_page())
                return
            if self.network_operation == "ip-read":
                return
            if self.network_operation == "ip-apply" and not value.startswith("IP_"):
                return
            self._finish_network_operation(None, eventtime, value)
            return

        if kind == "error":
            cancelled_daemon_operation = (
                self.network_cancel_pending
                and self.network_operation is None)
            self.network_cancel_pending = False
            if cancelled_daemon_operation:
                self._show_message(
                    NETWORK_ERRORS.get(value, "Network operation failed"),
                    ScreenPage.NETWORK_PROGRESS)
                return
            self._finish_network_operation(
                NETWORK_ERRORS.get(value, "Network operation failed"),
                eventtime, value)

    def _finish_network_operation(self, error, eventtime, reason=None):
        operation = self.network_operation
        if operation is None:
            return
        self.network_operation = None
        self.network_deadline = 0.0
        self.network_probe_pending = False
        self.network_cancel_pending = False
        return_page = self.network_return_page

        if operation in ("ip-apply", "ip-read"):
            if error is not None:
                if reason and reason.endswith("_RESTORED"):
                    error = "Could not apply IP settings. The previous connection was restored."
                elif reason and reason.endswith("_OFFLINE"):
                    error = "Could not restore the connection. Previous settings are still saved."
                self._show_page(return_page)
                self._show_message(error, return_page, title="IP SETTINGS", tone="danger")
            elif operation == "ip-read":
                self._show_page(ScreenPage.IP_SETTINGS)
            else:
                self.ip_saved = self.ip_draft = None
                self._show_page(self._network_home_page())
                self._toast("Saved for next connection" if reason == "IP_SAVED_OFFLINE" else "IP settings saved")
            return
        if error is not None:
            if (reason == "WRONG_KEY"
                    and operation in ("wifi", "wifi-saved")
                    and self.selected_network is not None
                    and self.selected_network.get("saved")):
                self._show_message(error, return_page, (
                    (dialog_ui.OK, "CANCEL", "enabled"),
                    (dialog_ui.RESET_WIFI_PASSWORD, "RESET PASSWORD", "warning"),
                ))
                return

            self._show_message(error, return_page)
            return
        if operation == "scan":
            self.networks.sort(key=lambda entry: -entry["signal"])
            self.network_page = 0
            self._show_page(ScreenPage.WIFI_SCAN)
            return

        self._show_page(self._network_home_page())
        state = self.network_status.get("state")
        if operation != "ethernet-disconnect" and state == "CONNECTED":
            self._toast("Network connected")

    def _cancel_network_operation(self):
        """Explicit product cancellation; transport loss never calls this."""
        if not self._network_can_cancel():
            return False
        if self.network_cancel_pending:
            return True
        if not self._network_available():
            self.network_operation = None
            self.network_deadline = 0.0
            self.network_probe_pending = False
            self.network_cancel_pending = False
            return False
        if not self.network_client.cancel():
            return False
        self.network_cancel_pending = True
        return True

    @staticmethod
    def parse_network_status(text):
        return protocol.parse_status(text)

    def _ethernet_disconnecting(self):
        return (self.network_operation == "ethernet-disconnect"
                or self.network_status.get("progress") == "DISCONNECTING_ETHERNET")

    def _network_can_cancel(self):
        if self._ethernet_disconnecting():
            return False
        if self.network_operation is not None:
            return self.network_operation not in ("ip-read", "ip-apply")
        return self.network_status.get("progress") not in ("IP_APPLY", "IP_RESTORE")

    def _network_progress_values(self):
        progress = self.network_status.get("progress", "")
        if self.network_cancel_pending:
            label = NETWORK_PHASES["CANCELLING"]
        elif self.network_operation == "scan":
            label = "Scanning Wi-Fi"
        elif self.network_operation == "ip-read":
            label = "Reading IP settings"
        elif self.network_operation == "ip-apply":
            label = NETWORK_PHASES.get(progress, NETWORK_PHASES["IP_APPLY"])
        elif self._ethernet_disconnecting():
            label = NETWORK_PHASES["DISCONNECTING_ETHERNET"]
        else:
            label = NETWORK_PHASES.get(progress, "Connecting")
        attempt_parts = self.network_status.get("attempt", "").split("/", 1)
        detail = ""
        if (len(attempt_parts) == 2
                and all(part.isdigit() for part in attempt_parts)):
            detail = "ATTEMPT %s OF %s" % tuple(attempt_parts)
        state = dialog_ui.DialogState
        return {
            state.TITLE: label,
            state.DETAIL: detail,
            state.CANCELLABLE: self._network_can_cancel(),
            state.CANCEL_LABEL: "CANCELLING..." if self.network_cancel_pending else "CANCEL",
            state.CANCEL_STATE: "busy" if self.network_cancel_pending else "danger",
        }

    def _network_progress_dialog_page(self, content):
        buttons = ((dialog_ui.KEEP_WAITING_FOR_NETWORK, "KEEP WAITING", "enabled"),
                   ) if content["external"] else ()
        return dialog_ui.status_page(
            self._network_progress_values(), buttons=buttons,
            cancel_action=dialog_ui.CANCEL_NETWORK, tone="info")

    def _render_network_progress(self, *, paint=True):
        root = self._ensure_screen_root()
        instance = self._find_dialog(ScreenDialog.NETWORK_PROGRESS)
        content = {"external": self.network_operation is None,
                   "cancellable": self._network_can_cancel()}
        if instance is not None and instance.content == content:
            if paint:
                root.write_layer(instance, self._network_progress_values())
        elif not root.layers or (instance is not None and instance is self._current_dialog_instance()):
            self._show_dialog(
                ScreenDialog.NETWORK_PROGRESS, content=content, paint=paint)

    def _wifi_scan_values(self):
        state = network_ui.ScanState
        pagination = Pagination(self.networks, self.network_page, NETWORK_ROWS)
        self.network_page = pagination.page

        rows = []
        for index, network in enumerate(pagination.visible):
            frequency = network.get("frequency", 0)
            band = "5 GHz" if frequency >= 5000 else "2.4 GHz" if frequency >= 2400 else "Wi-Fi"
            rows.append(dict(
                index=index,
                ssid=network["ssid"],
                band=band,
                signal="%d dBm" % network["signal"],
                saved=bool(network.get("saved")),
            ))

        return {state.ROWS: rows, state.EMPTY: not rows,
                state.PAGE: pagination.page, state.PAGE_COUNT: pagination.page_count,
                state.PREVIOUS: "enabled" if pagination.has_previous else "disabled",
                state.NEXT: "enabled" if pagination.has_next else "disabled"}

    def _render_wifi_scan(self):
        self._paint_page_values()

    def _render_keyboard(self):
        ssid = self.selected_network["ssid"]
        commands = self.renderer.begin_page(ssid, back=True)
        commands += [
            self.renderer.text(
                25, 73, "WI-FI PASSWORD", ThemeColor.PRIMARY,
                "JetBrainsMono Bold 12pt"),
            self.renderer.text(
                25, 98, "8-63 ASCII CHARACTERS OR 64 HEX DIGITS",
                ThemeColor.TEXT, "JetBrainsMono 8pt", max_width=740,
                truncate=True),
            self.renderer.fill(25, 120, 750, 53, ThemeColor.PANEL),
            self.renderer.stroke(25, 120, 750, 53, ThemeColor.PRIMARY, 2),
        ]
        commands += self.renderer.text_field(
            42, 147, 575, self.password, self.password_cursor,
            ThemeColor.PRIMARY, masked=not self.password_visible)
        commands += self.renderer.button(
            "net.password.toggle", 645, 128, 120, 37,
            "HIDE" if self.password_visible else "SHOW",
            font="JetBrainsMono 8pt")
        commands += keyboard_ui.TEXT_KEYBOARD.render(
            self.renderer, self.keyboard_symbols, self.keyboard_shift)
        valid = self._valid_password(self.password)
        commands += self.renderer.button(
            "net.connect", 25, 383, 750, 54, "CONNECT", active=valid,
            font="JetBrainsMono Bold 8pt")
        self.renderer.send(commands)

    @staticmethod
    def _valid_password(password):
        if len(password) == 64:
            return all(ch in "0123456789abcdefABCDEF" for ch in password)
        return (8 <= len(password) <= 63
                and all(32 <= ord(ch) <= 126 for ch in password))

    def _connect_wifi(self):
        if not self._valid_password(self.password):
            raise RuntimeError(
                "Password must be 8-63 ASCII characters or 64 hex digits")
        self._require_network_ready()
        password = self.password
        self.password = ""
        self.password_cursor = 0
        if not self.network_client.connect_wifi(
                self.selected_network["ssid"], password):
            raise RuntimeError("Network service is unavailable")
        self._begin_network_operation("wifi", ScreenPage.WIFI_SCAN)

    def _connect_saved_wifi(self):
        self._require_network_ready()
        if not self.network_client.connect_wifi(
                self.selected_network["ssid"]):
            raise RuntimeError("Network service is unavailable")
        self._begin_network_operation("wifi-saved", ScreenPage.WIFI_SCAN)
