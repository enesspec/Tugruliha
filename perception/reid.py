import os
import json
import time
import cv2
import numpy as np


class PersonReIdentifier:

    def __init__(self):

        self.database_path = "data/person_profiles.json"

        self.match_threshold = 0.32
        self.profile_timeout = 1800

        self.active_tracks = {}
        self.profiles = {}

        self.next_id = 1

        self.load_database()

        print("Tuğrul Re-ID sistemi hazır.")
        print(f"Kayıtlı kişi sayısı: {len(self.profiles)}")

    def load_database(self):

        os.makedirs("data", exist_ok=True)

        if not os.path.exists(self.database_path):
            return

        try:
            with open(self.database_path, "r") as file:
                data = json.load(file)

            self.profiles = data.get("profiles", {})
            self.next_id = data.get("next_id", 1)

        except (json.JSONDecodeError, OSError):
            print("Kişi veritabanı okunamadı.")

    def save_database(self):

        data = {
            "next_id": self.next_id,
            "profiles": self.profiles
        }

        temp_path = self.database_path + ".tmp"

        with open(temp_path, "w") as file:
            json.dump(data, file, indent=2)

        os.replace(temp_path, self.database_path)

    def extract_features(self, frame, box):

        x1, y1, x2, y2 = box

        height, width = frame.shape[:2]

        x1 = max(0, x1)
        y1 = max(0, y1)
        x2 = min(width, x2)
        y2 = min(height, y2)

        person = frame[y1:y2, x1:x2]

        if person.size == 0:
            return None

        h, w = person.shape[:2]

        if h < 30 or w < 15:
            return None

        person = person[:, int(w * 0.15):int(w * 0.85)]

        h, w = person.shape[:2]

        upper = person[:int(h * 0.55), :]
        lower = person[int(h * 0.45):, :]

        def calculate_histogram(image):

            hsv = cv2.cvtColor(image, cv2.COLOR_BGR2HSV)

            histogram = cv2.calcHist(
                [hsv],
                [0, 1],
                None,
                [16, 8],
                [0, 180, 0, 256]
            )

            cv2.normalize(
                histogram,
                histogram,
                alpha=1,
                norm_type=cv2.NORM_L1
            )

            return histogram.flatten()

        upper_features = calculate_histogram(upper)
        lower_features = calculate_histogram(lower)

        return np.concatenate(
            [upper_features, lower_features]
        ).astype(np.float32)

    def compare_features(self, feature1, feature2):

        feature1 = np.asarray(feature1, dtype=np.float32)
        feature2 = np.asarray(feature2, dtype=np.float32)

        distance = cv2.compareHist(
            feature1.reshape(-1, 1),
            feature2.reshape(-1, 1),
            cv2.HISTCMP_BHATTACHARYYA
        )

        return float(distance)

    def create_person(self, features):

        person_id = f"PERSON_{self.next_id:04d}"

        self.profiles[person_id] = {
            "features": features.tolist(),
            "observations": 1,
            "last_seen": time.time()
        }

        self.next_id += 1

        self.save_database()

        print(f"[RE-ID] Yeni kişi: {person_id}")

        return person_id

    def update_person(self, person_id, new_features):

        profile = self.profiles[person_id]

        old_features = np.asarray(
            profile["features"],
            dtype=np.float32
        )

        count = profile["observations"]

        updated = (
            old_features * count + new_features
        ) / (count + 1)

        updated[:128] /= max(updated[:128].sum(), 1e-8)
        updated[128:] /= max(updated[128:].sum(), 1e-8)

        profile["features"] = updated.tolist()
        profile["observations"] = count + 1
        profile["last_seen"] = time.time()

    def find_match(self, features):

        best_person = None
        best_distance = 1.0

        current_time = time.time()

        for person_id, profile in self.profiles.items():

            if current_time - profile["last_seen"] > self.profile_timeout:
                continue

            old_features = np.asarray(
                profile["features"],
                dtype=np.float32
            )

            distance = self.compare_features(
                features,
                old_features
            )

            if distance < best_distance:

                best_distance = distance
                best_person = person_id

        if best_person is not None:
            if best_distance <= self.match_threshold:
                return best_person, best_distance

        return None, best_distance

    def identify(self, frame, detection):

        track_id = detection["track_id"]

        if track_id is None:
            return {
                "person_id": None,
                "similarity": None,
                "is_new": False
            }

        current_time = time.time()

        if track_id in self.active_tracks:

            track = self.active_tracks[track_id]

            if current_time - track["last_seen"] <= 8:

                track["last_seen"] = current_time

                return {
                    "person_id": track["person_id"],
                    "similarity": None,
                    "is_new": False
                }

        features = self.extract_features(
            frame,
            detection["box"]
        )

        if features is None:
            return {
                "person_id": None,
                "similarity": None,
                "is_new": False
            }

        person_id, distance = self.find_match(features)

        is_new = False

        if person_id is None:

            person_id = self.create_person(features)
            is_new = True

        else:

            self.update_person(person_id, features)

            print(
                f"[RE-ID] {person_id} yeniden eşleşti. "
                f"Mesafe: {distance:.3f}"
            )

        self.active_tracks[track_id] = {
            "person_id": person_id,
            "last_seen": current_time
        }

        self.save_database()

        return {
            "person_id": person_id,
            "similarity": None if is_new else 1.0 - distance,
            "is_new": is_new
        }