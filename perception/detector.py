
from ultralytics import YOLO


class HumanDetector:

    def __init__(self):
        print("Tugrul V2 başlatılıyor...")

        self.model = YOLO("yolo11n.pt")
        self.device = "cpu"

        print("İnsan tespit ve takip sistemi hazır.")

    def detect(self, frame):

        results = self.model.track(
            frame,
            persist=True,
            classes=[0],
            tracker="bytetrack.yaml",
            device=self.device,
            conf=0.35,
            verbose=False
        )

        detections = []

        for result in results:

            if result.boxes is None:
                continue

            for box in result.boxes:

                x1, y1, x2, y2 = map(
                    int, box.xyxy[0].tolist()
                )

                confidence = float(box.conf[0])

                track_id = None

                if box.id is not None:
                    track_id = int(box.id[0])

                detections.append({
                    "class": "person",
                    "confidence": confidence,
                    "track_id": track_id,
                    "box": [x1, y1, x2, y2]
                })

        return detections