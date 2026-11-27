"""Optional loopback integration test using a private temporary Mosquitto broker."""
import json
import os
from pathlib import Path
import shutil
import socket
import subprocess
import sys
import tempfile
import time
import unittest
from urllib.request import urlopen

ROOT = Path(__file__).resolve().parents[2]
DEVICE = "/devices/huina_1594_sim/controls/"
try:
    import paho.mqtt.client as mqtt
except ImportError:
    mqtt = None


def free_port():
    with socket.socket() as sock:
        sock.bind(("127.0.0.1", 0))
        return sock.getsockname()[1]


@unittest.skipUnless(mqtt is not None and shutil.which("mosquitto"),
                     "requires Paho and Mosquitto")
class BrokerIntegration(unittest.TestCase):
    def wait(self, predicate, timeout=5):
        end = time.monotonic() + timeout
        while time.monotonic() < end:
            if predicate():
                return
            time.sleep(0.01)
        self.fail("condition timed out")

    def spawn(self, *args, cwd=None):
        proc = subprocess.Popen(args, cwd=cwd, stdout=subprocess.DEVNULL,
                                stderr=subprocess.DEVNULL)
        self.addCleanup(self.stop, proc)
        return proc

    @staticmethod
    def stop(proc):
        if proc.poll() is None:
            proc.terminate()
            try:
                proc.wait(timeout=5)
            except subprocess.TimeoutExpired:
                proc.kill()
                proc.wait(timeout=5)

    def test_private_broker_and_http(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            binary = root / "sim"
            subprocess.run([os.environ.get("CXX", "c++"), "-std=c++11",
                            str(ROOT / "wirenboard/native/simulate_daemon.cpp"),
                            "-o", str(binary)], check=True, timeout=120)
            mqtt_port, http_port = free_port(), free_port()
            while http_port == mqtt_port:
                http_port = free_port()
            conf = root / "mosquitto.conf"
            conf.write_text("listener {} 127.0.0.1\nallow_anonymous true\npersistence false\n".format(mqtt_port))
            broker = self.spawn("mosquitto", "-c", str(conf))

            def listening():
                if broker.poll() is not None:
                    self.fail("private broker exited")
                try:
                    with socket.create_connection(("127.0.0.1", mqtt_port), timeout=0.1):
                        return True
                except OSError:
                    return False

            self.wait(listening)
            values = {}
            kwargs = {"protocol": mqtt.MQTTv311}
            if hasattr(mqtt, "CallbackAPIVersion"):
                kwargs["callback_api_version"] = mqtt.CallbackAPIVersion.VERSION1
            client = mqtt.Client(**kwargs)
            def receive(client, userdata, message):
                values[message.topic] = message.payload
            client.on_message = receive
            client.connect("127.0.0.1", mqtt_port)
            client.subscribe(DEVICE + "#")
            client.loop_start()
            self.addCleanup(client.loop_stop)
            self.addCleanup(client.disconnect)
            # A stale retained command from before launch must not enable the demo.
            client.publish(DEVICE + "enabled/on", b"1", qos=1, retain=True).wait_for_publish(2)
            app = self.spawn(sys.executable, "-B", "-m", "wirenboard.simulated_mqtt",
                             "--binary", str(binary), "--port", str(http_port),
                             "--mqtt-port", str(mqtt_port), cwd=ROOT)
            self.wait(lambda: values.get(DEVICE + "online") == b"1"
                      and values.get(DEVICE + "ready") == b"1")
            self.assertIsNone(app.poll())
            self.assertEqual(values.get(DEVICE + "enabled"), b"0")
            client.publish(DEVICE + "enabled/on", b"1", qos=0)
            self.wait(lambda: values.get(DEVICE + "enabled") == b"1")
            client.publish(DEVICE + "forward/on", b"1", qos=0)
            self.wait(lambda: values.get(DEVICE + "last_action") == b"forward"
                      and values.get(DEVICE + "active") == b"1")
            self.wait(lambda: values.get(DEVICE + "active") == b"0")
            with urlopen("http://127.0.0.1:{}/api/status".format(http_port), timeout=2) as response:
                status = json.load(response)
            self.assertEqual(status["mode"], "demo")
            client.publish(DEVICE + "stop/on", b"1", qos=0)
            self.wait(lambda: values.get(DEVICE + "enabled") == b"0")
            self.stop(app)
            self.wait(lambda: values.get(DEVICE + "online") == b"0")


if __name__ == "__main__":
    unittest.main()
