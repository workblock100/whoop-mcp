"""Draw the README's demo animation and the WHOOP app values card.

    python scripts/gen_demo_media.py

Needs Pillow (`pip install pillow`); it isn't a dependency of the package. It writes
docs/assets/demo.gif and docs/assets/whoop-app-values.png.

Nothing here is made up for the picture. The terminal lines are copied from CI runs: the
`--version` line from the PyPI install check after the 0.2.1 release, the `claude mcp` lines
from the Onboarding walk on Linux, with runner-specific "File modified" lines left out. The
tool calls and results come from docs/sample-session.md, a recorded run of `whoop-mcp demo`
on sample data for a made-up person, trimmed to a few fields. The values card repeats the
README's Quickstart step 1 and the card `whoop-mcp auth` prints: DEFAULT_REDIRECT_URI in
whoop_mcp/config.py and READ_SCOPES in whoop_mcp/client.py.
"""

from __future__ import annotations

from pathlib import Path

from PIL import Image, ImageDraw, ImageFont

ROOT = Path(__file__).resolve().parent.parent
ASSETS = ROOT / "docs" / "assets"

WIDTH, HEIGHT = 960, 560
MARGIN = 28
BAR = 44
SIZE = 16
LINE = 23

BG = (13, 17, 23)
BAR_BG = (22, 27, 34)
TEXT = (230, 237, 243)
DIM = (139, 148, 158)
GREEN = (63, 185, 80)
BLUE = (121, 192, 255)
AMBER = (210, 153, 34)
RED = (248, 81, 73)

FONT_DIR = Path("/usr/share/fonts/truetype/dejavu")
MONO = ImageFont.truetype(str(FONT_DIR / "DejaVuSansMono.ttf"), SIZE)
MONO_BOLD = ImageFont.truetype(str(FONT_DIR / "DejaVuSansMono-Bold.ttf"), SIZE)
SANS = ImageFont.truetype(str(FONT_DIR / "DejaVuSans.ttf"), SIZE)
SANS_BOLD = ImageFont.truetype(str(FONT_DIR / "DejaVuSans-Bold.ttf"), SIZE + 2)
SMALL = ImageFont.truetype(str(FONT_DIR / "DejaVuSans.ttf"), SIZE - 3)

# A line is a list of (text, colour) runs.
Run = tuple[str, tuple[int, int, int]]
Line = list[Run]


def text(s: str, colour: tuple[int, int, int] = TEXT) -> Line:
    return [(s, colour)]


def prompt(cmd: str) -> Line:
    return [("$ ", GREEN), (cmd, TEXT)]


SCENES: list[dict] = [
    {
        "title": "Terminal: add the demo server to Claude Code",
        "steps": [
            ("type", prompt("uvx mcp-whoop --version")),
            ("show", text("whoop-mcp 0.2.1")),
            ("show", text("")),
            ("type", prompt("claude mcp add --transport stdio whoop-demo -- uvx mcp-whoop demo")),
            ("show", text("Added stdio MCP server whoop-demo with command: uvx mcp-whoop demo to local config")),
            ("show", text("")),
            ("type", prompt("claude mcp list")),
            ("show", text("Checking MCP server health…")),
            ("show", text("")),
            ("show", [("whoop-demo: uvx mcp-whoop demo - ", TEXT), ("✔ Connected", GREEN)]),
        ],
    },
    {
        "title": "What your MCP client sends, and what the server returns",
        "steps": [
            ("type", [("You: ", AMBER), ("How was my week?", TEXT)]),
            ("show", [("calls ", DIM), ("get_weekly_summary", BLUE), (' {"weeks": 2}', TEXT)]),
            ("show", text("returns (trimmed):", DIM)),
            ("show", text('{"weeks": 2, "rows": [')),
            ("show", text('  {"week_start": "2026-11-16", "avg_recovery_score": 61.3, "avg_hrv_rmssd_milli": 58.6},')),
            ("show", text('  {"week_start": "2026-11-23", "avg_recovery_score": 69.0, "avg_hrv_rmssd_milli": 63.2}')),
            ("show", text("]}")),
            ("show", text("")),
            ("type", [("You: ", AMBER), ("Am I short on sleep?", TEXT)]),
            ("show", [("calls ", DIM), ("get_sleep_debt", BLUE), (' {"nights": 7}', TEXT)]),
            ("show", text("returns (trimmed):", DIM)),
            ("show", text('{"summary": {"total_hours_short": 3.46, "avg_hours_short": 0.49,')),
            ("show", text('             "nights_meeting_whoop_need": 0}}')),
        ],
    },
]

FOOTER = "Sample data for a made-up person, not a real account. Every tool result says so."
END_LINES: list[Line] = [
    text("Try it in Claude Desktop with no WHOOP account:"),
    text(""),
    prompt("uvx mcp-whoop add claude-desktop --demo"),
    text(""),
    text("Then add your own WHOOP data in about 5 minutes:"),
    text(""),
    prompt("uvx mcp-whoop auth"),
    text(""),
    text("github.com/workblock100/whoop-mcp", BLUE),
]


def draw_frame(title: str, lines: list[Line], cursor: bool = False) -> Image.Image:
    img = Image.new("RGB", (WIDTH, HEIGHT), BG)
    d = ImageDraw.Draw(img)
    d.rectangle([0, 0, WIDTH, BAR], fill=BAR_BG)
    for i, colour in enumerate((RED, AMBER, GREEN)):
        x = MARGIN + i * 20
        d.ellipse([x, 16, x + 12, 28], fill=colour)
    d.text((MARGIN + 72, 13), title, font=SANS, fill=DIM)
    badge = "SAMPLE DATA"
    bw = d.textlength(badge, font=MONO_BOLD)
    d.rounded_rectangle([WIDTH - MARGIN - bw - 16, 10, WIDTH - MARGIN, 34], radius=6, outline=AMBER, width=2)
    d.text((WIDTH - MARGIN - bw - 8, 13), badge, font=MONO_BOLD, fill=AMBER)

    y = BAR + 20
    x = MARGIN
    for line in lines:
        x = MARGIN
        for run_text, colour in line:
            font = SANS if "✔" in run_text else MONO
            d.text((x, y), run_text, font=font, fill=colour)
            x += d.textlength(run_text, font=font)
        y += LINE
    if cursor:
        d.rectangle([x + 1, y - LINE + 3, x + 10, y - 3], fill=TEXT)
    d.text((MARGIN, HEIGHT - 32), FOOTER, font=SMALL, fill=DIM)
    return img


def truncate(line: Line, n: int) -> Line:
    out: Line = []
    for run_text, colour in line:
        if n <= 0:
            break
        out.append((run_text[:n], colour))
        n -= len(run_text)
    return out


def demo_gif() -> None:
    frames: list[Image.Image] = []
    durations: list[int] = []

    def add(img: Image.Image, ms: int) -> None:
        frames.append(img)
        durations.append(ms)

    for scene in SCENES:
        shown: list[Line] = []
        add(draw_frame(scene["title"], shown, cursor=True), 700)
        for kind, line in scene["steps"]:
            if kind == "type":
                lead = len(line[0][0])
                total = sum(len(t) for t, _ in line)
                for n in range(lead, total + 1, 3):
                    add(draw_frame(scene["title"], [*shown, truncate(line, n)], cursor=True), 45)
                shown.append(line)
                add(draw_frame(scene["title"], shown), 550)
            else:
                shown.append(line)
                add(draw_frame(scene["title"], shown), 220)
        durations[-1] = 3200
    add(draw_frame("Try it yourself", END_LINES), 4000)

    # One palette for every frame, taken from the last frame of each scene and the end card,
    # which between them hold every colour used.
    ends = [frames[i] for i, ms in enumerate(durations) if ms >= 3000]
    sheet = Image.new("RGB", (WIDTH, HEIGHT * len(ends)))
    for i, frame in enumerate(ends):
        sheet.paste(frame, (0, HEIGHT * i))
    palette_src = sheet.quantize(colors=64, method=Image.Quantize.MEDIANCUT)
    quantized = [f.quantize(palette=palette_src, dither=Image.Dither.NONE) for f in frames]
    quantized[0].save(
        ASSETS / "demo.gif",
        save_all=True,
        append_images=quantized[1:],
        duration=durations,
        loop=0,
        optimize=True,
        disposal=1,
    )


def values_card() -> None:
    rows = [
        ("Where", "developer-dashboard.whoop.com", "Sign in as you do to WHOOP. Your first app asks for a team: any name works."),
        ("Redirect URL", "http://localhost:8765/callback", "Exactly this: http, not https, and no slash at the end."),
        (
            "Scopes",
            "profile, body measurement, cycles, recovery, sleep, workout",
            "Tick all six read scopes, plus offline if the list offers it, so you stay signed in.",
        ),
        ("Name and contact", "anything accurate", "A personal app stays on WHOOP's Sandbox tier: no review needed."),
        ("Then", "uvx mcp-whoop auth", "Click Create, copy the Client ID and Client Secret, and paste them when asked."),
    ]
    height = 120 + len(rows) * 96
    img = Image.new("RGB", (WIDTH, height), BG)
    d = ImageDraw.Draw(img)
    d.text((MARGIN, 26), "Your WHOOP developer app: what to enter", font=SANS_BOLD, fill=TEXT)
    d.text((MARGIN, 56), "The same values that whoop-mcp auth prints before it asks for the Client ID.", font=SMALL, fill=DIM)
    y = 100
    for label, value, note in rows:
        d.rounded_rectangle([MARGIN, y, WIDTH - MARGIN, y + 80], radius=8, fill=BAR_BG)
        d.text((MARGIN + 18, y + 14), label, font=SANS, fill=DIM)
        d.text((MARGIN + 200, y + 14), value, font=MONO_BOLD, fill=BLUE if label != "Then" else GREEN)
        d.text((MARGIN + 200, y + 46), note, font=SMALL, fill=TEXT)
        y += 96
    img.save(ASSETS / "whoop-app-values.png", optimize=True)


def main() -> None:
    ASSETS.mkdir(parents=True, exist_ok=True)
    demo_gif()
    values_card()


if __name__ == "__main__":
    main()
