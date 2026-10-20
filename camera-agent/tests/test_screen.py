"""Layout detection + screen rectification on synthetic frames."""
import numpy as np

from camera_agent import layout_detect
from camera_agent.screen import (CANONICAL_H, CANONICAL_W,
                                 detect_screen_quad, warp_screen)
from camera_agent.synthetic import (degrade, embed_in_frame,
                                    render_monitor)


def test_layout_detected_for_both_layouts():
    for layout in ("NORMAL_MONITOR", "OCR_MODE"):
        frame = render_monitor(layout=layout)
        warped, detected = warp_screen(frame, detect_screen_quad(frame))
        assert detected
        found, conf = layout_detect.detect_layout(warped)
        assert found == layout, f"{layout}: got {found} (conf {conf})"


def test_layout_detected_from_photographed_frame():
    for layout in ("NORMAL_MONITOR", "OCR_MODE"):
        photo = degrade(embed_in_frame(render_monitor(layout=layout),
                                       seed=3),
                        blur=1, noise=3, glare=0.25, jpeg_q=80, seed=3)
        warped, detected = warp_screen(photo, detect_screen_quad(photo))
        assert detected
        found, _ = layout_detect.detect_layout(warped)
        assert found == layout, f"{layout}: got {found}"


def test_warp_shape_is_canonical():
    frame = render_monitor(layout="OCR_MODE")
    warped, _ = warp_screen(frame, detect_screen_quad(frame))
    assert warped.shape == (CANONICAL_H, CANONICAL_W, 3)


def test_blank_frame_no_quad_full_frame_fallback():
    blank = np.zeros((720, 1280, 3), dtype=np.uint8)
    assert detect_screen_quad(blank) is None
    warped, detected = warp_screen(blank, None)
    assert detected is False
    assert warped.shape == (CANONICAL_H, CANONICAL_W, 3)
