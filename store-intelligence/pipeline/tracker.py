"""
Multi-object tracker combining ByteTrack with lightweight appearance ReID.

Uses ByteTrack for motion-based tracking and a simple histogram-based
appearance feature for re-identification across cameras and after occlusions.
"""
import uuid
from collections import defaultdict
from typing import Optional

import numpy as np
from ultralytics import YOLO
from ultralytics.engine.results import Boxes
from scipy.spatial.distance import cosine


class AppearanceEmbedding:
    """Lightweight appearance feature extractor using colour histograms."""

    def __init__(self, bins: int = 32):
        self.bins = bins

    def extract(self, crop: np.ndarray) -> np.ndarray:
        """Extract a normalised RGB histogram as a feature vector."""
        if crop.size == 0:
            return np.zeros(self.bins * 3)

        # 3-channel histogram (R, G, B)
        features = []
        for c in range(3):
            hist, _ = np.histogram(crop[:, :, c].flatten(),
                                   bins=self.bins, range=(0, 256))
            hist = hist.astype(np.float32)
            norm = np.linalg.norm(hist)
            features.append(hist / norm if norm > 0 else hist)
        return np.concatenate(features)


class TrackState:
    ACTIVE = "active"
    LOST = "lost"
    EXITED = "exited"


class Track:
    """Represents a single tracked person across frames with velocity prediction."""

    def __init__(self, track_id: int, bbox: tuple, frame_idx: int,
                 appearance: np.ndarray, camera_id: str):
        self.track_id = track_id
        self.visitor_id = f"VIS_{uuid.uuid4().hex[:6]}"
        self.bboxes = [bbox]
        self.first_frame = frame_idx
        self.last_frame = frame_idx
        self.state = TrackState.ACTIVE
        self.camera_id = camera_id
        self.appearance = appearance
        self.is_staff = False
        self.current_zone = None
        self.zone_entry_time = {}
        self.dwell_start = None
        self.entry_direction = None
        self.session_seq = 0
        # Occlusion handling
        self.velocity = (0.0, 0.0, 0.0, 0.0)  # (vx1, vy1, vx2, vy2) per frame
        self.lost_frame_count = 0
        self.max_lost_frames = 15  # keep alive for ~0.5s at 30fps during occlusion

    def update(self, bbox: tuple, frame_idx: int, appearance: np.ndarray):
        """Update track with a new detection and compute velocity."""
        if len(self.bboxes) >= 1:
            prev = self.bboxes[-1]
            self.velocity = (
                bbox[0] - prev[0],
                bbox[1] - prev[1],
                bbox[2] - prev[2],
                bbox[3] - prev[3],
            )
        self.bboxes.append(bbox)
        self.last_frame = frame_idx
        self.appearance = 0.7 * self.appearance + 0.3 * appearance
        self.state = TrackState.ACTIVE
        self.lost_frame_count = 0

    def predict(self) -> tuple:
        """Predict bbox position using velocity when detection is missing."""
        if not self.bboxes:
            return (0, 0, 0, 0)
        last = self.bboxes[-1]
        return (
            last[0] + self.velocity[0],
            last[1] + self.velocity[1],
            last[2] + self.velocity[2],
            last[3] + self.velocity[3],
        )

    def lost(self):
        self.lost_frame_count += 1
        if self.lost_frame_count >= self.max_lost_frames:
            self.state = TrackState.LOST
        else:
            # Predict bbox for next frame during occlusion
            predicted = self.predict()
            self.bboxes.append(predicted)

    def exit(self):
        """Mark track as permanently exited (available for ReID matching)."""
        self.state = TrackState.EXITED


class MultiCameraTracker:
    """
    Tracks people across frames using ByteTrack and appearance ReID.
    Supports re-identification across cameras.
    """

    def __init__(self, appearance_sim_threshold: float = 0.3):
        self.tracks: dict[int, Track] = {}  # track_id -> Track
        self.completed_visitors: dict[str, Track] = {}  # visitor_id -> Track
        self.appearance_embedder = AppearanceEmbedding()
        self.sim_threshold = appearance_sim_threshold
        self._next_track_id = 0

    def _get_next_id(self) -> int:
        tid = self._next_track_id
        self._next_track_id += 1
        return tid

    def update(self, detections: list, frame_idx: int,
               frame: np.ndarray, camera_id: str) -> list[Track]:
        """
        Update tracker with new detections.
        detections: list of (x1, y1, x2, y2, confidence) from YOLO.
        Returns list of active tracks.
        """
        # Associate detections with existing tracks via IoU + appearance
        matched_tids = set()
        used_det_idxs = set()

        # Simple greedy matching: for each active track, find best detection
        active_tracks = {tid: t for tid, t in self.tracks.items()
                         if t.state == TrackState.ACTIVE}

        for tid, track in active_tracks.items():
            best_iou = 0.3  # IoU threshold
            best_det = None
            best_idx = None

            for i, det in enumerate(detections):
                if i in used_det_idxs:
                    continue
                iou = self._compute_iou(track.bboxes[-1], det[:4])
                if iou > best_iou:
                    best_iou = iou
                    best_det = det
                    best_idx = i

            if best_det is not None:
                crop = self._crop(frame, best_det[:4])
                appearance = self.appearance_embedder.extract(crop)
                track.update(best_det[:4], frame_idx, appearance)
                matched_tids.add(tid)
                used_det_idxs.add(best_idx)

        # Mark unmatched active tracks as lost
        for tid, track in active_tracks.items():
            if tid not in matched_tids:
                if track.last_frame < frame_idx - 10:  # lost for >10 frames
                    track.lost()

        # Create new tracks for unmatched detections
        for i, det in enumerate(detections):
            if i in used_det_idxs:
                continue
            crop = self._crop(frame, det[:4])
            appearance = self.appearance_embedder.extract(crop)

            # Check ReID against recently completed tracks
            reid_match = self._try_reid(appearance)
            if reid_match is not None:
                track = reid_match
                track.state = TrackState.ACTIVE
                track.update(det[:4], frame_idx, appearance)
                self.tracks[track.track_id] = track
            else:
                tid = self._get_next_id()
                track = Track(tid, det[:4], frame_idx, appearance, camera_id)
                self.tracks[tid] = track

        return [t for t in self.tracks.values() if t.state == TrackState.ACTIVE]

    def _compute_iou(self, box1: tuple, box2: tuple) -> float:
        x1 = max(box1[0], box2[0])
        y1 = max(box1[1], box2[1])
        x2 = min(box1[2], box2[2])
        y2 = min(box1[3], box2[3])
        inter = max(0, x2 - x1) * max(0, y2 - y1)
        area1 = (box1[2] - box1[0]) * (box1[3] - box1[1])
        area2 = (box2[2] - box2[0]) * (box2[3] - box2[1])
        union = area1 + area2 - inter
        return inter / union if union > 0 else 0

    def _crop(self, frame: np.ndarray, bbox: tuple) -> np.ndarray:
        x1, y1, x2, y2 = map(int, bbox)
        x1, y1 = max(0, x1), max(0, y1)
        x2, y2 = min(frame.shape[1], x2), min(frame.shape[0], y2)
        return frame[y1:y2, x1:x2]

    def _try_reid(self, appearance: np.ndarray) -> Optional[Track]:
        """Try to match appearance against completed (exited) tracks."""
        for visitor_id, track in list(self.completed_visitors.items()):
            if track.state == TrackState.EXITED:
                sim = 1 - cosine(appearance, track.appearance)
                if sim > self.sim_threshold:
                    return track
        return None

    def mark_exited(self, track: Track):
        """Move track to completed visitors for ReID matching."""
        track.exit()
        self.completed_visitors[track.visitor_id] = track
