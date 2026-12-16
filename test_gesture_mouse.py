"""
test_gesture_mouse.py — Unit tests for HandDetector, GestureClassifier,
MouseController, and Flask dashboard server.
"""
from unittest.mock import patch
import config
from hand_detector import HandDetector, Landmark
from gesture_classifier import Gesture, GestureClassifier, GestureState
from mouse_controller import MouseController
import server as srv


def make_hand(
    index_up=False,
    middle_up=False,
    ring_up=False,
    pinky_up=False,
    pinch=False,
    idx_mid_touch=False,
    scale=0.20,
    offset_x=0.50,
    offset_y=0.70,
    middle_tip_y_offset=0.0,
):
    """Build a synthetic 21-landmark hand scaled by `scale` around wrist=(offset_x, offset_y)."""
    lms = [Landmark(offset_x, offset_y, 0.0) for _ in range(21)]

    # Wrist at (0, 0) relative, MIDDLE_MCP at (0, -scale)
    def pt(dx, dy):
        return Landmark(offset_x + dx * scale, offset_y + dy * scale, 0.0)

    lms[HandDetector.WRIST] = pt(0.0, 0.0)
    lms[HandDetector.THUMB_CMC] = pt(-0.35, -0.25)
    lms[HandDetector.THUMB_MCP] = pt(-0.55, -0.50)
    lms[HandDetector.THUMB_IP] = pt(-0.70, -0.75)
    lms[HandDetector.THUMB_TIP] = pt(-0.85, -0.95)

    finger_defs = [
        (HandDetector.INDEX_MCP, HandDetector.INDEX_PIP, HandDetector.INDEX_DIP, HandDetector.INDEX_TIP, -0.25, index_up),
        (HandDetector.MIDDLE_MCP, HandDetector.MIDDLE_PIP, HandDetector.MIDDLE_DIP, HandDetector.MIDDLE_TIP, 0.0, middle_up),
        (HandDetector.RING_MCP, HandDetector.RING_PIP, HandDetector.RING_DIP, HandDetector.RING_TIP, 0.25, ring_up),
        (HandDetector.PINKY_MCP, HandDetector.PINKY_PIP, HandDetector.PINKY_DIP, HandDetector.PINKY_TIP, 0.50, pinky_up),
    ]

    for mcp, pip, dip, tip, x_pos, is_up in finger_defs:
        lms[mcp] = pt(x_pos, -1.0)
        if is_up:
            lms[pip] = pt(x_pos, -1.45)
            lms[dip] = pt(x_pos, -1.75)
            lms[tip] = pt(x_pos, -2.00)
        else:
            lms[pip] = pt(x_pos, -0.80)
            lms[dip] = pt(x_pos, -0.55)
            lms[tip] = pt(x_pos, -0.45)

    if idx_mid_touch:
        mid_tip = lms[HandDetector.MIDDLE_TIP]
        lms[HandDetector.INDEX_TIP] = Landmark(mid_tip.x - 0.10 * scale, mid_tip.y, 0.0)

    if pinch:
        thumb = lms[HandDetector.THUMB_TIP]
        lms[HandDetector.INDEX_TIP] = Landmark(thumb.x + 0.10 * scale, thumb.y, 0.0)

    if middle_tip_y_offset != 0.0:
        mt = lms[HandDetector.MIDDLE_TIP]
        lms[HandDetector.MIDDLE_TIP] = Landmark(mt.x, mt.y + middle_tip_y_offset * scale, 0.0)

    return lms


def test_fingers_up_and_scale():
    hand_move = make_hand(index_up=True, scale=0.25)
    assert abs(HandDetector.hand_scale(hand_move) - 0.25) < 1e-6
    assert HandDetector.fingers_up(hand_move) == [True, False, False, False]

    hand_fist = make_hand(scale=0.15)
    assert HandDetector.fingers_up(hand_fist) == [False, False, False, False]


def test_move_and_idle():
    clf = GestureClassifier()
    assert clf.classify(None).gesture == Gesture.NONE

    move_state = clf.classify(make_hand(index_up=True))
    assert move_state.gesture == Gesture.MOVE

    idle_state = clf.classify(make_hand())
    assert idle_state.gesture == Gesture.IDLE


def test_left_click_tap_on_release_and_scale_invariance():
    for scale in (0.10, 0.35):
        clf = GestureClassifier()
        # Hold pinch for 3 frames (< DRAG_HOLD_FRAMES) -> stays IDLE (frozen cursor)
        for _ in range(3):
            st = clf.classify(make_hand(pinch=True, scale=scale))
            assert st.gesture == Gesture.IDLE

        # Release pinch -> fires LEFT_CLICK
        st_release = clf.classify(make_hand(index_up=True, scale=scale))
        assert st_release.gesture == Gesture.LEFT_CLICK


def test_drag_does_not_fire_click_first_and_releases_cleanly():
    clf = GestureClassifier()
    # Hold pinch until DRAG activates
    for i in range(1, config.DRAG_HOLD_FRAMES):
        st = clf.classify(make_hand(pinch=True))
        assert st.gesture == Gesture.IDLE, f"Expected IDLE at frame {i}"

    drag_state = clf.classify(make_hand(pinch=True))
    assert drag_state.gesture == Gesture.DRAG

    # Releasing after DRAG must NOT fire LEFT_CLICK
    release_state = clf.classify(make_hand(index_up=True))
    assert release_state.gesture == Gesture.MOVE


def test_right_click_and_scroll_reset():
    clf = GestureClassifier()
    rc = clf.classify(make_hand(index_up=True, middle_up=True, idx_mid_touch=True))
    assert rc.gesture == Gesture.RIGHT_CLICK

    # Cooldown prevents immediate repeat right-click
    rc2 = clf.classify(make_hand(index_up=True, middle_up=True, idx_mid_touch=True))
    assert rc2.gesture == Gesture.IDLE

    # Spread fingers -> scroll init returns IDLE on first frame, then SCROLL_UP when moving up
    s0 = clf.classify(make_hand(index_up=True, middle_up=True, middle_tip_y_offset=0.0))
    assert s0.gesture == Gesture.IDLE
    s_up = clf.classify(make_hand(index_up=True, middle_up=True, middle_tip_y_offset=-0.12))
    assert s_up.gesture == Gesture.SCROLL_UP
    assert s_up.scroll_delta >= 1

    # Leaving scroll mode resets _prev_middle_y so re-entry at a new height doesn't jump
    clf.classify(make_hand(index_up=True))
    s_reenter = clf.classify(make_hand(index_up=True, middle_up=True, offset_y=0.55))
    assert s_reenter.gesture == Gesture.IDLE


def test_mouse_controller_actions_and_failsafe():
    with patch("mouse_controller.pyautogui") as mock_gui:
        mock_gui.FailSafeException = RuntimeError
        mc = MouseController()

        # Move updates cursor
        assert mc.update(GestureState(Gesture.MOVE, 0.75, 0.25)) == "Move"
        assert mock_gui.moveTo.called

        # Click does NOT move cursor first, calls click()
        mock_gui.moveTo.reset_mock()
        assert mc.update(GestureState(Gesture.LEFT_CLICK, 0.1, 0.1)) == "LEFT CLICK ●"
        mock_gui.click.assert_called_once()
        mock_gui.moveTo.assert_not_called()

        # Right click
        assert mc.update(GestureState(Gesture.RIGHT_CLICK, 0.1, 0.1)) == "RIGHT CLICK ◎"
        mock_gui.rightClick.assert_called_once()

        # Drag + release
        assert mc.update(GestureState(Gesture.DRAG, 0.6, 0.6)) == "DRAG ✥"
        mock_gui.mouseDown.assert_called_once()
        mc.release()
        mock_gui.mouseUp.assert_called_once()

        # Scroll
        assert mc.update(GestureState(Gesture.SCROLL_UP, scroll_delta=2)) == "Scroll ↑"
        mock_gui.scroll.assert_called_with(2 * config.SCROLL_SPEED)

        # FailSafe exception is caught safely
        mock_gui.moveTo.side_effect = mock_gui.FailSafeException("corner")
        assert mc.update(GestureState(Gesture.MOVE, 0.0, 0.0)) == "FailSafe (corner)"


def test_server_api():
    srv.update_state(gesture="MOVE", label="Move", fps=30.0, paused=False, active=True)
    client = srv.app.test_client()
    res = client.get("/api/gesture")
    assert res.status_code == 200
    data = res.get_json()
    assert data["gesture"] == "MOVE"
    assert data["active"] is True
    assert data["fps"] == 30.0
