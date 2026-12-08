from tkinter import Tk, filedialog

from arquivo import ROOT, connect, import_zip
from limpeza import clean, prepare, report


def main():
    db = connect()
    try:
        prepare(db)
        while True:
            print(f"\nArquivo X | {ROOT / 'tweets.sqlite3'}")
            choice = input("1 Importar ZIP   2 Ver contadores   3 Excluir e acompanhar   0 Sair\n> ").strip()
            try:
                if choice == "0":
                    return
                if choice == "1":
                    win = Tk()
                    win.withdraw()
                    try:
                        path = filedialog.askopenfilename(title="Arquivo oficial do X", filetypes=[("Arquivo ZIP", "*.zip")])
                    finally:
                        win.destroy()
                    if path:
                        import_zip(db, path)
                        report(db)
                if choice == "2":
                    report(db)
                if choice == "3":
                    clean(db)
            except KeyboardInterrupt:
                print("\nOperação interrompida. Progresso salvo.")
            except Exception as exc:
                print("Operação interrompida.", exc)
    finally:
        db.close()


if __name__ == "__main__":
    main()
