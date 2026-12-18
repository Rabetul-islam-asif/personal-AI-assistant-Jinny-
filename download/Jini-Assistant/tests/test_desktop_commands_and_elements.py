"""Tests for driver wire protocol codecs, AxElementTable password masking, commands, and FrameRing."""

import os
import sys

import pytest
from PIL import Image

BASE_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if BASE_DIR not in sys.path:
    sys.path.insert(0, BASE_DIR)


def test_protocol_binary_media_and_hmac_proof():
    from jini.desktop.protocol import (
        MEDIA_HEADER_SIZE,
        MEDIA_KIND_SCREEN_FRAME,
        compute_owner_proof,
        make_envelope,
        pack_media_frame,
        parse_envelope,
        unpack_media_frame,
        verify_owner_proof,
    )

    assert MEDIA_HEADER_SIZE == 13
    pkt = pack_media_frame(MEDIA_KIND_SCREEN_FRAME, 123.5, 42, b"JPEGDATA")
    assert len(pkt) == 13 + 8
    kind, ts, seq, payload = unpack_media_frame(pkt)
    assert (kind, ts, seq, payload) == (MEDIA_KIND_SCREEN_FRAME, 123.5, 42, b"JPEGDATA")

    token = "super-secret-driver-token-123456"
    nonce = "nonce-abcdef0123456789"
    proof = compute_owner_proof(token, nonce)
    assert len(proof) == 64
    assert verify_owner_proof(token, nonce, proof) is True
    assert verify_owner_proof(token, nonce, "0" * 64) is False
    assert verify_owner_proof("wrong-token", nonce, proof) is False

    env = make_envelope("session.init", {"mode": "background"})
    parsed = parse_envelope(env)
    assert parsed["type"] == "session.init"
    assert parsed["data"]["mode"] == "background"


def test_ax_element_table_masks_passwords_and_detects_stale_targets():
    from jini.desktop.elements import AxElement, AxElementTable

    pwd = AxElement(
        index=1,
        role="field",
        name="My Secret Password",
        automation_id="pwd_box",
        rect=(10, 10, 200, 30),
        is_password=True,
        value="hunter2",
    )
    btn = AxElement(
        index=2,
        role="button",
        name="Login",
        automation_id="login_btn",
        rect=(10, 50, 100, 32),
        is_password=False,
    )
    table = AxElementTable([pwd, btn])

    sanitized_pwd = table.get(1)
    assert sanitized_pwd is not None
    assert sanitized_pwd.value is None
    assert sanitized_pwd.name == ""
    assert sanitized_pwd.to_dict()["is_password"] is True
    assert "hunter2" not in table.format_for_prompt()
    assert "password-field (protected)" in table.format_for_prompt()

    assert table.element_at(20, 60) == btn
    assert table.verify_still_valid(btn) == (True, "")

    moved = AxElement(index=2, role="button", name="Login", automation_id="login_btn", rect=(300, 50, 100, 32))
    moved_table = AxElementTable([moved])
    assert moved_table.verify_still_valid(btn) == (False, "stale_target")


def test_command_parser_validation_and_predicates():
    from jini.desktop.commands import CommandParseError, moves_focus, parse_command, sends_keys

    c1 = parse_command('click @"Search button" right x2')
    assert c1.verb == "click"
    assert c1.args["target"] == {"query": "Search button"}
    assert c1.args["button"] == "right"
    assert c1.args["count"] == 2
    assert moves_focus(c1) is True

    c2 = parse_command("scroll #3 99")
    assert c2.args["dy"] == 20  # clamped to MAX_SCROLL_TICKS

    c3 = parse_command('el_type #1 "হ্যালো জিনি"')
    assert c3.verb == "el_type"
    assert c3.args["index"] == 1
    assert c3.args["text"] == "হ্যালো জিনি"
    assert sends_keys(c3) is True

    with pytest.raises(CommandParseError):
        parse_command("click 1.5 0.5")

    with pytest.raises(CommandParseError):
        parse_command("type 'line1\nline2'")


def test_frame_ring_and_diff_box():
    from jini.desktop.frame_ring import FrameRing, diff_box

    ring = FrameRing(maxlen=2)
    img1 = Image.new("RGB", (100, 100), (10, 10, 10))
    img2 = Image.new("RGB", (100, 100), (10, 10, 10))
    for x in range(40, 60):
        for y in range(20, 30):
            img2.putpixel((x, y), (250, 250, 250))

    assert diff_box(img1, img1, threshold=24) is None
    assert diff_box(img1, img2, threshold=24) == (40, 20, 60, 30)

    f1 = ring.push(ts=1.0, width=100, height=100, scale=1.0, jpeg_bytes=b"aaa", image=img1)
    f2 = ring.push(ts=2.0, width=100, height=100, scale=1.0, jpeg_bytes=b"bbb", image=img2)
    assert f1.seq == 1
    assert f2.dirty_box == (40, 20, 60, 30)
    assert ring.latest() == f2
