# Screenshot organizer

Renames screenshots based on what they show, using a vision model that runs on your own computer.

`Screenshot 2026-11-02 111111.png` becomes `2026-11-02-python-terminal-numpy-import-error.png`

## Requirements

- Python 3 and Pillow: `pip install pillow`
- [LM Studio](https://lmstudio.ai) with its local server running and a vision model downloaded. The default is `huihui-qwen3.5-9b-abliterated`; use `--model` to pick another.

## Usage

```
python organize_screenshots.py --preview --limit 5   # suggest names for the 5 newest screenshots
python organize_screenshots.py --preview             # suggest names for all of them
python organize_screenshots.py --apply               # rename using the saved suggestions
python organize_screenshots.py --undo                # reverse the last batch
```

`--preview` renames nothing. It saves its suggestions to `rename-plan.csv` in the screenshots folder, where you can edit or delete rows. `--apply` then uses exactly those names, without asking for confirmation.

The script looks for your Screenshots folder automatically. Use `--folder` for a different one.

## Safety

- Images are never deleted, overwritten or edited, only renamed.
- Renames are logged in `screenshot-renames.csv`, which `--undo` needs.
- By default, screenshots are sent only to the model server on your own computer.
