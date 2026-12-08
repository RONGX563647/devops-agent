#!/usr/bin/env python3
from __future__ import annotations

import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
WEB_SRC = ROOT / "web" / "src"
TOKENS = WEB_SRC / "styles" / "tokens.css"
SKIN = WEB_SRC / "styles" / "skin.css"
LAYOUT = WEB_SRC / "styles.css"

COLOR_LITERAL = re.compile(
    r"#[0-9a-fA-F]{3,8}\b"
    r"|\brgba?\("
    r"|\bhsla?\("
    r"|\boklch\("
    r"|\bcolor-mix\("
)

APPEARANCE_PROPS = {
    "appearance",
    "accent-color",
    "animation",
    "backdrop-filter",
    "background",
    "background-clip",
    "background-color",
    "background-image",
    "background-origin",
    "background-position",
    "background-repeat",
    "background-size",
    "border",
    "border-block",
    "border-block-color",
    "border-block-end",
    "border-block-start",
    "border-bottom",
    "border-bottom-color",
    "border-bottom-left-radius",
    "border-bottom-right-radius",
    "border-bottom-style",
    "border-bottom-width",
    "border-color",
    "border-inline",
    "border-left",
    "border-left-color",
    "border-left-style",
    "border-left-width",
    "border-radius",
    "border-right",
    "border-right-color",
    "border-right-style",
    "border-right-width",
    "border-style",
    "border-top",
    "border-top-color",
    "border-top-left-radius",
    "border-top-right-radius",
    "border-top-style",
    "border-top-width",
    "border-width",
    "box-shadow",
    "caret-color",
    "color",
    "content",
    "cursor",
    "fill",
    "filter",
    "font",
    "font-family",
    "font-style",
    "font-variant",
    "font-weight",
    "letter-spacing",
    "list-style",
    "mix-blend-mode",
    "opacity",
    "outline",
    "outline-color",
    "outline-offset",
    "outline-style",
    "outline-width",
    "pointer-events",
    "scrollbar-color",
    "scrollbar-width",
    "stroke",
    "text-align",
    "text-decoration",
    "text-decoration-color",
    "text-decoration-line",
    "text-decoration-style",
    "text-emphasis",
    "text-emphasis-color",
    "text-overflow",
    "text-shadow",
    "text-transform",
    "transition",
    "transform",
    "user-select",
    "visibility",
}

CUSTOM_PROPERTY = re.compile(r"^--[a-zA-Z0-9-]+$")

CHART_TONE = WEB_SRC / "components" / "chartTone.ts"

DECLARATION = re.compile(r"(?m)^[ \t]*([-\w]+)\s*:\s*([^;{}]+);")
AT_RULE = re.compile(r"@[-\w]+")


def _label(path: Path) -> str:
    try:
        return str(path.relative_to(ROOT))
    except ValueError:
        return str(path)


def strip_comments(text: str) -> str:
    return re.sub(r"/\*.*?\*/", "", text, flags=re.S)


def iter_rules(text: str) -> list[tuple]:
    found: list[tuple] = []

    def walk(chunk: str, ctx: tuple[str, ...]) -> None:
        index = 0
        length = len(chunk)
        while index < length:
            brace = chunk.find("{", index)
            if brace < 0:
                return
            selector = chunk[index:brace].strip()
            depth = 1
            cursor = brace + 1
            while cursor < length and depth:
                if chunk[cursor] == "{":
                    depth += 1
                elif chunk[cursor] == "}":
                    depth -= 1
                cursor += 1
            body = chunk[brace + 1 : cursor - 1]
            if selector.startswith("@"):
                if re.match(r"@(media|container|supports)", selector):
                    walk(body, ctx + (selector,))
            else:
                names = tuple(sorted(part.strip() for part in selector.split(",") if part.strip()))
                if names and not AT_RULE.search(selector):
                    for match in DECLARATION.finditer(body):
                        found.append((names, ctx, match.group(1)))
            index = cursor

    walk(text, ())
    return found


def normalize_context(ctx: tuple[str, ...]) -> tuple[str, ...]:
    return tuple(re.sub(r"\s+", " ", part) for part in ctx)


def check_color_literals(path: Path) -> list[str]:
    problems = []
    for number, line in enumerate(path.read_text(encoding="utf-8").splitlines(), start=1):
        stripped = line.strip()
        if stripped.startswith("*") or stripped.startswith("/*"):
            continue
        if COLOR_LITERAL.search(line):
            problems.append(f"{_label(path)}:{number} 颜色字面量只能写在 tokens.css：{stripped}")
    return problems


def check_skin_properties(path: Path) -> list[str]:
    problems = []
    text = strip_comments(path.read_text(encoding="utf-8"))
    for names, ctx, prop in iter_rules(text):
        if prop in APPEARANCE_PROPS or CUSTOM_PROPERTY.match(prop):
            continue
        where = " / ".join(ctx) if ctx else "顶层"
        problems.append(
            f"{_label(path)} 皮肤层不得声明布局属性 {prop}"
            f"（选择器 {', '.join(names)}，上下文 {where}）：改布局请写 styles.css"
        )
    return problems


def check_duplicate_properties(layout_path: Path, skin_path: Path) -> list[str]:
    layout_text = strip_comments(layout_path.read_text(encoding="utf-8"))
    skin_text = strip_comments(skin_path.read_text(encoding="utf-8"))
    layout_index: dict[tuple, str] = {}
    for names, ctx, prop in iter_rules(layout_text):
        layout_index.setdefault((names, normalize_context(ctx), prop), "styles.css")
    problems = []
    seen = set()
    for names, ctx, prop in iter_rules(skin_text):
        key = (names, normalize_context(ctx), prop)
        if key in layout_index and key not in seen:
            seen.add(key)
            problems.append(
                f"{_label(skin_path)} 与 {_label(layout_path)} 对同一选择器"
                f"重复声明 {prop}（{', '.join(names)}）：同一属性只许有一个出处"
            )
    return problems


def check_script_color_literals(path: Path) -> list[str]:
    problems = []
    if path.name.endswith(".test.ts") or path.name.endswith(".test.tsx"):
        return problems
    for number, line in enumerate(path.read_text(encoding="utf-8").splitlines(), start=1):
        stripped = line.strip()
        if stripped.startswith("*") or stripped.startswith("//"):
            continue
        if COLOR_LITERAL.search(line):
            problems.append(
                f"{_label(path)}:{number} 颜色字面量只能写在 styles/tokens.css "
                f"或 components/chartTone.ts：{stripped}"
            )
    return problems


def check_undefined_tokens() -> list[str]:
    tokens_text = TOKENS.read_text(encoding="utf-8")
    defined = set(re.findall(r"(--[\w-]+)\s*:", tokens_text))
    defined |= set(re.findall(r"var\((--[\w-]+)", tokens_text))
    problems = []
    for path in (LAYOUT, SKIN):
        for number, line in enumerate(path.read_text(encoding="utf-8").splitlines(), start=1):
            stripped = line.strip()
            if stripped.startswith("*") or stripped.startswith("/*"):
                continue
            for match in re.finditer(r"var\((--[\w-]+)(\s*,[^)]*)?\)", line):
                name, fallback = match.group(1), match.group(2)
                if fallback:
                    continue
                if name not in defined:
                    problems.append(f"{_label(path)}:{number} 引用了未定义的令牌 {name}")
    return problems


def main() -> int:
    for required in (TOKENS, SKIN, LAYOUT, CHART_TONE):
        if not required.exists():
            print(f"缺少样式文件：{_label(required)}", file=sys.stderr)
            return 1

    problems: list[str] = []
    for path in sorted(WEB_SRC.rglob("*.css")):
        if path == TOKENS:
            continue
        problems.extend(check_color_literals(path))
    for path in sorted(WEB_SRC.rglob("*.tsx")):
        problems.extend(check_script_color_literals(path))
    for path in sorted(WEB_SRC.rglob("*.ts")):
        if path != CHART_TONE:
            problems.extend(check_script_color_literals(path))
    problems.extend(check_skin_properties(SKIN))
    problems.extend(check_duplicate_properties(LAYOUT, SKIN))
    problems.extend(check_undefined_tokens())

    if problems:
        print("\n".join(problems))
        print(f"\n配色契约：{len(problems)} 处违规", file=sys.stderr)
        print("颜色写进 styles/tokens.css；皮肤只改外观；同一属性只写一处。", file=sys.stderr)
        return 1
    print("配色契约：颜色唯一出处、皮肤层不越界、同一属性不重写")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
