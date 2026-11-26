# AI Chatter

Two AI voices, **Ash** and **Coral**, chatting out loud about nothing in particular:
clouds, tea, missing socks. It goes on until you stop it. They never name real people,
places, brands or news. About every seven lines one of them mentions, in their own words,
that sleep is important and Joe is trying to sleep.

- The words come from an OpenAI chat model (`gpt-4o-mini` by default).
- The voices come from OpenAI text-to-speech (`gpt-4o-mini-tts`), and each AI has its own
  voice. Both are told to speak softly and calmly.
- The next line is written and voiced while the current one plays, so the gaps stay short.

## Setup (once)

You need Python 3.9 or newer and an OpenAI API key from https://platform.openai.com/api-keys.

```bash
cd ai-chatter
pip install -r requirements.txt
```

On Linux, `sounddevice` also needs PortAudio: `sudo apt install libportaudio2`.
Windows and macOS need nothing extra.

## Run

Linux / macOS:

```bash
export OPENAI_API_KEY="sk-..."
python3 chatter.py
```

Windows (PowerShell):

```powershell
$env:OPENAI_API_KEY="sk-..."
python chatter.py
```

Press **Ctrl+C** to stop.

## Options

| Option | Default | What it does |
|---|---|---|
| `--turns N` | 0 (forever) | Stop after N lines |
| `--text-only` | off | Print the conversation, no audio (cheaper) |
| `--sleep-every N` | 7 | About how many lines between sleep / Joe reminders |
| `--volume X` | 0.8 | Playback volume, 0.0 to 1.0 |
| `--pause S` | 0.6 | Seconds of silence between lines |
| `--memory N` | 12 | How many recent lines each AI remembers |
| `--chat-model M` | gpt-4o-mini | OpenAI chat model |
| `--tts-model M` | gpt-4o-mini-tts | OpenAI speech model (`tts-1` also works, without the soft-voice style) |

To change names, voices or personalities, edit the `SPEAKERS` list at the top of
`chatter.py`. OpenAI voices include alloy, ash, ballad, coral, echo, fable, nova, onyx,
sage, shimmer and verse.

## Cost

Each line is one short chat request plus a few seconds of speech, a fraction of a cent.
If it runs all day, it adds up. Use `--turns` or set a monthly spending limit in your
OpenAI account.
