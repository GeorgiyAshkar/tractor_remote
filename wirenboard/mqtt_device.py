"""WB MQTT device contract, strictly for the native RF-disabled demo."""
import json
import secrets
import time

DEVICE = "/devices/huina_1594_sim"
ACTIONS = {
    "forward": ("forward", "Вперёд"),
    "left_forward": ("left_forward", "Левая гусеница вперёд"),
    "left_backward": ("left_backward", "Левая гусеница назад"),
    "right_forward": ("right_forward", "Правая гусеница вперёд"),
    "right_backward": ("right_backward", "Правая гусеница назад"),
    "tower_left": ("tower_left", "Башня влево"),
    "tower_right": ("tower_right", "Башня вправо"),
    "boom_up": ("boom_up", "Стрела вверх"),
    "boom_down": ("boom_down", "Стрела вниз"),
}
PULSE_SECONDS = 0.2
CELLS = {
    "online": ("switch", True, "MQTT online"),
    "mode": ("text", True, "Режим"),
    "ready": ("switch", True, "Симулятор готов"),
    "enabled": ("switch", False, "Разрешение MQTT (демо)"),
    "active": ("switch", True, "Имитация передачи"),
    "last_action": ("text", True, "Последняя команда"),
    "error": ("text", True, "Ошибка"),
    "stop": ("pushbutton", False, "СТОП"),
    **{key: ("pushbutton", False, label) for key, (_, label) in ACTIONS.items()},
}


def topic(cell):
    return DEVICE + "/controls/" + cell


def command_topics():
    return [topic(key) + "/on" for key, (_, readonly, _) in CELLS.items() if not readonly]


def metadata():
    title = "Huina HN1594 — SIMULATION (RF disabled)"
    yield DEVICE + "/meta", json.dumps({"driver": "tractor-wb7-demo", "title": {"en": title, "ru": title}}, ensure_ascii=False)
    yield DEVICE + "/meta/name", title
    for order, (key, (kind, readonly, label)) in enumerate(CELLS.items(), 1):
        yield topic(key) + "/meta", json.dumps({"type": kind, "readonly": readonly, "order": order,
                                                  "title": {"en": key, "ru": label}}, ensure_ascii=False)
        base = topic(key) + "/meta/"
        yield base + "type", kind
        yield base + "readonly", "1" if readonly else "0"
        yield base + "order", str(order)


class DemoBridge:
    """One broker-loop owner. All controller mutations share its existing lock."""
    def __init__(self, controller, clock=time.monotonic):
        if (controller.mode != "demo" or controller.demo_transport_factory is None
                or controller.state_file is not None or controller.store_factory is not None):
            raise ValueError("MQTT bridge requires native demo with memory-only counters")
        self.controller = controller
        self.clock = clock
        self.client_id = secrets.token_hex(16)
        self.seq = 0
        self.online = False
        self.enabled_token = None
        self.deadline = None
        self.last_action = "-"
        self.error = "-"

    def next_seq(self):
        self.seq += 1
        return self.seq

    def _release(self):
        self.deadline = None
        status = self.controller.status()
        if status["control"]["owner"] == self.client_id:
            self.controller.control(self.client_id, self.next_seq(), None,
                                    status["board"]["token"])

    def set_online(self, online):
        with self.controller.lock:
            self.online = bool(online)
            self.enabled_token = None
            self._release()

    def tick(self):
        with self.controller.lock:
            status = self.controller.status()
            if (not self.online or status["board"]["state"] != "ready"
                    or not status["tractor"]["confirmed"]
                    or status["board"]["token"] != self.enabled_token):
                self.enabled_token = None
                self._release()
            elif self.deadline is not None and self.clock() >= self.deadline:
                self._release()

    def receive(self, name, payload, retained=False, duplicate=False):
        # MQTT v3.1.1 retain flag describes delivery, not all live publications.
        # Plain UI pushbuttons have no nonce. This is intentionally demo-only.
        if not self.online or retained or duplicate or name not in command_topics():
            return False
        if payload not in (b"0", b"1"):
            return False
        key = name[len(DEVICE + "/controls/"):-3]
        if key != "enabled" and payload != b"1":
            return False
        with self.controller.lock:
            try:
                self.tick()
                status = self.controller.status()
                token = status["board"]["token"]
                owner = status["control"]["owner"]
                if key == "stop":
                    self.controller.stop(self.client_id, self.next_seq())
                    self.enabled_token = self.deadline = None
                elif key == "enabled":
                    if payload == b"0":
                        self.enabled_token = None
                        self._release()
                    else:
                        if owner is not None or status["control"]["state"] != "idle":
                            raise ValueError("Another operation is active")
                        self.controller.set_power(True, token)
                        self.enabled_token = token
                else:
                    if self.enabled_token != token or not status["control"]["enabled"]:
                        raise ValueError("Enable MQTT demo first")
                    if owner is not None or status["control"]["state"] != "idle" or self.deadline is not None:
                        raise ValueError("Another operation is active")
                    action = ACTIONS[key][0]
                    self.controller.control(self.client_id, self.next_seq(), action, token)
                    self.deadline = self.clock() + PULSE_SECONDS
                    self.last_action = action
                self.error = "-"
                return True
            except Exception as exc:
                self.error = str(exc)[:160]
                return False

    def values(self):
        with self.controller.lock:
            self.tick()
            status = self.controller.status()
            return {
                "online": "1" if self.online else "0",
                "mode": "SIMULATION - RF disabled",
                "ready": "1" if self.online and status["board"]["state"] == "ready" else "0",
                "enabled": "1" if self.enabled_token is not None else "0",
                "active": "1" if status["control"]["transmitting"] else "0",
                "last_action": self.last_action,
                "error": self.error,
            }
