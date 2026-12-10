import queue
import threading

_speech_queue = queue.Queue()
_worker_started = False
_worker_lock = threading.Lock()


def _speech_worker():
    speaker = None
    try:
        from accessible_output2.outputs.auto import Auto
        speaker = Auto()
    except Exception:
        speaker = None

    while True:
        text = _speech_queue.get()
        if text is None:
            break
        if speaker is not None:
            try:
                speaker.output(text)
            except Exception:
                pass


def _ensure_worker():
    global _worker_started
    if _worker_started:
        return
    with _worker_lock:
        if not _worker_started:
            threading.Thread(target=_speech_worker, daemon=True).start()
            _worker_started = True


def speak(text):
    """Озвучка текста через accessible_output2"""
    if not text:
        return
    _ensure_worker()
    # Keep queue fresh so rapid navigation doesn't build up stale speech
    while _speech_queue.qsize() > 3:
        try:
            _speech_queue.get_nowait()
        except queue.Empty:
            break
    _speech_queue.put(str(text))
