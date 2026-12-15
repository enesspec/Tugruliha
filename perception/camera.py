import cv2


class Camera:

    def __init__(self, camera_id=0):
        self.camera_id = camera_id
        self.camera = None

    def start(self):
        self.camera = cv2.VideoCapture(self.camera_id)

        if not self.camera.isOpened():
            raise RuntimeError("Kamera açılamadı!")

        print("Kamera başlatıldı.")

    def read(self):
        success, frame = self.camera.read()

        if not success:
            return None

        return frame

    def stop(self):
        if self.camera:
            self.camera.release()

        cv2.destroyAllWindows()
