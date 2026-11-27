"""Run the native RF-disabled demo with one Controller, HTTP and local MQTT."""
import argparse
from pathlib import Path
import signal
import threading
import time

from web_control.server import LocalServer
from .simulated_web import make_controller
from .mqtt_device import DemoBridge, topic, metadata, command_topics


def run_mqtt(bridge, port, stop):
    # Optional dependency, imported only when starting MQTT.
    import paho.mqtt.client as mqtt
    kwargs = dict(client_id="tractor-wb7-demo", clean_session=True, protocol=mqtt.MQTTv311)
    if hasattr(mqtt, "CallbackAPIVersion"):
        kwargs["callback_api_version"] = mqtt.CallbackAPIVersion.VERSION1
    client = mqtt.Client(**kwargs)
    client.will_set(topic("online"), "0", qos=1, retain=True)
    last = {}
    connected = False

    def publish(name, value, qos=0):
        result = client.publish(name, value, qos=qos, retain=True)
        if result.rc != mqtt.MQTT_ERR_SUCCESS:
            raise OSError("MQTT publish failed: " + str(result.rc))
        return result

    def on_connect(client, userdata, flags, rc):
        nonlocal connected
        if rc != 0:
            stop.set()
            return
        # Keep offline until SUBACK; no queued commands or auto-resume.
        bridge.set_online(False)
        for name, value in metadata():
            publish(name, value)
        publish(topic("online"), "0", qos=1)
        result, _ = client.subscribe([(name, 0) for name in command_topics()])
        if result != mqtt.MQTT_ERR_SUCCESS:
            stop.set()
            return
        connected = True

    def on_subscribe(client, userdata, mid, granted_qos):
        if any(q != 0 for q in granted_qos) or len(granted_qos) != len(command_topics()):
            stop.set()
            return
        bridge.set_online(True)
        last.clear()

    def on_disconnect(client, userdata, rc):
        nonlocal connected
        connected = False
        bridge.set_online(False)
        stop.set()

    def on_message(client, userdata, msg):
        bridge.receive(msg.topic, msg.payload, retained=msg.retain, duplicate=msg.dup)

    client.on_connect, client.on_subscribe = on_connect, on_subscribe
    client.on_disconnect, client.on_message = on_disconnect, on_message
    try:
        # Local client only; the broker itself may still be reachable remotely.
        client.connect("127.0.0.1", port, keepalive=10)
        started = time.monotonic()
        refreshed = 0.0
        while not stop.is_set():
            rc = client.loop(timeout=0.02)
            if rc != mqtt.MQTT_ERR_SUCCESS:
                raise OSError("MQTT loop failed: " + str(rc))
            bridge.tick()
            now = time.monotonic()
            if not bridge.online and now - started > 5:
                raise OSError("MQTT subscription handshake timed out")
            if connected and bridge.online:
                full = now - refreshed >= 2
                for key, value in bridge.values().items():
                    if full or last.get(key) != value:
                        publish(topic(key), value)
                        last[key] = value
                if full:
                    refreshed = now
    finally:
        bridge.set_online(False)
        if connected:
            # Explicit offline snapshot; retained Online also has a broker LWT.
            try:
                for key, value in bridge.values().items():
                    if key in ("online", "ready", "enabled", "active"):
                        publish(topic(key), value, qos=1)
                deadline = time.monotonic() + 0.2
                while time.monotonic() < deadline:
                    if client.loop(timeout=0.02) != mqtt.MQTT_ERR_SUCCESS:
                        break
            except Exception:
                pass
        client.disconnect()


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--binary", type=Path, required=True)
    parser.add_argument("--port", type=int, default=8766)
    parser.add_argument("--mqtt-port", type=int, default=1883)
    args = parser.parse_args(argv)
    if not all(1 <= p <= 65535 for p in (args.port, args.mqtt_port)):
        parser.error("ports must be 1..65535")
    try:
        import paho.mqtt.client  # noqa: F401
    except ImportError:
        parser.error("Install python3-paho-mqtt first")
    controller = make_controller(args.binary)
    bridge = DemoBridge(controller)
    server = LocalServer(("127.0.0.1", args.port), controller)
    stop = threading.Event()
    thread = threading.Thread(target=server.serve_forever, kwargs={"poll_interval": 0.1},
                              daemon=True)
    previous = {}
    for sig in (signal.SIGTERM, signal.SIGINT):
        previous[sig] = signal.signal(sig, lambda signum, frame: stop.set())
    try:
        controller.start()
        thread.start()
        print("WB7 MQTT SIMULATION (RF disabled): http://127.0.0.1:{}".format(args.port),
              flush=True)
        run_mqtt(bridge, args.mqtt_port, stop)
    finally:
        bridge.set_online(False)
        if thread.is_alive():
            server.shutdown()
            thread.join(timeout=2)
        server.server_close()
        controller.close()
        for sig, handler in previous.items():
            signal.signal(sig, handler)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
