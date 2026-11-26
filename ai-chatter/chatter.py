#!/usr/bin/env python3
"""
Two AIs that talk about nothing in particular, out loud, forever.

- Text comes from an OpenAI chat model.
- Each AI has its own OpenAI text-to-speech voice.
- Every so often one of them remarks that sleep is important and that Joe is
  trying to sleep. Nobody else is ever mentioned by name.

The next line is written and voiced while the current one is playing, so the
gaps between speakers stay short.

Usage (Bazzite / Linux):
    ./run.sh                          # talk until Ctrl+C
    ./run.sh --turns 20               # stop after 20 lines
    ./run.sh --text-only              # print only, no audio (cheaper)
"""

import argparse
import getpass
import glob
import array
import os
import random
import shutil
import subprocess
import sys
import tempfile
import threading
import time
import wave
from dataclasses import dataclass

try:
    from openai import OpenAI
except ImportError:
    sys.exit("Missing the openai package. Start the program with ./run.sh")

# ---------------------------------------------------------------------------
# Your OpenAI key goes between the quotes, e.g. OPENAI_API_KEY = "sk-abc123..."
# Do not push this file to GitHub with the key in it.
OPENAI_API_KEY = ""
# ---------------------------------------------------------------------------

# Prices used for the cost estimate (US dollars), for the default models.
# Check https://platform.openai.com/docs/pricing if OpenAI changes them.
CHAT_IN_PER_M = 0.15     # gpt-4o-mini, per 1M input tokens
CHAT_OUT_PER_M = 0.60    # gpt-4o-mini, per 1M output tokens
TTS_TEXT_PER_M = 0.60    # gpt-4o-mini-tts, per 1M text input tokens
TTS_PER_MINUTE = 0.015   # gpt-4o-mini-tts, per minute of speech produced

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
        self.cost = 0.0  # estimated dollars spent so far
        self.lock = threading.Lock()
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
        usage = getattr(resp, "usage", None)
        tin = getattr(usage, "prompt_tokens", None) or sum(len(m["content"]) for m in messages) // 4
        tout = getattr(usage, "completion_tokens", None) or 40
        self._add_cost(tin * CHAT_IN_PER_M / 1e6 + tout * CHAT_OUT_PER_M / 1e6)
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
        audio = resp.content
        seconds = len(audio) / (SAMPLE_RATE * 2)
        text_tokens = (len(text) + len(kwargs.get("instructions", ""))) // 4
        self._add_cost(seconds / 60 * TTS_PER_MINUTE + text_tokens * TTS_TEXT_PER_M / 1e6)
        return audio

    def _add_cost(self, dollars):
        with self.lock:
            self.cost += dollars


def _to_wav(pcm_bytes, volume):
    """Scale raw 16-bit PCM by volume and wrap it in a WAV file. Returns the path."""
    samples = array.array("h")
    samples.frombytes(pcm_bytes[: len(pcm_bytes) // 2 * 2])
    if volume != 1.0:
        for i, v in enumerate(samples):
            samples[i] = max(-32768, min(32767, int(v * volume)))
    fd, path = tempfile.mkstemp(suffix=".wav", prefix="ai-chatter-")
    os.close(fd)
    with wave.open(path, "wb") as w:
        w.setnchannels(1)
        w.setsampwidth(2)
        w.setframerate(SAMPLE_RATE)
        w.writeframes(samples.tobytes())
    return path


# Players tried in order. pw-play (PipeWire) is built into Bazzite and Fedora.
PLAYERS = [
    ["pw-play"],
    ["paplay"],
    ["aplay", "-q"],
    ["ffplay", "-nodisp", "-autoexit", "-loglevel", "quiet"],
    ["afplay"],  # macOS
]


def find_player():
    if sys.platform == "win32":
        return "winsound"
    for cmd in PLAYERS:
        if shutil.which(cmd[0]):
            return cmd
    return None


def play_pcm(pcm_bytes, volume, player):
    path = _to_wav(pcm_bytes, volume)
    try:
        if player == "winsound":
            import winsound
            winsound.PlaySound(path, winsound.SND_FILENAME)
        else:
            subprocess.run(player + [path], check=False,
                           stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    finally:
        try:
            os.remove(path)
        except OSError:
            pass


HERE = os.path.dirname(os.path.abspath(__file__))
KEY_FILE = os.path.join(HERE, "openai_key.txt")
KEY_PLACES = [KEY_FILE, os.path.expanduser("~/.config/ai-chatter/openai_key.txt")]


def _clean_key(text):
    return text.replace("\ufeff", "").strip().strip("'\"").strip()


def load_api_key():
    """Find the OpenAI key; if there is none, ask for it once and save it."""
    key = _clean_key(OPENAI_API_KEY) or _clean_key(os.getenv("OPENAI_API_KEY", ""))
    if key:
        return key
    for path in KEY_PLACES:
        if os.path.isfile(path):
            with open(path, encoding="utf-8", errors="ignore") as f:
                key = _clean_key(f.read())
            if key:
                return key
            print(f"{path} is empty.")

    print("No OpenAI key found. Looked in:")
    for path in KEY_PLACES:
        print(f"  {path}")
    near = [f for d in (HERE, os.path.expanduser("~"))
            for f in glob.glob(os.path.join(d, "*key*")) if f not in KEY_PLACES]
    if near:
        print("Similar files that are not being used:")
        for f in near:
            print(f"  {f}")

    if not sys.stdin.isatty():
        sys.exit("Put your key in the first file listed above and run again.")
    key = _clean_key(getpass.getpass(
        "\nPaste your OpenAI key (starts with sk-) and press Enter.\n"
        "Nothing shows while you paste; that is normal.\nKey: "))
    if not key:
        sys.exit("No key entered.")
    if not key.startswith("sk-"):
        print("Warning: OpenAI keys normally start with sk-. Using it anyway.")
    fd = os.open(KEY_FILE, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
    with os.fdopen(fd, "w") as f:
        f.write(key + "\n")
    print(f"Saved to {KEY_FILE}. You will not be asked again.\n")
    return key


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
    p.add_argument("--hours", type=float, default=0, help="stop after this many hours (0 = no limit)")
    p.add_argument("--max-cost", type=float, default=0,
                   help="stop once estimated spend reaches this many dollars (0 = no limit)")
    p.add_argument("--volume", type=float, default=0.8, help="playback volume, 0.0 to 1.0")
    args = p.parse_args()

    api_key = load_api_key()

    player = None
    if not args.text_only:
        player = find_player()
        if not player:
            sys.exit("No audio player found (looked for pw-play, paplay, aplay, ffplay). "
                     "Use --text-only, or install one.")

    client = OpenAI(api_key=api_key)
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

    limits = []
    if args.hours:
        limits.append(f"{args.hours:g} hours")
    if args.max_cost:
        limits.append(f"${args.max_cost:.2f}")
    print("Two voices, talking about nothing. Press Ctrl+C to stop.")
    print(f"Stops at: {', '.join(limits)}.\n" if limits else "\n")
    started = time.time()

    def summary(reason):
        mins = (time.time() - started) / 60
        print(f"\n{reason} {turn + 1} lines, {mins:.0f} minutes, "
              f"about ${convo.cost:.2f} spent (estimate; your OpenAI usage page has the real figure).")

    turn = 0
    current = produce_with_retry(turn)
    try:
        while True:
            speaker, text, audio = current
            mins = (time.time() - started) / 60
            print(f"{speaker.name}: {text}\n    [{mins:.0f} min, about ${convo.cost:.2f} so far]\n",
                  flush=True)

            done = bool(
                (args.turns and turn + 1 >= args.turns)
                or (args.hours and time.time() - started >= args.hours * 3600)
                or (args.max_cost and convo.cost >= args.max_cost)
            )
            # Prepare the next line in the background while this one plays.
            box = {}
            worker = None
            if not done:
                worker = threading.Thread(
                    target=lambda t=turn + 1: box.update(r=produce_with_retry(t)), daemon=True
                )
                worker.start()

            if audio:
                play_pcm(audio, args.volume, player)
            else:
                time.sleep(1.5)
            if done:
                summary("Done.")
                break
            time.sleep(args.pause)
            worker.join()
            current = box["r"]
            turn += 1
    except KeyboardInterrupt:
        summary("Shh. Stopped.")


if __name__ == "__main__":
    main()
