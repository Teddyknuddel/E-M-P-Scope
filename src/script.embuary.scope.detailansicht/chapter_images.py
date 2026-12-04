import hashlib
import os
import re
import shutil
import subprocess
import tempfile
from contextlib import closing, contextmanager
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from threading import Thread
from time import monotonic
from uuid import uuid4

import xbmc
import xbmcvfs


TICKS_PER_SECOND = 10_000_000
IMAGE_WIDTH = 384
CHAPTER_TIMEOUT = 20
SMB_CHAPTER_TIMEOUT = 30


def ffmpeg_path():
    for path in ("special://home/addons/tools.ffmpeg-tools/bin/ffmpeg",
                 "special://home/system/ffmpeg/bin/ffmpeg"):
        executable = xbmcvfs.translatePath(path)
        if os.name == "nt":
            executable += ".exe"
        if os.path.isfile(executable) and os.access(executable, os.X_OK):
            return executable
    return shutil.which("ffmpeg")


@contextmanager
def video_input(path):
    if not path.startswith("smb://"):
        yield path
        return

    # FFmpeg seeks over HTTP while Kodi reads the SMB share with its own VFS.
    route = "/" + uuid4().hex

    class VideoRequest(BaseHTTPRequestHandler):
        def do_HEAD(self):
            self.serve_video(False)

        def do_GET(self):
            self.serve_video(True)

        def log_message(self, format, *args):
            pass

        def serve_video(self, send_body):
            if self.path != route:
                self.send_error(404)
                return
            try:
                with closing(xbmcvfs.File(path)) as video:
                    size = video.size()
                    requested = self.headers.get("Range")
                    start, end = 0, size - 1
                    if requested:
                        match = re.fullmatch(r"bytes=([0-9]+)-([0-9]*)", requested)
                        if not match:
                            self.send_error(416)
                            return
                        start = int(match[1])
                        if match[2]:
                            end = min(end, int(match[2]))
                    if not 0 <= start <= end or video.seek(start, os.SEEK_SET) != start:
                        self.send_error(416)
                        return
                    remaining = end - start + 1
                    self.send_response(206 if requested else 200)
                    self.send_header("Accept-Ranges", "bytes")
                    self.send_header("Content-Length", str(remaining))
                    if requested:
                        self.send_header("Content-Range", f"bytes {start}-{end}/{size}")
                    self.end_headers()
                    while send_body and remaining:
                        chunk = video.readBytes(min(remaining, 128 * 1024))
                        if not chunk:
                            break
                        self.wfile.write(chunk)
                        remaining -= len(chunk)
            except (OSError, RuntimeError):
                self.close_connection = True

    with ThreadingHTTPServer(("127.0.0.1", 0), VideoRequest) as server:
        thread = Thread(target=server.serve_forever, kwargs={"poll_interval": 0.1}, daemon=True)
        thread.start()
        try:
            yield f"http://127.0.0.1:{server.server_port}{route}"
        finally:
            server.shutdown()
            thread.join()


def extract_image(executable, source, start, duration, timeout, keep_generating):
    video_filter = (
        f"fps=2,scale={IMAGE_WIDTH}:-2,format=yuv420p,"
        "blackframe=amount=0:threshold=24,"
        "metadata=mode=select:key=lavfi.blackframe.pblack:function=less:value=98"
    )
    command = [
        executable, "-hide_banner", "-loglevel", "error", "-nostdin",
        "-ss", f"{start:.3f}", "-t", f"{duration:.3f}", "-threads", "2", "-i", source,
        "-map", "0:V:0", "-an", "-sn", "-dn", "-filter_threads", "1",
        "-vf", video_filter, "-frames:v", "1", "-threads", "1", "-f", "image2pipe",
        "-c:v", "mjpeg", "-q:v", "4", "pipe:1",
    ]
    deadline = monotonic() + timeout
    try:
        with subprocess.Popen(
            command, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL,
            creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
        ) as process:
            try:
                while keep_generating():
                    remaining = deadline - monotonic()
                    if remaining <= 0:
                        xbmc.log("E.M.P. Scope: FFmpeg-Kapitelbild hat das Zeitlimit erreicht",
                                 xbmc.LOGDEBUG)
                        return b""
                    try:
                        image, _ = process.communicate(timeout=min(remaining, 0.25))
                    except subprocess.TimeoutExpired:
                        continue
                    if process.returncode:
                        return b""
                    break
                else:
                    return b""
            finally:
                if process.poll() is None:
                    process.kill()
                    process.communicate()
    except OSError:
        return b""
    return image if image.startswith(b"\xff\xd8") and image.endswith(b"\xff\xd9") else b""


def save_image(destination, image):
    path = None
    try:
        with tempfile.NamedTemporaryFile(dir=destination.parent, delete=False) as output:
            path = Path(output.name)
            output.write(image)
        os.replace(path, destination)
    finally:
        if path is not None:
            path.unlink(missing_ok=True)


def fill_chapter_images(path, chapters, runtime, *, on_progress=None, keep_generating=None,
                        capture=True):
    keep_generating = keep_generating or (lambda: True)
    executable = ffmpeg_path() if capture else None
    result = list(chapters)
    directory = Path(xbmcvfs.translatePath(
        "special://profile/addon_data/script.embuary.scope.detailansicht/chapters"
    ))
    try:
        directory.mkdir(parents=True, exist_ok=True)
        stat = xbmcvfs.Stat(path)
        identity = f"{path}\0{stat.st_size()}\0{stat.st_mtime()}"
        pending = []
        for index, (ticks, name, image) in enumerate(chapters):
            if image:
                continue
            end = chapters[index + 1][0] if index + 1 < len(chapters) else runtime
            available = (end - ticks) / TICKS_PER_SECOND if end is not None else 12
            if available < 0.75:
                if index + 1 < len(chapters) or ticks < 2 * TICKS_PER_SECOND:
                    continue
                # A final marker can sit at EOF; sample just before it.
                boundary = min(ticks, end) / TICKS_PER_SECOND
                if boundary < 2:
                    continue
                start = boundary - 2
                duration = 1.5
            else:
                offset = min(1.0, available / 4)
                start = ticks / TICKS_PER_SECOND + offset
                duration = min(10.0, available - offset)
            key = hashlib.sha256(f"{identity}\0{ticks}\0{end}".encode()).hexdigest()
            destination = directory / f"{key}.jpg"
            if destination.is_file():
                result[index] = (ticks, name, str(destination))
            else:
                pending.append((index, start, duration, destination))

        if on_progress:
            on_progress(result)
        if executable and pending and keep_generating():
            timeout = SMB_CHAPTER_TIMEOUT if path.startswith("smb://") else CHAPTER_TIMEOUT
            with video_input(path) as source:
                for index, start, duration, destination in pending:
                    if not keep_generating():
                        break
                    image = extract_image(executable, source, start, duration, timeout,
                                          keep_generating)
                    if image:
                        save_image(destination, image)
                        ticks, name, _ = result[index]
                        result[index] = (ticks, name, str(destination))
                        if on_progress:
                            on_progress(result)
    except (OSError, RuntimeError):
        pass
    return result
