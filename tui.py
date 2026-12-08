import os
import shutil
import sys
import textwrap


def width():
    return max(16, min(76, shutil.get_terminal_size().columns - 1))


def colors():
    return sys.stdout.isatty() and bool(os.getenv("WT_SESSION") or os.getenv("ANSICON")) and "NO_COLOR" not in os.environ


def style(text, code):
    return f"\033[{code}m{text}\033[0m" if colors() else text


def header(title):
    if colors():
        print("\033[H\033[J", end="")
    elif sys.stdout.isatty():
        os.system("cls" if os.name == "nt" else "clear")
    print(style(" ARQUIVO X ", "1;30;107"), " / ", title)
    print("━" * 4 + "─" * (width() - 4))


def note(message):
    print(textwrap.fill(message, width=width()))


def select(title, entries, summary="", initial=None):
    keys = [entry[0] for entry in entries]
    index = keys.index(initial) if initial in keys else 0
    interactive = os.name == "nt" and sys.stdin.isatty() and sys.stdout.isatty()
    error = ""
    while True:
        header(title)
        for line in summary.splitlines():
            note(line)
        print()
        for i, (key, label, _) in enumerate(entries):
            active = i == index and interactive
            row = ("▌ " if active else "  ") + f"[{key.upper()}] {label}"
            for line in textwrap.wrap(row, width=width(), subsequent_indent="      "):
                print(style(line.ljust(width()), "1;30;107") if active else line)
        print()
        if error:
            note(error)
        if interactive:
            import msvcrt
            note(entries[index][2])
            print()
            note("↑ ↓ mover   Enter abrir   Esc " + ("sair" if title == "Início" else "voltar"))
            key = msvcrt.getwch().lower()
            if key in ("\xe0", "\x00"):
                index = (index + {"H": -1, "P": 1}.get(msvcrt.getwch(), 0)) % len(entries)
                error = ""
                continue
            if key == "\r":
                return keys[index]
            if key == "\x1b":
                return "0"
            if key == "\x03":
                raise KeyboardInterrupt
        else:
            key = input("Escolha uma opção: ").strip().lower()
        if key in keys:
            return key
        error = "Use um dos atalhos entre colchetes."
