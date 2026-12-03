"""
Carrega un shader del projecte (grafics/shaders/).

Llegeix nom.vert i nom.frag (com el load_program del codi base de l'assignatura), i a mes accepta un geometry shader
(nom.geom) i substitueix les linies '#include "fitxer.glsl"' pel contingut d'aquell fitxer de grafics/shaders/ (GLSL no
te includes): aixi una funcio que fan servir dos shaders (p. ex. el mosaic d'imatges, mosaic.glsl) es escriu un
sol cop.
"""
import os

SHADERS_DIR = os.path.join(os.path.dirname(os.path.abspath(__file__)), 'shaders')


def incloure(font):
    sortida = []
    for linia in font.split('\n'):
        if linia.strip().startswith('#include'):
            with open(os.path.join(SHADERS_DIR, linia.split('"')[1]), encoding='utf-8') as f:
                linia = f.read()
        sortida.append(linia)
    return '\n'.join(sortida)


def carregar_programa(ctx, nom):
    """Vertex i fragment shader (nom.vert, nom.frag) i, si hi es, el geometry shader (nom.geom; OpenGL 3.2, dins del
    3.3 core: entre el vertex i el fragment, rep primitives senceres i en pot emetre de noves)."""
    fonts = {}
    for ext in ('vert', 'geom', 'frag'):
        cami = os.path.join(SHADERS_DIR, f'{nom}.{ext}')
        if ext == 'geom' and not os.path.exists(cami):
            continue
        with open(cami, encoding='utf-8') as f:
            fonts[ext] = incloure(f.read())
    return ctx.program(vertex_shader=fonts['vert'], geometry_shader=fonts.get('geom'), fragment_shader=fonts['frag'])
