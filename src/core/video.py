"""Streaming silent WebM capture through PyAV, with atomic publication."""
import os
from pathlib import Path
import time
import uuid

from PIL import Image


def record_video(driver, duration_s, is_cancelled, *, output_dir=None, sleep=time.sleep):
    target_dir = Path(output_dir) if output_dir else Path.home() / "Videos"
    target_dir.mkdir(parents=True, exist_ok=True)
    output = target_dir / ("Notch-" + time.strftime("%Y%m%d-%H%M%S") + "-" + uuid.uuid4().hex[:8] + ".webm")
    partial = output.with_suffix(".webm.part")
    try:
        import av
        fps = 10
        stream = None
        with av.open(str(partial), mode="w", format="webm") as container:
            for _ in range(duration_s * fps):
                start = time.monotonic()
                if is_cancelled():
                    return False, "Recording cancelled."
                screen = driver.capture_screen()
                if not screen.rgb or screen.width <= 0 or screen.height <= 0:
                    return False, "Screen capture became unavailable."
                image = Image.frombytes("RGB", (screen.width, screen.height), screen.rgb)
                image.thumbnail((1280, 720))
                if stream is None:
                    stream = container.add_stream("libvpx-vp9", rate=fps)
                    stream.codec_context.width = max(2, image.width // 2 * 2)
                    stream.codec_context.height = max(2, image.height // 2 * 2)
                    stream.codec_context.pix_fmt = "yuv420p"
                image = image.resize((stream.codec_context.width, stream.codec_context.height))
                for packet in stream.encode(av.VideoFrame.from_image(image)):
                    container.mux(packet)
                left = max(0, 1 / fps - (time.monotonic() - start))
                while left > 0:
                    if is_cancelled():
                        return False, "Recording cancelled."
                    pause = min(.02, left)
                    sleep(pause)
                    left -= pause
            for packet in stream.encode():
                container.mux(packet)
        if is_cancelled():
            return False, "Recording cancelled."
        os.replace(partial, output)
        return True, f"Saved silent recording to {output.name}."
    except ImportError:
        return False, "Video export is unavailable. Install Notch's video dependencies."
    except Exception:
        return False, "Could not encode the recording. Check free space and retry."
    finally:
        partial.unlink(missing_ok=True)
