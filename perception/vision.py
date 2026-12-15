import cv2
import time
import os

from camera import Camera
from detector import HumanDetector


# Fotoğrafların kaydedileceği klasör
SAVE_DIR = "data/detections"

# Aynı kişiyi tekrar kaydetmek için beklenecek süre
SAVE_INTERVAL = 10

# Son kayıt zamanları
last_saved = {}


def save_detection(frame, person):

    track_id = person["track_id"]
    confidence = person["confidence"]

    # Takip ID'si yoksa kaydetme
    if track_id is None:
        return

    current_time = time.time()

    # Aynı kişiyi sürekli kaydetme
    if track_id in last_saved:
        if current_time - last_saved[track_id] < SAVE_INTERVAL:
            return

    x1, y1, x2, y2 = person["box"]

    # Görüntü sınırlarını kontrol et
    height, width = frame.shape[:2]

    x1 = max(0, x1)
    y1 = max(0, y1)
    x2 = min(width, x2)
    y2 = min(height, y2)

    # Kişinin fotoğrafını kırp
    cropped = frame[y1:y2, x1:x2]

    if cropped.size == 0:
        return

    os.makedirs(SAVE_DIR, exist_ok=True)

    timestamp = time.strftime("%Y%m%d_%H%M%S")

    filename = f"person_{track_id}_{timestamp}.jpg"
    filepath = os.path.join(SAVE_DIR, filename)

    success = cv2.imwrite(filepath, cropped)

    if success:
        last_saved[track_id] = current_time
        print(f"[TUĞRUL] Yeni tespit fotoğrafı kaydedildi: {filepath}")
        print(f"Güven oranı: {confidence:.2f}")


def main():

    camera = Camera()
    detector = HumanDetector()

    camera.start()

    previous_time = time.time()

    try:

        while True:

            frame = camera.read()

            if frame is None:
                continue

            detections = detector.detect(frame)

            current_time = time.time()
            delta_time = current_time - previous_time

            fps = 1 / delta_time if delta_time > 0 else 0
            previous_time = current_time

            person_count = len(detections)

            for person in detections:

                x1, y1, x2, y2 = person["box"]

                confidence = person["confidence"]
                track_id = person["track_id"]

                # Yeni tespit fotoğrafını kaydet
                save_detection(frame, person)

                label = f"PERSON ID:{track_id} {confidence:.2f}"

                cv2.rectangle(
                    frame,
                    (x1, y1),
                    (x2, y2),
                    (0, 255, 0),
                    2
                )

                cv2.putText(
                    frame,
                    label,
                    (x1, max(y1 - 10, 20)),
                    cv2.FONT_HERSHEY_SIMPLEX,
                    0.6,
                    (0, 255, 0),
                    2
                )

            cv2.putText(
                frame,
                f"FPS: {fps:.1f}",
                (20, 30),
                cv2.FONT_HERSHEY_SIMPLEX,
                0.7,
                (255, 255, 0),
                2
            )

            cv2.putText(
                frame,
                f"DETECTED PEOPLE: {person_count}",
                (20, 60),
                cv2.FONT_HERSHEY_SIMPLEX,
                0.7,
                (255, 255, 0),
                2
            )

            cv2.imshow(
                "TUGRUL AI V3 - DETECTION SYSTEM",
                frame
            )

            if cv2.waitKey(1) & 0xFF == ord("q"):
                break

    finally:
        camera.stop()
        cv2.destroyAllWindows()


if __name__ == "__main__":
    main()