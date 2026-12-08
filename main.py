import os
import shutil
import sys
import textwrap
from tkinter import Tk, filedialog

from arquivo import ROOT, connect, import_zip
from limpeza import clean, prepare, report


MENU = (
    ("1", "Importar arquivo ZIP", "Escolha o ZIP completo do X para salvar textos, mídias e contadores no computador."),
    ("2", "Ver contadores e pausas", "Consulte a fila e veja quantas exclusões foram confirmadas antes de cada pausa."),
    ("3", "Excluir por data ou retomar", "Escolha um período, confira a quantidade e confirme a conta para excluir."),
    ("?", "Como usar", "Veja como obter o ZIP, fazer a cópia e retomar uma exclusão."),
    ("0", "Sair", "Feche a ferramenta. O banco fica salvo nesta pasta."),
)


def header(title):
    if sys.stdout.isatty():
        os.system("cls" if os.name == "nt" else "clear")
    print(f"ARQUIVO X   /   {title}")
    print("─" * min(66, shutil.get_terminal_size().columns - 1))


def note(message):
    print(textwrap.fill(message, width=max(20, min(66, shutil.get_terminal_size().columns - 1))))


def menu(db):
    states = dict(db.execute("SELECT estado,count(*) FROM tweets GROUP BY estado"))
    account = db.execute("SELECT nome FROM conta").fetchone()
    selected = 0
    interactive = os.name == "nt" and sys.stdin.isatty() and sys.stdout.isatty()
    while True:
        header("Menu principal")
        print("Conta:", "@" + account[0] if account else "aguardando importação do ZIP")
        print(f"Arquivados: {sum(states.values())}   Na fila: {states.get('pronto', 0) + states.get('verificar', 0)}   Excluídos: {states.get('excluído', 0)}\n")
        for i, (key, label, _) in enumerate(MENU):
            print(f"{'>' if i == selected else ' '}  [{key}]  {label}")
        print()
        if interactive:
            import msvcrt
            note(MENU[selected][2])
            print("\n↑ ↓  selecionar    Enter  abrir    1–3, ?, 0  acesso direto")
            key = msvcrt.getwch()
            if key in ("\xe0", "\x00"):
                direction = msvcrt.getwch()
                selected = (selected + {"H": -1, "P": 1}.get(direction, 0)) % len(MENU)
                continue
            if key == "\r":
                return MENU[selected][0]
            if key == "\x1b":
                return "0"
        else:
            key = input("Digite uma opção e pressione Enter: ").strip()
        if key in {entry[0] for entry in MENU}:
            return key


def guide():
    header("Como usar")
    for title, body in (
        ("1. Obtenha o ZIP", "No X, abra Configurações e privacidade > Sua conta > Baixar um arquivo com seus dados. Quando estiver pronto, baixe o ZIP e mantenha-o compactado."),
        ("2. Faça a cópia local", "No menu, escolha [1] e selecione o ZIP. Textos, mídias e contadores disponíveis ficam no banco indicado abaixo. Depois, use [2] para conferir o resultado."),
        ("3. Inicie quando quiser", "Escolha [3] e filtre pela data de publicação. Confira as datas, a quantidade e o @ antes de confirmar. Para continuar o mesmo intervalo depois, escolha [R] na tela de períodos."),
        ("4. Pare ou retome", "Durante uma espera local, pressione R no terminal para tentar agora. Se o X informar um prazo, o contador mostra quando ele termina. Ctrl+C interrompe a execução. Use [3] para retomar."),
    ):
        print("\n" + title)
        note(body)
    print("\nBanco local:", ROOT / "tweets.sqlite3")


def main():
    db = connect()
    try:
        prepare(db)
        while True:
            choice = menu(db)
            try:
                if choice == "0":
                    return
                if choice == "1":
                    header("Importar arquivo ZIP")
                    note("Selecione o arquivo completo na janela de seleção. A importação apenas cria a cópia local.")
                    win = Tk()
                    win.withdraw()
                    try:
                        path = filedialog.askopenfilename(parent=win, title="Selecione o ZIP completo do X", filetypes=[("Arquivo ZIP", "*.zip")])
                    finally:
                        win.destroy()
                    if path:
                        print("\nImportando textos, mídias e contadores…", flush=True)
                        import_zip(db, path)
                        print("Importação concluída.\n")
                        report(db)
                    else:
                        continue
                elif choice == "2":
                    header("Contadores e pausas")
                    report(db)
                    note("Pronto = arquivado para exclusão. Verificar = tentativa pendente. Falta mídia = aguardando uma cópia completa.")
                elif choice == "3":
                    header("Excluir ou retomar")
                    note("A exclusão é permanente. Confira o perfil antes de confirmar. Durante a execução, Ctrl+C interrompe e preserva o progresso.")
                    clean(db)
                elif choice == "?":
                    guide()
            except KeyboardInterrupt:
                print("\nOperação interrompida. Progresso salvo.")
            except Exception as exc:
                print("Operação interrompida.", exc)
            input("\nEnter para voltar ao menu ")
    except (KeyboardInterrupt, EOFError):
        print("\nArquivo X encerrado.")
    finally:
        db.close()


if __name__ == "__main__":
    main()
