from datetime import datetime

from tkinter import Tk, filedialog

from arquivo import ROOT, connect, import_zip
from limpeza import clean, prepare, report
from tui import header, note, select
from visualizador import Viewer


MENU = (
    ("1", "Importar arquivo ZIP", "Escolha o ZIP completo do X para salvar textos, mídias e contadores no computador."),
    ("2", "Ver contadores e pausas", "Consulte a fila e veja quantas exclusões foram confirmadas antes de cada pausa."),
    ("3", "Excluir por data ou retomar", "Escolha um período, confira a quantidade e confirme a conta para excluir."),
    ("4", "Ver publicações no navegador", "Consulte textos, mídias e contadores no banco local."),
    ("?", "Como usar", "Veja como obter o ZIP, fazer a cópia e retomar uma exclusão."),
    ("0", "Sair", "Feche a ferramenta. O banco fica salvo nesta pasta."),
)


def menu(db, initial=None):
    states = dict(db.execute("SELECT estado,count(*) FROM tweets GROUP BY estado"))
    account = db.execute("SELECT nome FROM conta").fetchone()
    if account:
        queue = states.get("pronto", 0) + states.get("verificar", 0)
        summary = (f"@{account[0]}  ·  {sum(states.values())} arquivados\n"
                   f"{queue} na fila   ·   {states.get('excluído', 0)} exclusões confirmadas")
        if states.get("falta mídia"):
            summary += f"\n{states['falta mídia']} aguardando mídia"
        until, = db.execute("SELECT retomar FROM ritmo").fetchone()
        if until > datetime.now().timestamp():
            summary += datetime.fromtimestamp(until).strftime("\nFila em pausa até %d/%m às %H:%M:%S")
    else:
        summary = "Comece importando o ZIP da sua conta. Para saber onde baixá-lo, abra [?] Como usar."
    return select("Início", MENU, summary, initial)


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
    viewer = None
    try:
        prepare(db)
        choice = None
        while True:
            choice = menu(db, choice)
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
                    if clean(db) == "voltar":
                        continue
                elif choice == "?":
                    guide()
                elif choice == "4":
                    header("Visualizador local")
                    if viewer is None:
                        viewer = Viewer(ROOT / "tweets.sqlite3")
                    viewer.open()
            except KeyboardInterrupt:
                print("\nOperação interrompida. Progresso salvo.")
            except Exception as exc:
                print("Operação interrompida.", exc)
            input("\nEnter para voltar ao menu ")
    except (KeyboardInterrupt, EOFError):
        print("\nArquivo X encerrado.")
    finally:
        if viewer:
            viewer.shutdown()
            viewer.server_close()
        db.close()


if __name__ == "__main__":
    main()
