"""Give screenshots useful names, using a vision model running on this computer.

    python organize_screenshots.py --preview --limit 5   suggest names for your 5 newest screenshots
    python organize_screenshots.py --preview             suggest names for all of them
    python organize_screenshots.py --apply               rename using the saved suggestions
    python organize_screenshots.py --undo                reverse the last batch of renames

--preview renames nothing. It saves its suggestions to rename-plan.csv in the
screenshots folder, and --apply uses exactly those names without asking the
model again. You can edit or delete rows in between. Needs: pip install pillow
"""
import argparse
import base64
import csv
import io
import json
import re
import sys
import unicodedata
import urllib.error
import urllib.request
from datetime import datetime
from pathlib import Path

from PIL import Image

# LM Studio's local server. For Ollama, use --url http://127.0.0.1:11434/v1
DEFAULT_URL = "http://127.0.0.1:1234/v1"
DEFAULT_MODEL = "huihui-qwen3.5-9b-abliterated"

IMAGE_TYPES = {".png", ".jpg", ".jpeg", ".webp", ".bmp"}
# Names Windows gives screenshots. Anything else is left alone unless you pass --all.
SCREENSHOT_NAME = re.compile(r"^(screenshot|screen shot|capture|snip|image)\b", re.I)
RESERVED = {"con", "prn", "aux", "nul"} | {f"{p}{n}" for p in ("com", "lpt") for n in range(1, 10)}
LOG_NAME = "screenshot-renames.csv"
PLAN_NAME = "rename-plan.csv"
PLAN_HEADER = ["old_name", "new_name"]
MAX_SIDE = 1280  # shrink big images: faster, and text is still readable

PROMPT = (
    "Suggest a file name for this screenshot. Describe what it shows in 3 to 6 English "
    "words, naming the app or website if you can tell, plus the topic or error. "
    "Leave out people's names, passwords, email addresses and account numbers. "
    "Reply with only the words separated by hyphens. Example: ollama-web-search-402-error"
)

# Talk to the local server directly, even if Windows has a proxy configured.
opener = urllib.request.build_opener(urllib.request.ProxyHandler({}))


def call(url, payload=None, timeout=300):
    data = json.dumps(payload).encode() if payload is not None else None
    request = urllib.request.Request(url, data, {"Content-Type": "application/json"})
    with opener.open(request, timeout=timeout) as response:
        return json.load(response)


def check_server(url, model):
    try:
        models = [m["id"] for m in call(f"{url}/models", timeout=10).get("data") or []]
    except (OSError, ValueError) as error:
        sys.exit(
            f"Can't reach the model server at {url} ({error}).\n"
            "In LM Studio, click Model Server in the left sidebar and start the server."
        )
    if model not in models:
        listed = "\n  ".join(models) or "(none)"
        sys.exit(f'Model "{model}" not found. Pass one of these with --model:\n  {listed}')


def encode(path):
    with Image.open(path) as image:
        image = image.convert("RGB")
        image.thumbnail((MAX_SIDE, MAX_SIDE))
        buffer = io.BytesIO()
        image.save(buffer, "PNG")
    return "data:image/png;base64," + base64.b64encode(buffer.getvalue()).decode()


def slugify(text):
    """Reduce the model's reply to a safe file name: a-z, 0-9 and hyphens."""
    text = re.sub(r"<think>.*?(</think>|$)", "", text, flags=re.S)
    lines = [line for line in text.splitlines() if line.strip()]
    text = unicodedata.normalize("NFKD", lines[-1] if lines else "")
    text = text.encode("ascii", "ignore").decode().lower()
    text = re.sub(r"\.(png|jpe?g|webp|bmp)\b", "", text)
    slug = re.sub(r"[^a-z0-9]+", "-", text).strip("-")
    if len(slug) > 60:
        slug = slug[:60].rsplit("-", 1)[0]
    return f"{slug}-image" if slug in RESERVED else slug


def describe(path, url, model):
    reply = call(f"{url}/chat/completions", {
        "model": model,
        "temperature": 0.2,
        "max_tokens": 3000,  # leaves room in case the model thinks first
        "reasoning_effort": "none",  # turns thinking off in LM Studio
        "chat_template_kwargs": {"enable_thinking": False},  # same, for other servers
        "messages": [{"role": "user", "content": [
            {"type": "text", "text": PROMPT},
            {"type": "image_url", "image_url": {"url": encode(path)}},
        ]}],
    })
    slug = slugify(reply["choices"][0]["message"].get("content") or "")
    if not slug:
        raise ValueError("the model gave no usable name")
    return slug


def date_of(path):
    found = re.search(r"(20\d\d)-?([01]\d)-?([0-3]\d)", path.stem)
    if found:
        return "-".join(found.groups())
    return datetime.fromtimestamp(path.stat().st_mtime).strftime("%Y-%m-%d")


def free_name(folder, stem, suffix, taken):
    name, n = f"{stem}{suffix}", 2
    while name.lower() in taken or (folder / name).exists():
        name, n = f"{stem}-{n}{suffix}", n + 1
    taken.add(name.lower())
    return name


def find_folder():
    home = Path.home()
    for base in (home / "Pictures", home / "OneDrive" / "Pictures", home / "OneDrive" / "Images"):
        for name in ("Screenshots", "Captures d'écran", "Captures d’écran"):
            if (base / name).is_dir():
                return base / name
    sys.exit('Couldn\'t find your Screenshots folder. Pass it: --folder "C:\\path\\to\\folder"')


def undo(folder):
    log = folder / LOG_NAME
    if not log.exists():
        sys.exit("Nothing to undo in this folder.")
    with log.open(newline="", encoding="utf-8") as file:
        rows = list(csv.reader(file))
    if not rows:
        sys.exit("Nothing to undo in this folder.")
    batch = rows[-1][0]
    kept = [row for row in rows if row[0] != batch]
    restored = 0
    for row in reversed([row for row in rows if row[0] == batch]):
        _, old, new = row
        if (folder / new).exists() and not (folder / old).exists():
            (folder / new).rename(folder / old)
            restored += 1
        else:
            print(f"  skipped {new} (moved, or the old name is in use)")
    with log.open("w", newline="", encoding="utf-8") as file:
        csv.writer(file).writerows(kept)
    print(f"Restored {restored} name(s).")


def preview(folder, args):
    files = [p for p in folder.iterdir()
             if p.is_file() and p.suffix.lower() in IMAGE_TYPES
             and (args.all or SCREENSHOT_NAME.match(p.name))]
    files.sort(key=lambda p: p.stat().st_mtime, reverse=True)
    files = files[:args.limit]
    if not files:
        sys.exit(f"No screenshots to rename in {folder}")

    url = args.url.rstrip("/")
    check_server(url, args.model)

    print(f"Looking at {len(files)} screenshot(s) in {folder}\n")
    planned, taken = 0, set()
    # Opening the plan now replaces any old one, so --apply can't use outdated names.
    with (folder / PLAN_NAME).open("w", newline="", encoding="utf-8-sig") as file:
        plan = csv.writer(file)
        plan.writerow(PLAN_HEADER)
        for number, path in enumerate(files, 1):
            try:
                slug = describe(path, url, args.model)
            except urllib.error.HTTPError as error:
                detail = error.read().decode(errors="replace")[:200]
                print(f"[{number}/{len(files)}] skipped {path.name}: {error} {detail}")
                continue
            except (OSError, ValueError, KeyError, IndexError) as error:
                print(f"[{number}/{len(files)}] skipped {path.name}: {error}")
                continue
            stem = slug if args.no_date else f"{date_of(path)}-{slug}"
            new = free_name(folder, stem, path.suffix.lower(), taken)
            plan.writerow([path.name, new])
            file.flush()
            planned += 1
            print(f"[{number}/{len(files)}] {path.name}\n        -> {new}")

    if not planned:
        sys.exit("\nNo names to apply.")
    print(f"\nNothing was renamed. {planned} suggestion(s) saved to {folder / PLAN_NAME}")
    print("To rename the files, run it again with --apply")


def read_plan(folder):
    plan = folder / PLAN_NAME
    if not plan.exists():
        sys.exit(f"No {PLAN_NAME} in {folder}. Run --preview first.")
    with plan.open(newline="", encoding="utf-8-sig") as file:
        rows = [row for row in csv.reader(file) if row]
    if not rows or rows[0] != PLAN_HEADER or any(len(row) != 2 for row in rows):
        sys.exit(f"{plan} isn't in the expected format. Run --preview again.")
    if len(rows) == 1:
        sys.exit("No names to apply.")
    return rows[1:]


def check_names(old, new):
    """The plan can be edited by hand, so only accept image names inside the folder."""
    for name in (old, new):
        if re.search(r'[<>:"/\\|?*\x00-\x1f]', name) or Path(name).suffix.lower() not in IMAGE_TYPES:
            raise ValueError(f'"{name}" is not a valid image name')
    if Path(old).suffix.lower() != Path(new).suffix.lower():
        raise ValueError(f"{new} has a different file type")


def apply(folder):
    plan = read_plan(folder)
    batch, renamed = datetime.now().isoformat(timespec="microseconds"), 0
    with (folder / LOG_NAME).open("a", newline="", encoding="utf-8") as file:
        log = csv.writer(file)
        for old, new in plan:
            try:
                check_names(old, new)
                if (folder / new).exists():
                    raise FileExistsError(f"{new} already exists")
                (folder / old).rename(folder / new)
            except (OSError, ValueError) as error:
                print(f"  skipped {old}: {error}")
                continue
            log.writerow([batch, old, new])
            file.flush()
            renamed += 1
    print(f"Renamed {renamed} file(s). To reverse this, run it again with --undo")


def main():
    parser = argparse.ArgumentParser(description="Rename screenshots by what they show.")
    mode = parser.add_mutually_exclusive_group(required=True)
    mode.add_argument("--preview", action="store_true", help=f"save suggested names to {PLAN_NAME}, rename nothing")
    mode.add_argument("--apply", action="store_true", help=f"rename using the names in {PLAN_NAME}")
    mode.add_argument("--undo", action="store_true", help="reverse the last batch")
    parser.add_argument("--folder", type=Path, help="default: your Screenshots folder")
    parser.add_argument("--limit", type=int, help="with --preview: only the newest N screenshots")
    parser.add_argument("--all", action="store_true", help="with --preview: every image, not just default screenshot names")
    parser.add_argument("--no-date", action="store_true", help="with --preview: don't put the date in front")
    parser.add_argument("--url", default=DEFAULT_URL)
    parser.add_argument("--model", default=DEFAULT_MODEL)
    args = parser.parse_args()
    if not args.preview and (args.limit is not None or args.all or args.no_date):
        parser.error("--limit, --all and --no-date only work with --preview")

    folder = args.folder or find_folder()
    if not folder.is_dir():
        sys.exit(f"Folder not found: {folder}")
    try:
        if args.undo:
            undo(folder)
        elif args.apply:
            apply(folder)
        else:
            preview(folder, args)
    except PermissionError as error:
        sys.exit(f"Can't open {error.filename}. If it's open in Excel, close it and try again.")


if __name__ == "__main__":
    try:
        main()
    except KeyboardInterrupt:
        sys.exit("\nStopped.")
