import os
import subprocess
import pytest
import pytest
pytest.importorskip("imageio_ffmpeg")
import imageio_ffmpeg

BASE_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
IDLE_WEBM = os.path.join(BASE_DIR, "assets", "idle.webm")

def test_seamless_idle_webm_properties():
    assert os.path.exists(IDLE_WEBM)
    ffmpeg = imageio_ffmpeg.get_ffmpeg_exe()
    
    # Probe duration and format using ffmpeg -i
    res = subprocess.run([ffmpeg, "-i", IDLE_WEBM], capture_output=True, text=True)
    out = res.stderr
    
    assert "alpha_mode" in out and "1" in out, "idle.webm must contain an alpha channel (alpha_mode: 1)"
    assert "Duration: 00:00:03.00" in out, "idle.webm must be exactly 3.00 seconds"
    assert "640x" in out, "idle.webm width must be 640"
