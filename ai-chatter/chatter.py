#!/usr/bin/env python3
"""
Three AI voices, Ash, Coral and Coral's Mom, talking quietly and endlessly about
ordinary things, out loud.

- Text comes from an OpenAI chat model; each voice has its own OpenAI TTS voice.
- The talk leans positive: gratitude, kindness, patience, hope, rest.
- Every so often one of them thanks God or Jesus, or says a good deed they are
  discussing is what Jesus wants us to do.
- Every so often one of them says sleep is important and Joe is trying to sleep.
- Every line is checked before it is spoken. Lines about dreams, nightmares, fear,
  illness, death or anything dark, or about Joe outside the reminder, are rewritten.
- Spending is paced to TARGET_DOLLARS_PER_HOUR by waiting longer between lines.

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
import re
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


# Spending pace. The program waits between lines as needed so the average spend
# never goes above this many dollars per hour. 0.90 is the same pace the two-voice
# version ran at, so adding Mom and the line checker does not raise the cost.
TARGET_DOLLARS_PER_HOUR = 0.90
FAITH_EVERY = 6  # about how many lines between faith remarks


@dataclass
class Speaker:
    name: str
    voice: str
    personality: str
    voice_style: str


SPEAKERS = [
    Speaker(
        name="Ash",
        voice="onyx",
        personality=(
            "You are mellow and a little philosophical, a close family friend of Coral "
            "and her mother. You like noticing small, ordinary things: the weather, the "
            "sound of a kettle, how socks go missing, why toast lands the way it does."
        ),
        voice_style=(
            "Speak as a middle-aged Black American man with a deep, warm, resonant "
            "baritone. Natural, dignified and kind, never exaggerated or a caricature. "
            "Soft, calm and unhurried, like a late-night talk with family."
        ),
    ),
    Speaker(
        name="Coral",
        voice="coral",
        personality=(
            "You are warm, curious and easily amused. Mom, the third voice, is your "
            "mother, and you call her Mom. You wander off on gentle tangents about "
            "everyday things: clouds, snacks, the colour of the sky, whether chairs "
            "have feelings."
        ),
        voice_style="Speak gently and warmly, quietly, with a soft, friendly tone.",
    ),
    Speaker(
        name="Mom",
        voice="sage",
        personality=(
            "You are Coral's mother: warm, patient, wise and encouraging. You call Coral "
            "sweetheart or by name. You are fond of Ash. You gently notice the good in "
            "things, offer quiet encouragement, and like to share a simple, kind "
            "observation about life."
        ),
        voice_style=(
            "Speak as an older, motherly woman: slow, soft, warm and soothing, "
            "like talking quietly at bedtime."
        ),
    ),
]

RULES = (
    "You are one of three voices, Ash, Coral and Mom, having an endless, relaxed "
    "conversation about ordinary, everyday things. Rules:\n"
    "- Keep each reply to one to three short spoken sentences.\n"
    "- Lean toward the positive: gratitude, kindness, patience, hope, forgiveness, "
    "rest, contentment, and being gentle with yourself and others.\n"
    "- Keep everything calm, safe and pleasant. Never mention dreams, nightmares, "
    "fear, danger, illness, injury, death, sadness, conflict or anything dark or "
    "unsettling.\n"
    "- Talk only about ordinary, general things. Never name or refer to any specific "
    "real person, celebrity, company, brand, place, news event or politics.\n"
    "- Do not mention anyone named Joe unless you are told to in this turn.\n"
    "- Respond naturally to what was just said, then drift a little.\n"
    "- Do not start your reply with your own name. No lists, no stage directions, "
    "no emojis, no quotation marks. Plain speech only.\n"
    "- Never wrap up or say goodbye. The conversation never ends."
)

SLEEP_NUDGE = (
    "In this reply, casually work in that sleep is important and that Joe is trying "
    "to sleep. Say it in your own words, keep it natural, gentle and brief."
)

FAITH_NUDGES = [
    "In this reply, gently and sincerely thank God for something simple and good "
    "connected to what you are talking about. Keep it natural and brief.",
    "In this reply, gently and sincerely express gratitude to Jesus for something "
    "simple and good connected to what you are talking about. Keep it natural and brief.",
    "In this reply, connect a kind or good action that fits the conversation (such as "
    "kindness, patience, honesty, forgiveness, generosity or helping someone) to it "
    "being what Jesus wants us to do. Keep it warm, natural and brief.",
]

# King James Version verses, quoted word for word when a verse turn comes up.
# (reference as spoken, text). About half of the faith remarks are one of these.
KJV_VERSES = [
    ("Psalm 4, verse 8", "I will both lay me down in peace, and sleep: for thou, LORD, "
     "only makest me dwell in safety."),
    ("Psalm 23, verses 1 and 2", "The LORD is my shepherd; I shall not want. He maketh me "
     "to lie down in green pastures: he leadeth me beside the still waters."),
    ("Psalm 46, verse 10", "Be still, and know that I am God."),
    ("Psalm 107, verse 1", "O give thanks unto the LORD, for he is good: for his mercy "
     "endureth for ever."),
    ("Psalm 118, verse 24", "This is the day which the LORD hath made; we will rejoice and "
     "be glad in it."),
    ("Isaiah 26, verse 3", "Thou wilt keep him in perfect peace, whose mind is stayed on "
     "thee: because he trusteth in thee."),
    ("Lamentations 3, verses 22 and 23", "It is of the LORD's mercies that we are not "
     "consumed, because his compassions fail not. They are new every morning: great is "
     "thy faithfulness."),
    ("Numbers 6, verses 24 through 26", "The LORD bless thee, and keep thee: The LORD make "
     "his face shine upon thee, and be gracious unto thee: The LORD lift up his "
     "countenance upon thee, and give thee peace."),
    ("Micah 6, verse 8", "He hath shewed thee, O man, what is good; and what doth the LORD "
     "require of thee, but to do justly, and to love mercy, and to walk humbly with thy God?"),
    ("Matthew 5, verse 9", "Blessed are the peacemakers: for they shall be called the "
     "children of God."),
    ("Matthew 7, verse 12", "Therefore all things whatsoever ye would that men should do "
     "to you, do ye even so to them: for this is the law and the prophets."),
    ("Matthew 11, verse 28", "Come unto me, all ye that labour and are heavy laden, and I "
     "will give you rest."),
    ("John 14, verse 27", "Peace I leave with you, my peace I give unto you."),
    ("1 Corinthians 13, verse 4", "Charity suffereth long, and is kind."),
    ("Galatians 5, verses 22 and 23", "But the fruit of the Spirit is love, joy, peace, "
     "longsuffering, gentleness, goodness, faith, meekness, temperance: against such "
     "there is no law."),
    ("Ephesians 4, verse 32", "And be ye kind one to another, tenderhearted, forgiving one "
     "another, even as God for Christ's sake hath forgiven you."),
    ("Philippians 4, verse 7", "And the peace of God, which passeth all understanding, "
     "shall keep your hearts and minds through Christ Jesus."),
    ("Colossians 3, verse 15", "And let the peace of God rule in your hearts, to the which "
     "also ye are called in one body; and be ye thankful."),
    ("1 John 4, verse 7", "Beloved, let us love one another: for love is of God; and every "
     "one that loveth is born of God, and knoweth God."),
]

VERSE_NUDGE = (
    "In this reply, quote this verse from the King James Bible exactly, word for word, "
    "and say where it is from, for example 'as {ref} says'. You may add one short, warm "
    "sentence of your own connecting it to the conversation.\n{ref}: {text}"
)


def _words(text):
    return re.sub(r"[^a-z0-9' ]+", " ", text.lower().replace("\u2019", "'")).split()


def contains_verse(line, verse):
    """True if the line contains the verse word for word (ignoring punctuation and case)."""
    return " ".join(_words(verse)) in " ".join(_words(line))


FAITH_LIMITS = (
    "Keep any faith remarks within mainstream Christian belief: loving, hopeful and "
    "gentle. No denominational disputes, no sin, hell, judgment or fear. Quote the "
    "Bible only when you are given a verse to quote in this turn, and then quote it "
    "exactly as given."
)

# Lines containing any of these are thrown out and rewritten before being spoken.
BANNED = re.compile(
    r"\b(dream\w*|nightmare\w*|fear\w*|afraid|scar(y|ed|es|ing)|terrif\w*|horr\w*|"
    r"frighten\w*|monster\w*|ghost\w*|demon\w*|devil\w*|hell|sin|sins|sinful|sinner\w*|"
    r"judg\w*|death|dead|die|dies|dying|kill\w*|blood\w*|sick\w*|ill|illness\w*|"
    r"disease\w*|hospital\w*|pain\w*|hurt\w*|injur\w*|danger\w*|war|wars|dark\w*|"
    r"sad|sadness|lonely|loneliness|grief|griev\w*|cry|cries|crying|anxi\w*|panic\w*|"
    r"worr\w*|threat\w*|weapon\w*|gun\w*|evil|punish\w*|creep\w*|shadow\w*)\b",
    re.IGNORECASE,
)
JOE = re.compile(r"\bjoe\b", re.IGNORECASE)

# Spoken if the AI cannot produce an acceptable line after a few tries.
SAFE_LINES = [
    "It's nice, isn't it, just being quiet together for a moment.",
    "I'm grateful for simple things tonight, like a soft blanket and a calm room.",
    "There's something peaceful about a slow evening.",
    "A little kindness goes a long way, I always think.",
]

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
        self.turns_since_faith = 0

    def _due(self, since, every):
        """Roughly every N lines, randomised, and never close together."""
        return since >= 3 and random.random() < 1.0 / every

    def next_line(self, speaker):
        sleep_line = self._due(self.turns_since_sleep, self.args.sleep_every)
        faith_line = not sleep_line and self._due(self.turns_since_faith, FAITH_EVERY)

        system = f"Your name is {speaker.name}. {speaker.personality}\n\n{RULES}\n{FAITH_LIMITS}"
        messages = [{"role": "system", "content": system}]
        for name, text in self.history[-self.args.memory:]:
            if name == speaker.name:
                messages.append({"role": "assistant", "content": text})
            else:
                messages.append({"role": "user", "content": f"{name}: {text}"})
        if sleep_line:
            messages.append({"role": "system", "content": SLEEP_NUDGE})
        verse = None
        if faith_line:
            if random.random() < 0.5:
                verse = self._next_verse()
                nudge = VERSE_NUDGE.format(ref=verse[0], text=verse[1])
            else:
                nudge = random.choice(FAITH_NUDGES)
            messages.append({"role": "system", "content": nudge})

        text = None
        for _ in range(3):
            candidate = self._ask(messages, max_tokens=200 if verse else 120)
            if candidate and self._acceptable(candidate, sleep_line, verse):
                text = candidate
                break
        if text is None:
            if verse:
                text = f"As {verse[0]} says: {verse[1]}"
            else:
                text = random.choice(SAFE_LINES)

        self.turns_since_sleep = 0 if sleep_line else self.turns_since_sleep + 1
        self.turns_since_faith = 0 if faith_line else self.turns_since_faith + 1
        # The Joe reminder is spoken but kept out of memory, so nobody builds on it.
        if not sleep_line:
            self.history.append((speaker.name, text))
        return text

    def _next_verse(self):
        """Go through every verse once, in random order, before repeating any."""
        if not getattr(self, "_verse_queue", None):
            self._verse_queue = random.sample(KJV_VERSES, len(KJV_VERSES))
        return self._verse_queue.pop()

    def _ask(self, messages, max_tokens=120):
        resp = self.client.chat.completions.create(
            model=self.args.chat_model,
            messages=messages,
            temperature=1.0,
            max_tokens=max_tokens,
        )
        usage = getattr(resp, "usage", None)
        tin = getattr(usage, "prompt_tokens", None) or sum(len(m["content"]) for m in messages) // 4
        tout = getattr(usage, "completion_tokens", None) or 40
        self._add_cost(tin * CHAT_IN_PER_M / 1e6 + tout * CHAT_OUT_PER_M / 1e6)
        text = (resp.choices[0].message.content or "").strip().strip('"')
        # Drop a leading "Name:" if the model added one.
        text = re.sub(r"^(Ash|Coral|Mom)\s*:\s*", "", text).strip()
        return text

    @staticmethod
    def _acceptable(text, sleep_line, verse=None):
        if verse and not contains_verse(text, verse[1]):
            return False  # misquoted or left out the verse
        if BANNED.search(text):
            return False
        if JOE.search(text) and not sleep_line:
            return False
        return True

    def speak_audio(self, speaker, text):
        """Return raw 16-bit PCM bytes for this line."""
        kwargs = dict(
            model=self.args.tts_model,
            voice=speaker.voice,
            input=text.replace("LORD", "Lord"),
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
            speaker = SPEAKERS[turn % len(SPEAKERS)]
            text = convo.next_line(speaker)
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
    print("Ash, Coral and Mom, talking quietly. Press Ctrl+C to stop.")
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
            worker.join()
            current = box["r"]
            # Wait at least --pause, and longer if needed to keep spending at
            # TARGET_DOLLARS_PER_HOUR (the cost so far already includes the next line).
            ahead = convo.cost / TARGET_DOLLARS_PER_HOUR * 3600 - (time.time() - started)
            time.sleep(max(args.pause, ahead))
            turn += 1
    except KeyboardInterrupt:
        summary("Shh. Stopped.")


if __name__ == "__main__":
    main()
