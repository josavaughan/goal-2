# AI Chatter

Three AI voices talking quietly, endlessly, about ordinary things: **Ash**, a calm family
friend with the deep, warm voice of a Black American man; **Coral**; and Coral's **Mom**, who is warm, slow and encouraging.

- The talk leans positive: gratitude, kindness, patience, hope, forgiveness and rest.
- About every six lines, one of them thanks God or Jesus for something simple and good,
  or says a kind act they are talking about is what Jesus wants us to do. It stays within
  mainstream Christian belief, gentle and hopeful, with no sin, hell or judgment.
- About half of those faith remarks quote a King James Bible verse word for word, from a
  list of 19 peaceful verses in `chatter.py` (`KJV_VERSES`). The program checks the
  quote against the verse text and rewrites the line if it is wrong. Add or remove
  verses in that list.
- About every seven lines, one of them says sleep is important and Joe is trying to
  sleep. That line is kept out of their memory so they do not build on it.
- Every line is checked by the program before it is spoken. A line that mentions dreams,
  nightmares, fear, danger, illness, death or anything dark, or mentions Joe outside the
  reminder, is thrown out and rewritten.
- Spending is held to about $0.90 an hour, the same pace as the original two-voice
  version. When needed, the program waits a few extra seconds between lines.

Words come from an OpenAI chat model (`gpt-4o-mini`) and voices from OpenAI
text-to-speech (`gpt-4o-mini-tts`). Ash uses the "onyx" voice, Coral "coral", and Mom
"sage". Names, voices and personalities are in the `SPEAKERS` list in `chatter.py`.

## Setup on Bazzite (once)

Bazzite already has everything the program needs (Python 3 and PipeWire's `pw-play`
for sound). Nothing gets layered with `rpm-ostree`, nothing is installed system-wide,
and no reboot is needed.

1. Get an OpenAI API key from https://platform.openai.com/api-keys.
2. Download this folder into your home directory, for example `~/ai-chatter`.
3. Open a terminal (Konsole) and run:

```bash
cd ~/ai-chatter
```

```bash
chmod +x run.sh
```

The first time you start it, the program asks you to paste your OpenAI key (nothing
shows while you paste; that is normal). It saves the key in `openai_key.txt` in this
folder, readable only by you, and does not ask again. `openai_key.txt` is listed in
`.gitignore`, so it is never committed.

To change the key later, delete `openai_key.txt` and run again.

## Run

```bash
./run.sh
```

The first run takes about a minute and asks for your key. It builds a private Python environment in
`~/.local/share/ai-chatter/venv` and installs the `openai` package there. Later runs
start right away. Press **Ctrl+C** to stop.

Options go after `./run.sh`, for example `./run.sh --turns 20 --volume 0.5`.

Sound plays through `pw-play` (PipeWire), so it goes to whatever output Bazzite is set
to. If that is missing, the program tries `paplay`, `aplay`, then `ffplay`. On macOS
it uses `afplay`, and on Windows the built-in `winsound` (run `python chatter.py` there).

To remove it completely, delete the folder and `~/.local/share/ai-chatter`.

## Options

| Option | Default | What it does |
|---|---|---|
| `--turns N` | 0 (forever) | Stop after N lines |
| `--hours N` | 0 (no limit) | Stop after N hours |
| `--max-cost D` | 0 (no limit) | Stop once the estimated spend reaches D dollars |
| `--text-only` | off | Print the conversation, no audio (cheaper) |
| `--sleep-every N` | 7 | About how many lines between sleep / Joe reminders |
| `--volume X` | 0.8 | Playback volume, 0.0 to 1.0 |
| `--pause S` | 0.6 | Seconds of silence between lines |
| `--memory N` | 12 | How many recent lines each AI remembers |
| `--chat-model M` | gpt-4o-mini | OpenAI chat model |
| `--tts-model M` | gpt-4o-mini-tts | OpenAI speech model (`tts-1` also works, without the soft-voice style) |

To change names, voices or personalities, edit the `SPEAKERS` list in `chatter.py`. OpenAI voices include alloy, ash, ballad, coral, echo, fable, nova, onyx,
sage, shimmer and verse.

## Cost

The program prints a running cost estimate under each line and a total when it stops.
With the default models it comes to about $0.003 per line, roughly $0.90 an hour.

For an overnight run that cannot go over budget, and that keeps the computer from
suspending (the screen can still turn off):

```bash
systemd-inhibit --what=sleep --why="AI Chatter" ./run.sh --hours 8 --max-cost 7
```

Each line is one short chat request plus a few seconds of speech, a fraction of a cent.
If it runs all day, it adds up. Use `--turns` or set a monthly spending limit in your
OpenAI account.
