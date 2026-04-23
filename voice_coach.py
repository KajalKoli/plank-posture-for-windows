"""
Voice coach: plays spoken corrections via Google TTS + pygame.

Architecture
------------
- A background worker thread serialises all speech so clips never overlap.
- Per-issue cooldowns prevent the same note from repeating too quickly.
- The queue is capped at 1: if a clip is already queued, new alerts are dropped
  rather than stacking up.
- TTS generation happens in worker thread to avoid blocking main loop.
- Audio is cached to avoid re-generating the same messages.
"""

import queue
import tempfile
import threading
import time
from pathlib import Path

import pygame
from gtts import gTTS

class VoiceCoach:
    """
    Thread-safe voice alert manager using Google TTS + pygame audio.

    Usage
    -----
    coach = VoiceCoach()
    coach.alert("hip_low", "Tighten your core!", cooldown=4.0)
    ...
    coach.stop()
    """

    def __init__(self) -> None:
        self._queue: queue.Queue[str | None] = queue.Queue(maxsize=1)
        self._cooldowns: dict[str, float] = {}
        self._lock = threading.Lock()
        self._audio_cache: dict[str, str] = {}  # Cache: text -> temp audio file path
        self._tmp_dir = Path(tempfile.gettempdir()) / "plank_coach_audio"
        self._tmp_dir.mkdir(exist_ok=True)

        # Initialize pygame mixer for audio playback
        try:
            pygame.mixer.init()
            print("[VoiceCoach] Pygame mixer initialized")
        except Exception as e:
            print(f"[VoiceCoach] Pygame init error: {e}")

        self._worker = threading.Thread(
            target=self._run, daemon=True, name="voice-worker"
        )
        self._worker.start()

    # ------------------------------------------------------------------
    # Public interface
    # ------------------------------------------------------------------

    def alert(self, issue_key: str, message: str, cooldown: float = 4.0) -> bool:
        """
        Attempt to speak *message* if *issue_key* is not in cooldown.

        Returns True if the message was queued, False if suppressed.
        """
        now = time.monotonic()
        with self._lock:
            if now - self._cooldowns.get(issue_key, 0.0) < cooldown:
                print(f"[VoiceCoach] Alert suppressed (cooldown): {issue_key}")
                return False
            self._cooldowns[issue_key] = now
        try:
            self._queue.put_nowait(message)
            print(f"[VoiceCoach] Alert queued: {message}")
            return True
        except queue.Full:
            return False

    def stop(self) -> None:
        """Signal the worker to stop after the current clip finishes."""
        try:
            self._queue.put_nowait(None)
        except queue.Full:
            pass

    # ------------------------------------------------------------------
    # Worker
    # ------------------------------------------------------------------

    def _run(self) -> None:
        """Main worker loop: wait for messages and play audio."""
        while True:
            item = self._queue.get()
            if item is None:
                break
            self._speak(item)

    def _speak(self, text: str) -> None:
        """Generate TTS audio and play it."""
        print(f"[VoiceCoach] Speaking: {text}")
        try:
            # Check cache first
            if text not in self._audio_cache:
                # Generate audio file
                audio_path = self._tmp_dir / f"{hash(text) & 0x7fffffff}.mp3"
                if not audio_path.exists():
                    print(f"[VoiceCoach] Generating audio...")
                    tts = gTTS(text=text, lang='en', slow=False)
                    tts.save(str(audio_path))
                    print(f"[VoiceCoach] Audio saved to {audio_path}")
                self._audio_cache[text] = str(audio_path)

            # Play the audio
            audio_file = self._audio_cache[text]
            pygame.mixer.music.load(audio_file)
            pygame.mixer.music.play()
            print(f"[VoiceCoach] Playing audio...")
            
            # Wait for audio to finish
            while pygame.mixer.music.get_busy():
                time.sleep(0.1)
            print(f"[VoiceCoach] Audio finished")

        except Exception as exc:
            print(f"[VoiceCoach] TTS error: {exc}")



