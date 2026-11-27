from pathlib import Path

run_path = Path("scripts/run_sayuri_voice.py")
lines = run_path.read_text(encoding="utf-8").splitlines(keepends=True)

cleaned_lines = []
skip_broken = False
for line in lines:
    stripped = line.lstrip()
    if stripped.startswith("cmd = _extract_sayuri_wake_command(spoken)"):
        indent = line[: len(line) - len(stripped)]
        cleaned_lines.append(
            f'{indent}cmd = _extract_sayuri_wake_command(spoken); return "" if cmd is None else cmd\n'
        )
        skip_broken = True
        continue
    if skip_broken:
        if stripped in {'if cmd is None:', 'return ""', 'return cmd'}:
            continue
        skip_broken = False
    cleaned_lines.append(line)

run_path.write_text("".join(cleaned_lines), encoding="utf-8")
print("INDENT_FIXED_OK")
