"""
Detection pipeline: processes CCTV clips through YOLO detection, tracking,
zone classification, staff detection, and event emission.

Architecture:
  FrameReader → YOLO(person) → MultiCameraTracker → ZoneClassifier
    → StaffDetector → EventEmitter → JSONL output
"""
import argparse
import logging
import os
import sys
from collections import defaultdict
from datetime import datetime, timedelta, timezone
from pathlib import Path

import cv2
import numpy as np
from ultralytics import YOLO

from pipeline.emit import EventEmitter
from pipeline.staff import StaffDetector
from pipeline.tracker import MultiCameraTracker, Track, TrackState
from pipeline.zone import ZoneClassifier

logger = logging.getLogger(__name__)


class FrameReader:
    """Reads frames from a video file at a target FPS."""

    def __init__(self, video_path: str, target_fps: float = 3.0):
        self.cap = cv2.VideoCapture(video_path)
        if not self.cap.isOpened():
            raise IOError(f"Cannot open video: {video_path}")
        self.source_fps = self.cap.get(cv2.CAP_PROP_FPS)
        if self.source_fps <= 0:
            self.source_fps = 15.0  # default
        self.frame_interval = max(1, int(round(self.source_fps / target_fps)))
        self.total_frames = int(self.cap.get(cv2.CAP_PROP_FRAME_COUNT))
        self.width = int(self.cap.get(cv2.CAP_PROP_FRAME_WIDTH))
        self.height = int(self.cap.get(cv2.CAP_PROP_FRAME_HEIGHT))
        self._frame_idx = -1
        self._skipped = 0

    def __iter__(self):
        return self

    def __next__(self) -> tuple[int, np.ndarray]:
        while True:
            ret, frame = self.read()
            if not ret:
                raise StopIteration
            self._frame_idx += 1
            if self._frame_idx % self.frame_interval == 0:
                return self._frame_idx, frame

    def read(self):
        return self.cap.read()

    def close(self):
        self.cap.release()

    def __enter__(self):
        return self

    def __exit__(self, *args):
        self.close()


class DetectionPipeline:
    """
    Orchestrates the full detection pipeline for a single store.
    """

    def __init__(
        self,
        model_path: str = "yolo11n.pt",
        layout_path: str = "data/store_layout.json",
        store_id: str = "ST1008",
        target_fps: float = 3.0,
        confidence_threshold: float = 0.25,
    ):
        self.store_id = store_id
        self.target_fps = target_fps
        self.confidence_threshold = confidence_threshold

        logger.info("Loading YOLO model: %s", model_path)
        self.model = YOLO(model_path)

        logger.info("Loading store layout: %s", layout_path)
        self.zone_classifier = ZoneClassifier(layout_path)
        self.staff_detector = StaffDetector()
        self.tracker = MultiCameraTracker()

        # Per-track state tracking
        self.track_zones: dict[int, str] = {}  # track_id -> current zone
        self.track_zone_enter_time: dict[int, float] = {}  # track_id -> enter timestamp
        self.track_session_seqs: dict[int, int] = {}  # track_id -> seq counter
        self.last_dwell_emit: dict[int, str] = {}  # track_id -> zone last dwell-emitted

        # Entry threshold tracking
        self.entry_line_y = 100  # horizontal line near top for entry detection
        self.prev_positions: dict[int, float] = {}  # track_id -> prev center_y

        # Queue depth estimation (billing zone)
        self.billing_zone_occupants: set[int] = set()

    def _frame_to_ts(self, frame_idx: int, video_start_ts: datetime,
                     source_fps: float) -> str:
        """Convert frame index to ISO-8601 timestamp."""
        seconds = frame_idx / source_fps
        ts = video_start_ts + timedelta(seconds=seconds)
        return ts.strftime("%Y-%m-%dT%H:%M:%SZ")

    def _estimate_queue_depth(self, all_tracks: list[Track]) -> int:
        """Count tracks currently in the billing zone."""
        return len([
            t for t in all_tracks
            if self.track_zones.get(t.track_id) == "BILLING_COUNTER"
        ])

    def _check_direction(self, track: Track, camera_id: str = "") -> str:
        """
        Determine entry direction based on vertical movement.
        
        For CAM_ENTRY (entrance camera):
          - Person moving DOWN the frame (y increases) = entering store
          - Person moving UP the frame (y decreases) = exiting store
        
        The entry zone is at the top of the frame; the store interior
        extends downward. Direction is determined by the latest 2 bboxes.
        """
        if len(track.bboxes) < 2:
            return "in"
        prev_center = track.bboxes[-2]
        curr_center = track.bboxes[-1]
        prev_y = (prev_center[1] + prev_center[3]) / 2
        curr_y = (curr_center[1] + curr_center[3]) / 2
        
        if "ENTRY" in camera_id:
            # Entry camera: moving down = entering
            return "in" if curr_y > prev_y else "out"
        else:
            # Default: moving up (toward top of frame) = entering
            return "in" if curr_y < prev_y else "out"

    def process_clip(self, clip_path: str, camera_id: str,
                     emitter: EventEmitter, video_start_ts: datetime):
        """Process a single video clip and emit events."""
        logger.info("Processing %s (%s)", clip_path, camera_id)

        reader = FrameReader(clip_path, target_fps=self.target_fps)
        source_fps = reader.source_fps

        for frame_idx, frame in reader:
            # Run YOLO detection (person class only: COCO class 0)
            results = self.model(frame, classes=[0], conf=self.confidence_threshold,
                                 verbose=False, device="cpu")

            detections = []
            if results and len(results) > 0 and results[0].boxes is not None:
                boxes = results[0].boxes
                for i in range(len(boxes)):
                    xyxy = boxes.xyxy[i].tolist()
                    conf = boxes.conf[i].item()
                    detections.append((*xyxy, conf))

            # Update tracker
            active_tracks = self.tracker.update(detections, frame_idx, frame, camera_id)

            # Process each active track
            for track in active_tracks:
                self._process_track(track, frame_idx, frame, camera_id, emitter,
                                    source_fps, video_start_ts, active_tracks)

            # Mark tracks that have been lost for too long as exited
            self._cleanup_lost_tracks(frame_idx, emitter, source_fps, video_start_ts)

        reader.close()
        logger.info("Finished %s - %d frames processed", clip_path, frame_idx)

    def _process_track(self, track: Track, frame_idx: int, frame: np.ndarray,
                       camera_id: str, emitter: EventEmitter,
                       source_fps: float, video_start_ts: datetime,
                       all_tracks: list[Track]):
        """Process an individual track and emit events as needed."""
        ts = self._frame_to_ts(frame_idx, video_start_ts, source_fps)
        bbox = track.bboxes[-1]
        confidence = 0.9  # Will be refined from detection

        # Classify zone
        zone_id = self.zone_classifier.classify(bbox, camera_id)

        # Check for staff (run periodically, not every frame)
        if track.is_staff is False and frame_idx % 15 == 0:
            crop = self._safe_crop(frame, bbox)
            if crop.size > 0:
                track.is_staff = self.staff_detector.predict(crop, confidence)

        is_staff = track.is_staff

        # Get/set session sequence
        if track.track_id not in self.track_session_seqs:
            self.track_session_seqs[track.track_id] = 0
        session_seq = self.track_session_seqs[track.track_id]

        prev_zone = self.track_zones.get(track.track_id)

        # === ENTRY / EXIT detection ===
        if zone_id and self.zone_classifier.is_entry_zone(zone_id):
            direction = self._check_direction(track, camera_id)
            if prev_zone is None or prev_zone != zone_id:
                # First time in entry zone or just entered it
                if direction == "in" and prev_zone is None:
                    # Check if this is a re-entry
                    is_reentry = (track.visitor_id in
                                  [v.visitor_id for v in
                                   self.tracker.completed_visitors.values()])

                    if is_reentry:
                        emitter.emit_reentry(camera_id, track.visitor_id, ts,
                                             confidence, session_seq)
                    else:
                        emitter.emit_entry(camera_id, track.visitor_id, ts,
                                           confidence, session_seq)
                    self.track_session_seqs[track.track_id] += 1
                elif direction == "out":
                    emitter.emit_exit(camera_id, track.visitor_id, ts, confidence)

        # === ZONE events ===
        if zone_id and zone_id != prev_zone:
            # Exiting previous zone
            if prev_zone is not None and not self.zone_classifier.is_entry_zone(prev_zone):
                enter_time = self.track_zone_enter_time.get(track.track_id, 0)
                dwell_ms = int((frame_idx - enter_time) / source_fps * 1000)
                emitter.emit_zone_exit(
                    camera_id, track.visitor_id, prev_zone, ts, dwell_ms,
                    confidence, is_staff, session_seq
                )

            # Entering new zone
            if not self.zone_classifier.is_entry_zone(zone_id):
                self.track_zone_enter_time[track.track_id] = frame_idx
                emitter.emit_zone_enter(
                    camera_id, track.visitor_id, zone_id, ts,
                    confidence, is_staff, session_seq
                )

                # Check for billing queue join
                if zone_id == "BILLING_COUNTER":
                    self.billing_zone_occupants.add(track.track_id)
                    qdepth = self._estimate_queue_depth(all_tracks)
                    emitter.emit_billing_queue_join(
                        camera_id, track.visitor_id, ts, qdepth,
                        confidence, is_staff, session_seq
                    )

            self.track_zones[track.track_id] = zone_id

        # === ZONE_DWELL (emit every 30s of continuous dwell) ===
        if zone_id and not self.zone_classifier.is_entry_zone(zone_id):
            enter_time = self.track_zone_enter_time.get(track.track_id, frame_idx)
            dwell_frames = frame_idx - enter_time
            dwell_seconds = dwell_frames / source_fps

            last_dwell = self.last_dwell_emit.get(track.track_id)
            if dwell_seconds >= 30 and last_dwell != zone_id:
                dwell_ms = int(dwell_seconds * 1000)
                emitter.emit_zone_dwell(
                    camera_id, track.visitor_id, zone_id, ts, dwell_ms,
                    confidence, is_staff, session_seq
                )
                self.last_dwell_emit[track.track_id] = zone_id

        # === BILLING_QUEUE_ABANDON ===
        if prev_zone == "BILLING_COUNTER" and zone_id != "BILLING_COUNTER":
            if track.track_id in self.billing_zone_occupants:
                self.billing_zone_occupants.discard(track.track_id)
                emitter.emit_billing_queue_abandon(
                    camera_id, track.visitor_id, ts,
                    confidence, is_staff, session_seq
                )

    def _cleanup_lost_tracks(self, frame_idx: int, emitter: EventEmitter,
                              source_fps: float, video_start_ts: datetime):
        """Mark and emit EXIT for tracks lost for >5 seconds."""
        lost_threshold = int(5 * source_fps)
        to_remove = []
        for tid, track in list(self.tracker.tracks.items()):
            if track.state == TrackState.LOST and \
               frame_idx - track.last_frame > lost_threshold:
                ts = self._frame_to_ts(track.last_frame, video_start_ts, source_fps)
                emitter.emit_exit(track.camera_id, track.visitor_id, ts, 0.0)
                self.tracker.mark_exited(track)
                to_remove.append(tid)
                self.track_zones.pop(tid, None)
                self.track_zone_enter_time.pop(tid, None)
                self.track_session_seqs.pop(tid, None)
                self.last_dwell_emit.pop(tid, None)
                self.billing_zone_occupants.discard(tid)

        for tid in to_remove:
            self.tracker.tracks.pop(tid, None)

    def _safe_crop(self, frame: np.ndarray, bbox: tuple) -> np.ndarray:
        """Crop frame with bounds checking."""
        x1, y1, x2, y2 = map(int, bbox)
        x1, y1 = max(0, x1), max(0, y1)
        x2, y2 = min(frame.shape[1], x2), min(frame.shape[0], y2)
        return frame[y1:y2, x1:x2]


def get_camera_id(filename: str, layout_path: str) -> str:
    """Map a filename to a camera_id from store_layout.json."""
    import json
    with open(layout_path) as f:
        layout = json.load(f)
    basename = os.path.basename(filename)
    for cam in layout["cameras"]:
        if cam["filename"] == basename:
            return cam["camera_id"]
    return f"CAM_{basename.split('.')[0]}"


def main():
    parser = argparse.ArgumentParser(description="Store Intelligence Detection Pipeline")
    parser.add_argument("--input", "-i", required=True,
                        help="Path to directory containing CCTV clips or single clip file")
    parser.add_argument("--output", "-o", default="data/events/events.jsonl",
                        help="Output JSONL path")
    parser.add_argument("--layout", default="data/store_layout.json",
                        help="Store layout JSON path")
    parser.add_argument("--store-id", default="ST1008",
                        help="Store ID")
    parser.add_argument("--fps", type=float, default=3.0,
                        help="Target processing FPS")
    parser.add_argument("--conf-threshold", type=float, default=0.25,
                        help="YOLO confidence threshold")
    parser.add_argument("--video-start", default="2026-04-10T10:00:00Z",
                        help="Base timestamp for the video (ISO-8601)")
    parser.add_argument("--model", default="yolo11n.pt",
                        help="YOLO model path")
    args = parser.parse_args()

    logging.basicConfig(
        level=logging.INFO,
        format="%(asctime)s [%(levelname)s] %(name)s: %(message)s",
    )

    video_start_ts = datetime.strptime(
        args.video_start.replace("Z", "+0000"), "%Y-%m-%dT%H:%M:%S%z"
    )

    # Find video files
    input_path = Path(args.input)
    if input_path.is_file():
        video_files = [input_path]
    else:
        video_files = list(input_path.glob("*.mp4")) + list(input_path.glob("*.avi"))

    if not video_files:
        logger.error("No video files found in %s", args.input)
        sys.exit(1)

    pipeline = DetectionPipeline(
        model_path=args.model,
        layout_path=args.layout,
        store_id=args.store_id,
        target_fps=args.fps,
        confidence_threshold=args.conf_threshold,
    )

    os.makedirs(os.path.dirname(args.output), exist_ok=True)

    with EventEmitter(args.output, args.store_id) as emitter:
        for vf in sorted(video_files):
            camera_id = get_camera_id(str(vf), args.layout)
            logger.info("Processing %s as camera %s", vf.name, camera_id)
            pipeline.process_clip(str(vf), camera_id, emitter, video_start_ts)

    logger.info("Pipeline complete. %d events emitted to %s", emitter.event_count, args.output)


if __name__ == "__main__":
    main()
