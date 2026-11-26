"""
Prova de la correccio del 26/11/2026: el programa es tancava (StopIteration a basecode/detall.py, _dades_zona) quan
acabava de llegir en segon pla una zona que, mentrestant, s'havia esborrat del disc. Passa quan el lloc nou que es
prepara fa espai (com a molt dades/llocs.MAX_LLOCS llocs al disc) i esborra el que s'estava llegint, o quan un altre
proces l'esborra.

  1. Una feina 'zona' acabada amb un cami que ja no es al disc: recollir() no llanca cap excepcio i la zona no es
     carrega (abans: StopIteration).
  2. Els llocs protegits en preparar el relleu d'un lloc nou inclouen els carregats i el que s'esta llegint.

No esborra ni baixa res (detall.preparar = False; la zona esborrada es un cami inventat).
Executa (des de l'arrel, amb l'entorn egra):  python scripts/prova_zona_esborrada.py
"""
import os
import sys

ARREL = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
os.chdir(ARREL)
sys.path.insert(0, ARREL)

import glfw  # noqa: E402


class FeinaFeta:
    """Com una dades.feines.Feina que ja ha acabat."""
    def __init__(self, clau, resultat=None):
        self.clau, self.resultat, self.fet, self.error, self.descripcio = clau, resultat, True, None, 'prova'


def main():
    glfw.init()
    glfw.window_hint(glfw.VISIBLE, glfw.FALSE)
    sys.argv = ['main.py']
    import main as programa
    app = programa.GraphicsEngine(win_size=(640, 480), title='EGRA - prova zona esborrada', use_ui_panel=True)
    d = app.detall
    d.preparar = False
    errors = []

    def ok(condicio, text):
        print(('OK    ' if condicio else 'FALLA ') + text)
        if not condicio:
            errors.append(text)

    # 1. la zona que s'estava llegint ja no es al disc
    cami = os.path.join(ARREL, 'data', 'mdt', 'llocs', 'lloc_0_0_5m.tif')    # no existeix
    ok(not os.path.exists(cami), 'el cami de prova no existeix')
    d.feines.pop('zona', None)
    d.feines['zona'] = FeinaFeta(cami, resultat={})
    try:
        d.recollir()
        ok(True, 'recollir() amb la zona esborrada no tanca el programa')
    except StopIteration:
        ok(False, 'recollir() amb la zona esborrada: StopIteration (el programa es tancaria)')
    ok(cami not in d.carregades, 'la zona esborrada no queda carregada')
    ok('zona' not in d.feines, 'la feina es treu de la llista')

    # 2. protegits: els carregats i el que s'esta llegint
    f = FeinaFeta('cami_qualsevol')
    f.fet = False
    f.clau_zona = 'lloc_prova_llegint'
    d.feines['zona'] = f
    p = d.protegits()
    ok('lloc_prova_llegint' in p, f'el lloc que s\'esta llegint es protegit ({sorted(p)})')
    ok(all(z['clau'] in p for z in d.carregades.values()), f'els {len(d.carregades)} llocs carregats son protegits')
    d.feines.pop('zona')

    app._shutdown()
    print('\nRESULTAT:', 'TOT CORRECTE' if not errors else f'{len(errors)} FALLADES')
    return 1 if errors else 0


if __name__ == '__main__':
    sys.exit(main())
