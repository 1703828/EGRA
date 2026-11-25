"""
Edificis de la zona de detall (Catastro INSPIRE; dades/edificis.py prepara la malla): volums opacs amb
coberta plana i facanes, dibuixats en el mateix sistema que la resta de l'escena (ECEF relatiu a la camera,
profunditat logaritmica). Com que escriuen la profunditat, tapen el que hi ha darrere des de qualsevol
camera: el disc del Sol, el halo (que es dibuixa despres i no escriu profunditat) i el terreny.

Segueix l'estructura dels objectes del repte 4 (VBO + VAO + shader + m_model, render, destroy).

Aspecte (shaders/edifici.vert i edifici.frag; F52, 19/11/2026):
  - Cobertes: la fotografia aeria (el mosaic de teselles del terreny, basecode/mosaic.py) projectada al seu lloc:
    cada coberta mostra la imatge del seu propi lloc (dada real). Mentre la tesella no ha arribat, el color mitja de
    la foto sobre la coberta (dades/edificis.colors_cobertes) o, si encara no se sap, un material provisional
    coherent amb el tipus (teula, terrat o xapa); la foto el substitueix a mesura que arriba.
  - Facanes: un material procedimental (arrebossat, mao, pedra, formigo, xapa o mur cortina) i les finestres segons
    el tipus d'edifici (casa, bloc, comercial, industrial, agrari, servei public: dades/edificis.tipus_parts, de l'us
    del Catastro i la mida). El material es tria amb el hash de l'identificador de l'edifici: estable i igual a totes
    les seves parts. Aproximacio estetica: el Catastro no diu el material real.
  - Altura estimada (plantes x 3 m): tot l'edifici blau, un color que no es d'edifici: es veu que no es una mesura.
  Les dades de cada part van en dues textures que el shader llegeix amb l'index: tex_parts (color de coberta,
  plantes, origen de l'altura) i tex_edifici (hash de l'edifici i tipus). Cap textura d'imatge per a les facanes:
  els materials es calculen al shader, a l'escala real (metres de la facana), sense memoria de GPU afegida.
La llum (directa del Sol i del cel) es calcula un cop per fotograma al centre dels edificis amb la mateixa
formula que el terreny: elevacio del Sol i part del Sol que hi tapa la Lluna.
"""
import math
import time

import glm
import moderngl as mgl
import numpy as np

from .programes import carregar_programa
from dades import geodesia
from dades.edificis import preparar_malla, perfil_edificis, fraccions_disc, contorns_de_bytes
from dades.obstacles import Obstacles
from dades.model_eclipsi import area_tapada, angle_entre
from dades.efemerides import RADI_SOL_KM, RADI_LLUNA_KM
from dades import atmosfera
from dades.edificis import cobertes_desades, tipus_parts, aspecte_parts, ALCADA_PLANTA_M, TEXELS_ASPECTE
from dades.geodesia import A_KM, B_KM

AMPLADA_TEXTURA_PARTS = 1024
UNITAT_PARTS = 0
UNITAT_ASPECTE = 1     # aspecte de cada part (dades/edificis.aspecte_parts)
UNITAT_MOSAIC = 9      # la mateixa que el terreny (basecode/terrain.py): la mateixa textura de teselles, cap copia
E2 = 1.0 - (B_KM / A_KM) ** 2


def suau(a, b, x):
    t = min(max((x - a) / (b - a), 0.0), 1.0)
    return t * t * (3 - 2 * t)


class Edificis:
    @classmethod
    def preparar(cls, zona, cami_mdt, mesurades=False, nomes_llegir=False):
        """Part de CPU (llegir o preparar la malla, contorns i obstacles), sense OpenGL: es pot fer en un fil.
        Edificis(app, zona, cami_mdt, preparat=...) hi afegeix els objectes OpenGL al fil principal.
        nomes_llegir: None si la malla no es a la memoria cau (fer-la es llarg i s'ha de fer en un proces)."""
        # (un lloc nou pot tenir nomes la malla de les altures mesurades: F51)
        if nomes_llegir and preparar_malla(zona, cami_mdt, nomes_llegir=True) is None and \
                (not mesurades or preparar_malla(zona, cami_mdt, mesurades=True, nomes_llegir=True) is None):
            return None
        e = cls.__new__(cls)
        e._preparar_cpu(zona, cami_mdt, mesurades)
        return e

    def __init__(self, app, zona, cami_mdt, mesurades=False, preparat=None):
        """Carrega (o prepara, el primer cop) la malla de la zona. self.n_triangles = 0 si no n'hi ha.
        mesurades: amb les altures mesurades (dades/alcaries.py) si s'han preparat; si no, les estimades."""
        if preparat is not None:
            self.__dict__.update(preparat.__dict__)
        else:
            self._preparar_cpu(zona, cami_mdt, mesurades)
        self.app, self.ctx = app, app.ctx
        self._crear_gpu()

    def _preparar_cpu(self, zona, cami_mdt, mesurades):
        t0 = time.time()
        m = preparar_malla(zona, cami_mdt, mesurades=True, nomes_llegir=True) if mesurades else None
        self.mesurades = m is not None       # (si la malla mesurada no hi es encara, la de les estimades)
        if m is None:
            m = preparar_malla(zona, cami_mdt)
        self.temps_carrega = time.time() - t0
        self.n_parts = int(m['n_parts']) if m is not None else 0
        tri = m['triangles'] if m is not None else np.zeros((0, 3, 3), 'f4')
        atr = m['atributs'] if m is not None else np.zeros((0, 3, 4), 'f4')
        self.n_triangles = len(tri)
        self.zona = zona
        self.contorns = contorns_de_bytes(m) if self.n_parts else None
        alcada = (m['cota_coberta'] - m['cota_sol']) if self.n_parts else np.zeros(0)
        # plantes de cada part (files de finestres): les del Catastro (abans de la versio 6 de la malla, de l'altura)
        plantes = m['plantes'] if self.n_parts and 'plantes' in m else np.round(alcada / ALCADA_PLANTA_M)
        self.plantes = np.clip(plantes, 1, 63).astype('u1')
        # origen de l'altura de cada part: 1 mesurada (LiDAR), 0 estimada per plantes
        self.origen_alcada = m['origen_alcada'] if self.n_parts and 'origen_alcada' in m else np.zeros(self.n_parts, 'u1')
        self.font_alcada = str(m['font_alcada']) if self.n_parts and 'font_alcada' in m else ''
        self.n_mesurades = int(self.origen_alcada.sum())
        # color de les cobertes, si ja s'ha calculat (si no, basecode/detall.py el calcula en un proces)
        self.colors_coberta = cobertes_desades(zona, self.n_parts) if self.n_parts else None
        # tipus i hash de l'edifici de cada part (aspecte de facanes i cobertes)
        self.tipus, self.hash_edifici = tipus_parts(zona, m, self.contorns) if self.n_parts else (None, None)
        self.origen_ecef = m['origen'] if m is not None else np.zeros(3)
        self.memoria_gpu = tri.nbytes + atr.nbytes
        self.vores = m['vores'] if m is not None else np.zeros((0, 5))
        self.perfil, self.ull_perfil = None, None   # perfil d'horitzo dels edificis des dels ulls
        # els mateixos contorns com a obstacles (caminar, volar a prop del terra, punts d'observacio)
        self.obstacles = Obstacles(self.contorns, m['cota_coberta']) if self.n_parts else None
        self.visible = True
        # VBO entrellacat: posicio (3 floats) i atributs de la textura (u, v, llargada, part)
        self._vertexs = np.concatenate([tri.reshape(-1, 3), atr.reshape(-1, 4)], axis=1).astype('f4')
        lat, lon, _ = geodesia.geodesiques(self.origen_ecef) if self.n_triangles else (0.0, 0.0, 0.0)
        self.amunt = geodesia.base_local(float(lat), float(lon))[2]

    def _crear_gpu(self):
        self.shader_program = carregar_programa(self.ctx, 'edifici')
        vertexs, self._vertexs = self._vertexs, None
        self.vbo = self.ctx.buffer(vertexs.tobytes()) if self.n_triangles else None
        self.vao = self.ctx.vertex_array(self.shader_program, [(self.vbo, '3f 4f', 'in_position', 'in_atr')]) \
            if self.vbo else None
        self.tex_parts = self.tex_aspecte = None
        self.actualitzar_textura_parts()
        if self.n_parts:
            # aspecte de cada part (material, colors, finestres, capa de la textura de la facana), calculat un sol cop:
            # TEXELS_ASPECTE texels RGBA32F seguits per part (dades/edificis.aspecte_parts; edifici.frag)
            tf = textures_facanes(self.app)
            a = aspecte_parts(self.tipus, self.hash_edifici, tf.grups if tf.disponibles else None, tf.mitjanes)
            w = AMPLADA_TEXTURA_PARTS
            d = np.zeros(((a.shape[0] * TEXELS_ASPECTE + w - 1) // w * w, 4), 'f4')
            d[:a.shape[0] * TEXELS_ASPECTE] = a.reshape(-1, 4)
            self.tex_aspecte = self.ctx.texture((w, len(d) // w), 4, d.tobytes(), dtype='f4')
            self.tex_aspecte.filter = (mgl.NEAREST, mgl.NEAREST)

    def resum_alcades(self):
        """Text curt de l'origen de les altures (panell)."""
        if not self.n_parts:
            return 'sense edificis'
        if not self.mesurades:
            return f'estimades (plantes x 3 m), {self.n_parts} parts'
        from dades.alcaries import FONTS
        font = FONTS.get(self.font_alcada, {}).get('curt', 'sense font')
        n_est = self.n_parts - self.n_mesurades
        return (f'mesurades ({font}) {self.n_mesurades}' + (f', estimades {n_est}' if n_est else '')
                if self.n_mesurades else f'no disponibles: estimades (plantes x 3 m), {self.n_parts} parts')

    def posar_cobertes(self, colors):
        """Color de les cobertes (dades/edificis.colors_cobertes), quan s'acaba de calcular."""
        if self.n_parts and colors is not None and len(colors) == self.n_parts:
            self.colors_coberta = colors
            self.actualitzar_textura_parts()

    def actualitzar_textura_parts(self):
        """Textura RGBA8 amb una texel per part: RGB = color de la coberta; A = plantes (0-63), + 64 si l'altura es
        mesurada, + 128 si hi ha el color de la foto (si no, el shader en tria un de teula o de terrat)."""
        if not self.n_parts:
            return
        n, w = self.n_parts, AMPLADA_TEXTURA_PARTS
        h = (n + w - 1) // w
        d = np.zeros((h * w, 4), 'u1')
        d[:n, 3] = self.plantes + 64 * (self.origen_alcada > 0).astype('u1')
        if self.colors_coberta is not None:
            ok = ~np.isnan(self.colors_coberta[:, 0])
            d[:n][ok, :3] = np.round(self.colors_coberta[ok] * 255).astype('u1')
            d[:n][ok, 3] += 128
        if self.tex_parts is not None:
            self.tex_parts.release()
        self.tex_parts = self.ctx.texture((w, h), 4, d.tobytes())
        self.tex_parts.filter = (mgl.NEAREST, mgl.NEAREST)

    def llum(self):
        """(llum directa del Sol, llum del cel) al centre dels edificis, com a terrain.frag."""
        app = self.app
        s, l = app.sol_ecef - self.origen_ecef, app.lluna_ecef - self.origen_ecef
        elev = float(np.dot(self.amunt, s / np.linalg.norm(s)))      # sinus de l'elevacio del Sol
        rs = math.asin(RADI_SOL_KM / np.linalg.norm(s))
        rl = math.asin(RADI_LLUNA_KM / np.linalg.norm(l))
        visible = 1.0 - area_tapada(angle_entre(s, l), rs, rl)
        mapes = getattr(app, 'mapes', None)
        if mapes is not None and mapes.llum_sense_lluna():
            visible = 1.0           # mapa Ombres Toon Shading: la llum sense l'eclipsi (D98)
        llum_sol = visible * suau(-0.0175, 0.0175, elev)
        dia = suau(-0.105, 0.07, elev)
        return llum_sol, max(0.03, dia * (0.04 + 0.96 * visible ** 0.4))

    def perfil_des_de(self, ull_ecef):
        """Perfil d'horitzo dels edificis des dels ulls (es torna a calcular nomes si els ulls es mouen)."""
        if self.ull_perfil is None or not np.allclose(self.ull_perfil, ull_ecef, atol=1e-6):
            self.perfil, self.ull_perfil = perfil_edificis(self.vores, ull_ecef), np.array(ull_ecef)
        return self.perfil

    def fraccions(self, ull_ecef):
        """(part del Sol tapada per la Lluna, per edificis, visible) des dels ulls, a l'hora actual."""
        app = self.app
        return fraccions_disc(self.perfil_des_de(ull_ecef), ull_ecef, app.sol_ecef, RADI_SOL_KM,
                              app.lluna_ecef, RADI_LLUNA_KM)

    def render(self):
        if not self.visible or self.vao is None:
            return
        app, sp = self.app, self.shader_program
        rel = app.camera.posicio
        sp['m_model'].write(glm.translate(glm.vec3(*(self.origen_ecef - rel))))
        sp['coef_log'].value = app.coef_log
        s = app.sol_ecef - self.origen_ecef
        sp['sol_dir'].write(glm.vec3(*(s / np.linalg.norm(s))))
        sp['llum_sol'].value, sp['llum_cel'].value = self.llum()
        elev = float(np.dot(self.amunt, s / np.linalg.norm(s)))
        sp['color_sol'].value = tuple(float(v) for v in atmosfera.color_llum_sol(elev))
        sp['color_amb'].value = tuple(float(v) for v in atmosfera.color_llum_cel(elev))
        sp['amunt'].write(glm.vec3(*self.amunt))
        sp['densitat_boira'].value = app.densitat_boira
        sp['boira_sol'].value, sp['boira_contra'].value = app.boira_sol, app.boira_contra
        sp['sol_horitzontal'].write(app.sol_horitzontal)
        sp['amunt_camera'].write(app.amunt_camera)
        app.ombres.aplicar_edificis(sp, self)   # ombres del relleu i dels altres edificis (ombres.glsl)
        mapes = getattr(app, 'mapes', None)     # mapa de l'eclipsi a les cobertes (terrats; basecode/mapes.py)
        if mapes is not None:
            if not getattr(self, '_uniforms_mapa', False):
                mapes.uniforms_fixos(sp)
                self._uniforms_mapa = True
            mapes.aplicar_edificis(sp, self)
        self.tex_parts.use(UNITAT_PARTS)
        sp['tex_parts'].value = UNITAT_PARTS
        self.tex_aspecte.use(UNITAT_ASPECTE)
        sp['tex_aspecte'].value = UNITAT_ASPECTE
        # foto de les cobertes: el mosaic del terreny i, per passar de posicio a Mercator, la seva derivada al punt de
        # la camera (float64 a la CPU). Mercator(punt) - Mercator(camera) = J (punt - camera): exacte a prop de la
        # camera; l'error creix amb el quadrat de la distancia (~1 m a 3 km, quan una coberta ja ocupa pocs pixels)
        app.mosaic.aplicar(sp, UNITAT_MOSAIC)
        # textures de les facanes (compartides per tots els edificis: basecode/textures_facanes.py)
        tf = textures_facanes(app)
        if not getattr(self, '_uniforms_facanes', False):
            tf.uniforms_fixos(sp)
            self._uniforms_facanes = True
        tf.aplicar(sp)
        jx, jy = jacobia_mercator(app.camera.posicio)
        sp['merc_jx'].write(glm.vec3(*jx))
        sp['merc_jy'].write(glm.vec3(*jy))
        # les cares del darrere no es dibuixen (tots els triangles miren cap a fora, dades/edificis.malla_zona):
        # el shader escriu gl_FragDepth i la GPU no pot descartar abans els fragments tapats
        self.ctx.enable(mgl.CULL_FACE)
        self.vao.render()
        self.ctx.disable(mgl.CULL_FACE)

    def destroy(self):
        for obj in (self.vao, self.vbo, self.shader_program, self.tex_parts, self.tex_aspecte):
            if obj is not None:
                obj.release()


def textures_facanes(app):
    """Les textures de les facanes, carregades un sol cop per programa (no per zona) i desades a l'app."""
    if getattr(app, 'textures_facanes', None) is None:
        from .textures_facanes import TexturesFacanes
        app.textures_facanes = TexturesFacanes(app.ctx)
    return app.textures_facanes


def jacobia_mercator(posicio):
    """(jx, jy): vectors ECEF (per km) tals que, per a un desplacament petit d des de posicio, la coordenada Web Mercator
    (dades/teselles.mercator: tot el mon = 1, Y cap al sud) canvia (jx . d, jy . d). Nomes compta la part horitzontal
    (est i nord del lloc): un punt de la coberta te la latitud i la longitud del seu contorn. X = lon / 2pi: dX/dest =
    1 / (2pi N cos(lat)); Y = -asinh(tan lat) / 2pi: dY/dnord = -1 / (2pi M cos(lat)), amb N i M els radis de curvatura
    de l'el·lipsoide WGS84 (km)."""
    lat, lon, _ = geodesia.geodesiques(np.asarray(posicio))
    lat, lon = float(lat), float(lon)
    est, nord, _ = geodesia.base_local(lat, lon)
    s, c = math.sin(math.radians(lat)), max(math.cos(math.radians(lat)), 1e-6)
    w = 1.0 - E2 * s * s
    n_curv, m_curv = A_KM / math.sqrt(w), A_KM * (1.0 - E2) / w ** 1.5
    return est / (2 * math.pi * n_curv * c), -nord / (2 * math.pi * m_curv * c)
