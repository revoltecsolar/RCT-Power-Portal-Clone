import secrets
import select
import socket
import struct
import time
from typing import Any, Dict, Optional

from rctclient.frame import ReceiveFrame, make_frame
from rctclient.registry import REGISTRY
from rctclient.types import Command
from rctclient.utils import decode_value

START_TOKEN = 0x80
ESCAPE_TOKEN = 0x8D

OBJECTS: Dict[str, str] = {
    "pv_power_0": "dc_conv.dc_conv_struct[0].p_dc",
    "pv_power_1": "dc_conv.dc_conv_struct[1].p_dc",
    "grid_power": "g_sync.p_ac_grid_sum_lp",
    "battery_power": "power_mng.battery_power",
    "battery_soc": "battery.soc",
    "battery_voltage": "battery.voltage",
    "battery_current": "battery.current",
    "battery_temperature": "battery.temperature",
    "load_power": "g_sync.p_ac_load_sum_lp",
    "grid_voltage_l1": "g_sync.u_l_rms[0]",
    "grid_frequency": "grid_pll[0].f",
    "pv_yield_total": "energy.e_dc_total_sum[0]",
    "load_total": "energy.e_load_total",
    "grid_feed_total": "energy.e_grid_feed_total",
    "grid_load_total": "energy.e_grid_load_total",
}

_ID_BY_NAME = {info.name: info.object_id for info in REGISTRY.all()}


def to_measurement(readings: Dict[str, Optional[float]]) -> Dict[str, Optional[float]]:
    """Map raw inverter readings to Measurement column values."""
    def num(*keys: str) -> Optional[float]:
        vals = [readings.get(k) for k in keys]
        return None if any(v is None for v in vals) else float(sum(vals))

    return {
        "pv_power": num("pv_power_0", "pv_power_1"),
        "grid_power": readings.get("grid_power"),
        "battery_power": readings.get("battery_power"),
        "battery_soc": readings.get("battery_soc"),
        "load_power": readings.get("load_power"),
        "pv_yield_total": readings.get("pv_yield_total"),
        "load_total": readings.get("load_total"),
        "grid_feed_total": readings.get("grid_feed_total"),
        "grid_load_total": readings.get("grid_load_total"),
    }


class RctInverterError(Exception):
    pass


def object_id(name: str) -> int:
    try:
        return _ID_BY_NAME[name]
    except KeyError as exc:
        raise RctInverterError(f"unknown RCT object: {name}") from exc


def _receive(sock: socket.socket, timeout: float) -> ReceiveFrame:
    frame = ReceiveFrame()
    buffer = bytearray()
    deadline = time.monotonic() + timeout
    while True:
        while not buffer:
            remaining = deadline - time.monotonic()
            if remaining <= 0:
                raise TimeoutError("no response from inverter")
            ready, _, _ = select.select([sock], [], [], remaining)
            if not ready:
                raise TimeoutError("no response from inverter")
            chunk = sock.recv(1024)
            if not chunk:
                raise ConnectionError("connection closed by inverter")
            buffer.extend(chunk)
        consumed = frame.consume(bytes(buffer))
        del buffer[:consumed]
        if frame.complete():
            return frame


class RctInverterClient:
    """
    Minimal blocking client for the RCT Power inverter protocol (TCP port 8899).

    Reads a fixed set of object IDs per poll cycle using READ frames. Sign conventions
    follow the inverter: `grid_power` > 0 means grid feed-in, < 0 means grid consumption;
    `battery_power` > 0 means charging, < 0 means discharging.
    """

    def __init__(self, host: str, port: int = 8899, timeout: float = 5.0) -> None:
        self.host = host
        self.port = port
        self.timeout = timeout
        self._sock: Optional[socket.socket] = None

    def connect(self) -> None:
        self.close()
        self._sock = socket.create_connection((self.host, self.port), timeout=self.timeout)

    def close(self) -> None:
        if self._sock is not None:
            try:
                self._sock.close()
            finally:
                self._sock = None

    def _read(self, oid: int) -> Any:
        assert self._sock is not None
        self._sock.sendall(make_frame(Command.READ, oid))
        frame = _receive(self._sock, self.timeout)
        if frame.id != oid:
            raise RctInverterError(f"response id mismatch: expected {oid:#x}, got {frame.id:#x}")
        info = REGISTRY.get_by_id(frame.id)
        return decode_value(info.response_data_type, frame.data)

    def read_all(self) -> Dict[str, Optional[float]]:
        if self._sock is None:
            self.connect()
        result: Dict[str, Optional[float]] = {}
        try:
            for key, obj_name in OBJECTS.items():
                try:
                    value = self._read(object_id(obj_name))
                except Exception:
                    value = None
                result[key] = float(value) if isinstance(value, (int, float)) else None
        except (TimeoutError, ConnectionError, OSError) as exc:
            self.close()
            raise RctInverterError(str(exc)) from exc
        return result
