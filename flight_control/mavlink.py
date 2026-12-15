from pymavlink import mavutil
import time


class TugrulMavlink:

    def __init__(self, connection_address):
        self.connection_address = connection_address
        self.connection = None

    def connect(self):
        print("ArduPilot bağlantısı kuruluyor...")

        self.connection = mavutil.mavlink_connection(
            self.connection_address
        )

        self.connection.wait_heartbeat(timeout=20)

        print("TUĞRUL: ArduPilot bağlantısı başarılı!")

        # Telemetri verilerini iste
        self.connection.mav.request_data_stream_send(
            self.connection.target_system,
            self.connection.target_component,
            mavutil.mavlink.MAV_DATA_STREAM_ALL,
            2,
            1
        )

    def start(self):
        self.connect()

        while True:
            message = self.connection.recv_match(
                blocking=True,
                timeout=1
            )

            if message is None:
                continue

            message_type = message.get_type()

            if message_type == "GLOBAL_POSITION_INT":
                latitude = message.lat / 1e7
                longitude = message.lon / 1e7
                altitude = message.relative_alt / 1000

                print(
                    f"\nKonum: {latitude:.6f}, {longitude:.6f}"
                    f"\nİrtifa: {altitude:.1f} m"
                )

            elif message_type == "VFR_HUD":
                print(
                    f"Hız: {message.groundspeed:.1f} m/s"
                    f" | Dikey hız: {message.climb:.1f} m/s"
                )

            elif message_type == "SYS_STATUS":
                battery = message.battery_remaining
                voltage = message.voltage_battery / 1000

                print(
                    f"Batarya: %{battery}"
                    f" | Gerilim: {voltage:.2f} V"
                )

            elif message_type == "HEARTBEAT":
                mode = mavutil.mode_string_v10(message)
                print(f"Uçuş modu: {mode}")


if __name__ == "__main__":

    iha = TugrulMavlink("tcp:127.0.0.1:5760")

    try:
        iha.start()

    except KeyboardInterrupt:
        print("\nMAVLink bağlantısı durduruldu.")
