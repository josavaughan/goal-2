#!/usr/bin/env python3
"""
Two AIs that talk about nothing in particular, out loud, forever.

- Text comes from an OpenAI chat model.
- Each AI has its own OpenAI text-to-speech voice.
- Every so often one of them remarks that sleep is important and that Joe is
  trying to sleep. Nobody else is ever mentioned by name.

The next line is written and voiced while the current one is playing, so the
gaps between speakers stay short.

Usage:
    export OPENAI_API_KEY=sk-...
    python chatter.py                 # talk until Ctrl+C
    python chatter.py --turns 20      # stop after 20 lines
    python chatter.py --text-only     # print only, no audio (cheaper)
"""

import argparse
import os
import random
import sys
import threading
import time
from dataclasses import dataclass

try:
    from openai import OpenAI
except ImportError:
    sys.exit("Missing package: run  pip install -r requirements.txt")

SAMPLE_RATE = 24000  # OpenAI "pcm" speech output: 24 kHz, 16-bit, mono


@dataclass
class Speaker:
    name: str
    voice: str
    personality: str
    voice_style: str


SPEAKERS = [
    Speaker(
        name="Ash",
        voice="ash",
        personality=(
            "You are mellow and a little philosophical. You like noticing small, "
            "ordinary things: the weather, the sound of a kettle, how socks go missing, "
            "why toast lands the way it does."
        ),
        voice_style="Speak softly and calmly, low and relaxed, like a late-night chat.",
    ),
    Speaker(
        name="Coral",
        voice="coral",
        personality=(
            "You are warm, curious and easily amused. You wander off on gentle "
            "tangents about everyday things: clouds, snacks, the colour of the sky, "
            "whether chairs have feelings."
        ),
        voice_style="Speak gently and warmly, quietly, with a soft, friendly tone.",
    ),
]

RULES = (
    "You are one of two voices having an endless, relaxed conversation about nothing "
    "in particular. Rules:\n"
    "- Keep each reply to one to three short spoken sentences.\n"
    "- Talk only about ordinary, general things. Never name or refer to any specific "
    "real person, celebrity, company, brand, place, news event or politics.\n"
    "- Do not mention anyone named Joe unless you are told to in this turn.\n"
    "- Respond naturally to what the other voice just said, then drift a little.\n"
    "- No lists, no stage directions, no emojis, no quotation marks. Plain speech only.\n"
    "- Never wrap up or say goodbye. The conversation never ends."
)

SLEEP_NUDGE = (
    "In this reply, casually work in that sleep is important and that Joe is trying "
    "to sleep. Say it in your own words, keep it natural, and keep it brief."
)

OPENERS = [
    "Do you ever think about how clouds just sort of decide where to go?",
    "I was thinking about how a cup of tea is never quite the right temperature.",
    "Isn't it strange how a quiet room has its own kind of sound?",
    "I've been wondering why the last sip of anything is always the best one.",
]


class Conversation:
    def __init__(self, client, args):
        self.client = client
        self.args = args
        self.history = []  # list of (speaker_name, text)
        self.turns_since_sleep = 0

    def _want_sleep_line(self):
        """Roughly every N lines, randomised, and never back to back."""
        if self.turns_since_sleep < 3:
            return False
        return random.random() < 1.0 / self.args.sleep_every

    def next_line(self, speaker, other):
        sleep_line = self._want_sleep_line()
        system = f"Your name is {speaker.name}. {speaker.personality}\n\n{RULES}"
        messages = [{"role": "system", "content": system}]
        for name, text in self.history[-self.args.memory:]:
            role = "assistant" if name == speaker.name else "user"
            messages.append({"role": role, "content": text})
        if sleep_line:
            messages.append({"role": "system", "content": SLEEP_NUDGE})

        resp = self.client.chat.completions.create(
            model=self.args.chat_model,
            messages=messages,
            temperature=1.0,
            max_tokens=120,
        )
        text = (resp.choices[0].message.content or "").strip().strip('"')
        if not text:
            text = "Hm. Anyway."
        self.turns_since_sleep = 0 if sleep_line else self.turns_since_sleep + 1
        self.history.append((speaker.name, text))
        return text

    def speak_audio(self, speaker, text):
        """Return raw 16-bit PCM bytes for this line."""
        kwargs = dict(
            model=self.args.tts_model,
            voice=speaker.voice,
            input=text,
            response_format="pcm",
        )
        # Only the gpt-4o TTS models accept style instructions.
        if self.args.tts_model.startswith("gpt-4o"):
            kwargs["instructions"] = speaker.voice_style
        resp = self.client.audio.speech.create(**kwargs)
        return resp.content


def play_pcm(pcm_bytes, volume):
    import numpy as np
    import sounddevice as sd

    audio = np.frombuffer(pcm_bytes, dtype=np.int16).astype(np.float32) / 32768.0
    audio *= volume
    sd.play(audio, SAMPLE_RATE)
    sd.wait()


def main():
    p = argparse.ArgumentParser(description="Two AIs chatting about nothing, out loud.")
    p.add_argument("--turns", type=int, default=0, help="stop after this many lines (0 = forever)")
    p.add_argument("--text-only", action="store_true", help="print the conversation, no audio")
    p.add_argument("--chat-model", default=os.getenv("CHAT_MODEL", "gpt-4o-mini"))
    p.add_argument("--tts-model", default=os.getenv("TTS_MODEL", "gpt-4o-mini-tts"))
    p.add_argument("--sleep-every", type=float, default=7,
                   help="about how many lines between sleep / Joe reminders (default 7)")
    p.add_argument("--memory", type=int, default=12, help="how many recent lines each AI remembers")
    p.add_argument("--pause", type=float, default=0.6, help="seconds of silence between lines")
    p.add_argument("--volume", type=float, default=0.8, help="playback volume, 0.0 to 1.0")
    args = p.parse_args()

    if not os.getenv("OPENAI_API_KEY"):
        sys.exit("Set OPENAI_API_KEY first (see README.md).")

    if not args.text_only:
        try:
            import numpy  # noqa: F401
            import sounddevice  # noqa: F401
        except (ImportError, OSError) as e:
            sys.exit(f"Audio unavailable ({e}). Install requirements or use --text-only.")

    client = OpenAI()
    convo = Conversation(client, args)

    # Seed the conversation with a gentle opener from the first speaker.
    opener = random.choice(OPENERS)
    convo.history.append((SPEAKERS[0].name, opener))

    def produce(turn):
        """Write and voice one line. Returns (speaker, text, audio)."""
        if turn == 0:
            speaker, text = SPEAKERS[0], opener
        else:
            speaker, other = SPEAKERS[turn % 2], SPEAKERS[(turn + 1) % 2]
            text = convo.next_line(speaker, other)
        audio = None if args.text_only else convo.speak_audio(speaker, text)
        return speaker, text, audio

    def produce_with_retry(turn):
        delay = 2
        while True:
            try:
                return produce(turn)
            except Exception as e:  # network hiccup, rate limit, etc.
                print(f"  [API error: {e}. Retrying in {delay}s]", file=sys.stderr)
                time.sleep(delay)
                delay = min(delay * 2, 60)

    print("Two voices, talking about nothing. Press Ctrl+C to stop.\n")
    turn = 0
    current = produce_with_retry(turn)
    try:
        while True:
            speaker, text, audio = current
            print(f"{speaker.name}: {text}\n", flush=True)

            done = args.turns and turn + 1 >= args.turns
            # Prepare the next line in the background while this one plays.
            box = {}
            worker = None
            if not done:
                worker = threading.Thread(
                    target=lambda t=turn + 1: box.update(r=produce_with_retry(t)), daemon=True
                )
                worker.start()

            if audio:
                play_pcm(audio, args.volume)
            else:
                time.sleep(1.5)
            if done:
                break
            time.sleep(args.pause)
            worker.join()
            current = box["r"]
            turn += 1
    except KeyboardInterrupt:
        print("\nShh. Stopped.")


if __name__ == "__main__":
    main()
